import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

import httpx

from mediawg_dashboard.activity import window_start
from mediawg_dashboard.assemble import build_registry, build_spec, merge_registry, merge_spec
from mediawg_dashboard.config import load_registries, load_specs
from mediawg_dashboard.fetch.github import (
    fetch_issue_comments,
    fetch_last_discussion,
    fetch_open_issues,
    fetch_recent_commits,
    fetch_review_comments,
    fetch_updated_issues,
)
from mediawg_dashboard.fetch.minutes import (
    PoliteGetter,
    fetch_agenda_names,
    load_cache,
    refresh_minutes,
    save_cache,
)
from mediawg_dashboard.fetch.spectext import (
    fetch_head_sha,
    fetch_raw,
    load_spectext_cache,
    refresh_spec_sources,
    save_spectext_cache,
)
from mediawg_dashboard.fetch.horizontal import HorizontalResult, fetch_horizontal_reviews
from mediawg_dashboard.fetch.support import fetch_support
from mediawg_dashboard.fetch.w3c import fetch_registry_status, fetch_spec_status
from mediawg_dashboard.fetch.wpt import fetch_experimental_run_ids, fetch_wpt_scores
from mediawg_dashboard.model import (
    HorizontalReviews,
    InteropStatus,
    Registry,
    RegistryMeta,
    RegistryStatus,
    Spec,
    SpecMeta,
    SpecStatus,
)
from mediawg_dashboard.laststate import load_last_good, save_last_good
from mediawg_dashboard.minutes import (
    ArchivedMinutes,
    Meeting,
    build_index,
    spec_minutes_summaries,
    split_by_window,
    tag_meeting,
)
from mediawg_dashboard.render import data_js, render_index, render_minutes, render_spectext
from mediawg_dashboard.spectext import SpecSource, build_spectext_index
from mediawg_dashboard.snapshots import read_history, record_snapshot, write_history

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "specs.yaml"
STATIC_DIR = REPO_ROOT / "static"
OUTPUT_PATH = REPO_ROOT / "output" / "index.html"
HISTORY_PATH = REPO_ROOT / "data" / "history.json"
LAST_GOOD_PATH = REPO_ROOT / "data" / "last_good.json"
MINUTES_CACHE_PATH = REPO_ROOT / "data" / "minutes_cache.json"
SPECTEXT_CACHE_PATH = REPO_ROOT / "data" / "spectext_cache.json"

T = TypeVar("T")


def copy_static(static_dir: Path, output_dir: Path) -> list[Path]:
    copied: list[Path] = []
    if not static_dir.is_dir():
        return copied
    for src in static_dir.rglob("*"):
        if not src.is_file():
            continue
        dst = output_dir / src.relative_to(static_dir)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(dst)
    return copied


