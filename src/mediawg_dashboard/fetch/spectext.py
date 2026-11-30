"""Fetch each spec's source file from GitHub for spec text search.

The head commit of the spec's branch pins every link, so a blame link opens the
same text that was indexed. The raw file is fetched only when that commit
changes; otherwise the cached rendering is reused. A failure keeps the cached
copy (last-known-good), so an outage never drops a spec from the search.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

import httpx
from pydantic import TypeAdapter, ValidationError

from mediawg_dashboard.fetch.github import GITHUB_API_BASE, github_get
from mediawg_dashboard.model import SpecMeta
from mediawg_dashboard.spectext import RENDER_VERSION, SpecSource, strip_markup

_CACHE = TypeAdapter(dict[str, SpecSource])


def fetch_head_sha(client: httpx.Client, repo: str, branch: str) -> str:
    return github_get(client, f"{GITHUB_API_BASE}/repos/{repo}/commits/{branch}").json()["sha"]


def fetch_raw(client: httpx.Client, repo: str, sha: str, path: str) -> str:
    # No auth header: raw files are public, and the retry is what's wanted here.
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/{path}"
    return github_get(client, url, headers={}).text


def refresh_spec_sources(
    metas: list[SpecMeta],
    cache: dict[str, SpecSource],
    get_sha: Callable[[str, str], str],
    get_raw: Callable[[str, str, str], str],
) -> dict[str, SpecSource]:
    """{shortname: SpecSource} for every spec with a ``source`` in config."""
    out: dict[str, SpecSource] = {}
    for meta in metas:
        if not meta.source:
            continue
        cached = cache.get(meta.shortname)
        try:
            sha = get_sha(meta.repo, meta.source_branch)
            if (cached and cached.sha == sha and cached.path == meta.source
                    and cached.render_version == RENDER_VERSION):
                out[meta.shortname] = cached
                continue
            rendered = strip_markup(get_raw(meta.repo, sha, meta.source))
        except Exception as exc:  # noqa: BLE001 — keep the last good copy
            print(f"  [warn: spec text {meta.shortname} failed: {exc}]", file=sys.stderr)
            if cached:
                out[meta.shortname] = cached
            continue
        out[meta.shortname] = SpecSource(
            shortname=meta.shortname, repo=meta.repo, path=meta.source,
            branch=meta.source_branch, sha=sha, render_version=RENDER_VERSION,
            lines=[n for n, _ in rendered], texts=[t for _, t in rendered],
        )
    return out


def load_spectext_cache(path: Path) -> dict[str, SpecSource]:
    if not path.exists():
        return {}
    try:
        return _CACHE.validate_python(json.loads(path.read_text()))
    except (OSError, ValueError, ValidationError) as exc:
        print(f"warning: ignoring spec text cache {path}: {exc}", file=sys.stderr)
        return {}


def save_spectext_cache(path: Path, sources: dict[str, SpecSource]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_CACHE.dump_json(sources).decode())
