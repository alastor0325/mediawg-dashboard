import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from mediawg_dashboard.activity import ACTIVITY_WINDOW_DAYS
from mediawg_dashboard.analysis import registry_view, shipping_cross_engine, spec_view
from mediawg_dashboard.minutes import (
    WINDOW_LABEL,
    ArchivedMinutes,
    Meeting,
    SpecMinutes,
    format_meeting_date,
    minutes_stats,
)
from mediawg_dashboard.model import (
    REGISTRY_STAGE_DESCRIPTIONS,
    STAGE_DESCRIPTIONS,
    Registry,
    Spec,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates"

WPT_FYI_BASE = "https://wpt.fyi/results"
# Source of the per-spec charter_target dates (the charter's deliverables table).
CHARTER_URL = "https://www.w3.org/2025/07/media-wg-charter.html#deliverables"


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["meeting_date"] = format_meeting_date
    return env


def _refreshed_label(refreshed_at: datetime) -> str:
    return refreshed_at.strftime("%Y-%m-%d %H:%M UTC")


def _known_sum(values: list[int | None]) -> int | None:
    """Sum the known values; None if every spec's fetch failed (all unknown)."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def summarize(specs: list[Spec]) -> dict:
    return {
        "total_specs": len(specs),
        "total_issues": _known_sum([s.stats.open_issues_count for s in specs]),
        "total_prs": _known_sum([s.stats.open_prs_count for s in specs]),
        "by_stage": dict(Counter(s.status.stage for s in specs)),
        "shipping_cross_engine": shipping_cross_engine(specs),
    }


def summarize_registries(registries: list[Registry]) -> dict:
    at_snapshot = sum(
        1 for r in registries if r.status.stage in ("Candidate Snapshot", "W3C Registry")
    )
    return {
        "total": len(registries),
        "at_snapshot": at_snapshot,  # advanced past Registry Draft
    }


def render_index(
    specs: list[Spec],
    refreshed_at: datetime | None = None,
    registries: list[Registry] | None = None,
    minutes: dict[str, SpecMinutes] | None = None,
) -> str:
    """``minutes``: per-spec "Last in minutes" summaries; None = the minutes
    index is unavailable (panel shows "—"), {} = indexed but no topics."""
    refreshed_at = refreshed_at or datetime.now(timezone.utc)
    registries = registries or []
    rows = [spec_view(spec, refreshed_at.date()) for spec in specs]
    registry_rows = [registry_view(reg, refreshed_at.date()) for reg in registries]
    template = _env().get_template("index.html.j2")
    return template.render(
        rows=rows,
        registry_rows=registry_rows,
        refreshed_iso=_refreshed_label(refreshed_at),
        summary=summarize(specs),
        registry_summary=summarize_registries(registries),
        stage_descriptions=STAGE_DESCRIPTIONS,
        registry_stage_descriptions=REGISTRY_STAGE_DESCRIPTIONS,
        wpt_fyi_base=WPT_FYI_BASE,
        charter_url=CHARTER_URL,
        activity_window_days=ACTIVITY_WINDOW_DAYS,
        minutes=minutes,
        window_label=WINDOW_LABEL,
    )


def render_minutes(
    index: dict,
    meetings: list[Meeting],
    refreshed_at: datetime,
    archived: list[ArchivedMinutes] | None = None,
) -> str:
    """The Minutes tab: a server-rendered list of the indexed meetings (works
    without JS) plus the search controls that minutes-search.js drives over
    minutes-data.js. Link-only older minutes are reachable through search."""
    archived = archived or []
    return _env().get_template("minutes.html.j2").render(
        meetings=index["meetings"],
        specs=index["specs"],
        labels={s["shortname"]: s["label"] for s in index["specs"]},
        stats=minutes_stats(meetings, archived),
        window_label=WINDOW_LABEL,
        years=sorted({m.date.year for m in [*meetings, *archived]}, reverse=True),
        refreshed_iso=_refreshed_label(refreshed_at),
    )


def data_js(var: str, payload: dict) -> str:
    """A page's search index as a script that sets ``window.<var>`` (not JSON +
    fetch, so the page also works opened from disk). "</" is escaped so the
    payload can't end a script block."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f"window.{var} = {body};\n"


def render_spectext(index: dict, refreshed_at: datetime) -> str:
    """The Spec text tab: paste rendered spec text, get its source lines."""
    return _env().get_template("spectext.html.j2").render(
        specs=index["specs"],
        refreshed_iso=_refreshed_label(refreshed_at),
    )