def _safe(
    label: str, fn: Callable[[], T], default: T, failed: set[str] | None = None, key: str | None = None
) -> T:
    """Run a fetch, degrading to ``default`` on any error so one bad API or repo
    doesn't sink the whole refresh. Records ``key`` in ``failed`` so the caller
    can fall back to the last-known-good value for that field."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — fetch failures must not abort refresh
        print(f" [warn: {label} failed: {exc}]", end="", file=sys.stderr)
        if failed is not None and key is not None:
            failed.add(key)
        return default


def _fetch_one(
    meta: SpecMeta, client: httpx.Client, now: datetime, run_ids: list[str]
) -> tuple[Spec, set[str]]:
    """Fetch + assemble one spec. Returns (spec, failed) where ``failed`` names the
    fetches that errored, so the caller can restore those fields from last-good."""
    failed: set[str] = set()
    status = _safe("w3c", lambda: fetch_spec_status(meta.w3c_shortname, client=client),
                   SpecStatus(stage="unknown"), failed, "status")
    raw_issues = _safe("issues", lambda: fetch_open_issues(meta.repo, client=client), None, failed, "issues")
    commits = _safe("commits", lambda: fetch_recent_commits(meta.repo, client=client), None, failed, "commits")
    wpt = (
        _safe("wpt", lambda: fetch_wpt_scores(meta.wpt_path, run_ids, client=client), None, failed, "wpt")
        if meta.wpt_path else None
    )
    support = _safe("support", lambda: fetch_support(meta.bcd_path, client=client),
                    InteropStatus(), failed, "support")
    hz = _safe("horizontal", lambda: fetch_horizontal_reviews(meta.hr_query or meta.title, client=client),
               HorizontalResult(HorizontalReviews(), {}), failed, "horizontal")
    # Recent activity: three calls sharing one failure key, so a partial outage
    # marks the axis unknown rather than under-reporting the count.
    since = window_start(now)
    updated = _safe("activity-issues", lambda: fetch_updated_issues(meta.repo, since, client=client),
                    None, failed, "activity")
    comments = _safe("activity-comments", lambda: fetch_issue_comments(meta.repo, since, client=client),
                     None, failed, "activity")
    reviews = _safe("activity-reviews", lambda: fetch_review_comments(meta.repo, since, client=client),
                    None, failed, "activity")
    # Unbounded (no `since`): Pulse must see discussion older than the window too.
    last_discussion = _safe("last-discussion", lambda: fetch_last_discussion(meta.repo, client=client),
                            None, failed, "activity")
    spec = build_spec(
        meta, status, raw_issues, commits, wpt, support, now, hz.reviews, hz.urls,
        updated_issues=updated, comments=comments, review_comments=reviews,
        last_discussion=last_discussion,
    )
    return spec, failed


def _fetch_registry(meta: RegistryMeta, client: httpx.Client) -> tuple[Registry, set[str]]:
    """Fetch + assemble one registry (stage from W3C API; horizontal from the
    request repos). Returns (registry, failed) for last-good fallback."""
    failed: set[str] = set()
    status = _safe("registry-w3c", lambda: fetch_registry_status(meta.w3c_shortname, client=client),
                   RegistryStatus(stage="unknown"), failed, "status")
    hz = _safe("registry-horizontal", lambda: fetch_horizontal_reviews(meta.hr_query or meta.title, client=client),
               HorizontalResult(HorizontalReviews(), {}), failed, "horizontal")
    return build_registry(meta, status, hz.reviews, hz.urls), failed


def _refresh_minutes(
    client: httpx.Client, metas: list[SpecMeta], today
) -> tuple[list[Meeting], list[ArchivedMinutes]]:
    """Update the minutes cache; return (indexed meetings tagged with specs,
    link-only older minutes). Any failure falls back to the cache, so an outage
    never empties the index. Tagging runs every run, on cached pages too, so a
    change to the aliases in config applies at once."""
    cache = load_cache(MINUTES_CACHE_PATH)
    agendas = _safe("minutes-agendas", lambda: fetch_agenda_names(client), [])
    _safe("minutes", lambda: refresh_minutes(PoliteGetter(), agendas, cache, today), None)
    save_cache(MINUTES_CACHE_PATH, cache)
    indexed, archived = split_by_window(cache, today)
    return [tag_meeting(m, metas) for m in indexed], archived


def _refresh_spectext(client: httpx.Client, metas: list[SpecMeta]) -> list[SpecSource]:
    """Each spec's source rendered per line, at its branch head (cached by
    commit; a failed spec keeps its last good copy)."""
    cache = load_spectext_cache(SPECTEXT_CACHE_PATH)
    sources = refresh_spec_sources(
        metas, cache,
        get_sha=lambda repo, branch: fetch_head_sha(client, repo, branch),
        get_raw=lambda repo, sha, path: fetch_raw(client, repo, sha, path),
    )
    save_spectext_cache(SPECTEXT_CACHE_PATH, sources)
    return list(sources.values())


def cmd_refresh() -> int:
    metas = load_specs(CONFIG_PATH)
    registry_metas = load_registries(CONFIG_PATH)
    now = datetime.now(timezone.utc)
    # Last-known-good: on a fetch failure we keep the previous value instead of
    # showing "unknown", so an outage never blanks the page.
    prev_specs, prev_registries = load_last_good(LAST_GOOD_PATH)
    specs: list[Spec] = []
    ok_counts: dict[str, int] = {}
    with httpx.Client(follow_redirects=True, timeout=30.0) as client:
        run_ids = _safe("wpt-runs", lambda: fetch_experimental_run_ids(client), [])
        for meta in metas:
            t0 = time.time()
            print(f"  fetching {meta.shortname}…", end="", flush=True, file=sys.stderr)
            fresh, failed = _fetch_one(meta, client, now, run_ids)
            spec = merge_spec(fresh, prev_specs.get(meta.shortname), failed)
            specs.append(spec)
            if "issues" not in failed and spec.stats.open_issues_count is not None:
                ok_counts[meta.shortname] = spec.stats.open_issues_count
            print(f" {time.time()-t0:.1f}s{' (partial, kept last-good)' if failed else ''}", file=sys.stderr)

        registries: list[Registry] = []
        for rmeta in registry_metas:
            t0 = time.time()
            print(f"  fetching registry {rmeta.shortname}…", end="", flush=True, file=sys.stderr)
            fresh_reg, failed = _fetch_registry(rmeta, client)
            registries.append(merge_registry(fresh_reg, prev_registries.get(rmeta.shortname), failed))
            print(f" {time.time()-t0:.1f}s", file=sys.stderr)

        t0 = time.time()
        print("  fetching minutes…", end="", flush=True, file=sys.stderr)
        meetings, archived = _refresh_minutes(client, metas, now.date())
        print(f" {time.time()-t0:.1f}s ({len(meetings)} indexed, {len(archived)} link-only)",
              file=sys.stderr)
        t0 = time.time()
        print("  fetching spec sources…", end="", flush=True, file=sys.stderr)
        spec_sources = _refresh_spectext(client, metas)
        print(f" {time.time()-t0:.1f}s ({len(spec_sources)} specs)", file=sys.stderr)

    # Persist the merged (best-known) state for the next run's fallback.
    save_last_good(LAST_GOOD_PATH, specs, registries)

    # Record today's snapshot (only for specs whose issue fetch succeeded, so a
    # fetch outage never looks like a backlog crash). History keeps accumulating
    # for possible future trend features; the UI doesn't surface a trend today.
    history = read_history(HISTORY_PATH)
    record_snapshot(history, now.date().isoformat(), ok_counts)
    write_history(HISTORY_PATH, history)

    # Nothing known at all = the index is unavailable: panels show "—", not "none".
    minutes_by_spec = spec_minutes_summaries(meetings) if meetings or archived else None
    html = render_index(specs, now, registries=registries, minutes=minutes_by_spec)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(html)
    minutes_index = build_index(meetings, metas, archived)
    (OUTPUT_PATH.parent / "minutes.html").write_text(
        render_minutes(minutes_index, meetings, now, archived)
    )
    (OUTPUT_PATH.parent / "minutes-data.js").write_text(data_js("MINUTES_INDEX", minutes_index))
    spectext_index = build_spectext_index(spec_sources, metas)
    (OUTPUT_PATH.parent / "spectext.html").write_text(render_spectext(spectext_index, now))
    (OUTPUT_PATH.parent / "spectext-data.js").write_text(data_js("SPECTEXT_INDEX", spectext_index))
    static_copied = copy_static(STATIC_DIR, OUTPUT_PATH.parent)
    print(
        f"wrote {OUTPUT_PATH} + minutes.html + spectext.html ({len(specs)} specs, {len(registries)} registries, "
        f"{len(meetings)} + {len(archived)} meetings, {len(static_copied)} static files)"
    )
    return 0


def cmd_brief() -> int:
    print("brief: not yet implemented")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: python -m mediawg_dashboard.cli {refresh|brief}", file=sys.stderr)
        return 1
    command = args[0]
    if command == "refresh":
        return cmd_refresh()
    if command == "brief":
        return cmd_brief()
    print(f"unknown command: {command}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
