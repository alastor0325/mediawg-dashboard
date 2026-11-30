"""Fetch + cache the WG's meeting minutes (see ``minutes.py`` for the sources).

Minutes almost never change once a meeting is a month old, so parsed pages live
in ``data/minutes_cache.json`` and only new or recent pages are fetched. The
first run fetches the full history over a couple of daily runs (see
``MAX_REQUESTS_PER_RUN``); later runs need about 10 requests.

``refresh_minutes`` takes a getter instead of an HTTP client so the
orchestration is testable without a network: ``get(url)`` returns the body, or
None when the page doesn't exist (404/403/410), and raises on any other error.
``get.stopped`` turns true once the getter won't make more requests this run.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import ValidationError

from mediawg_dashboard.fetch.github import github_get
from mediawg_dashboard.minutes import (
    MAILING_LIST_BASE,
    Meeting,
    MinutesCache,
    agenda_dates,
    archive_months,
    extract_minutes_urls,
    minutes_post_hrefs,
    minutes_url_for,
    month_needs_scan,
    parse_minutes,
    recent_dates,
    url_needs_fetch,
)

AGENDAS_API = "https://api.github.com/repos/w3c/media-wg/contents/meetings"
_MISSING_STATUSES = {403, 404, 410}
_RETRY_STATUSES = {429, 500, 502, 503, 504}
# w3.org rate-limits bursts (HTTP 429). Stay well under it: one request per
# second, and at most this many requests per run, so the first full backfill
# spreads over a couple of daily runs instead of hammering the server.
REQUEST_PAUSE_S = 1.0
MAX_REQUESTS_PER_RUN = 400
_DEFAULT_RETRY_AFTER_S = 20
_MAX_RETRY_AFTER_S = 60


class Getter(Protocol):
    stopped: bool

    def __call__(self, url: str) -> str | None: ...


class FetchStopped(Exception):
    """The getter is out of budget or was rate-limited; no more requests this run."""


def _retry_after(response: httpx.Response) -> float:
    try:
        return min(float(response.headers.get("retry-after", "")), _MAX_RETRY_AFTER_S)
    except ValueError:
        return _DEFAULT_RETRY_AFTER_S


class PoliteGetter:
    """GET for w3.org pages: no GitHub auth headers, a pause before each request,
    a retry on 429 (honouring Retry-After) and 5xx, and a circuit breaker. After
    a 429 that persists, or once ``budget`` requests are used, ``stopped`` is
    set and every later call raises FetchStopped without touching the network."""

    def __init__(
        self, client: httpx.Client, pause: float = REQUEST_PAUSE_S,
        retries: int = 2, budget: int = MAX_REQUESTS_PER_RUN,
    ) -> None:
        self.client = client
        self.pause = pause
        self.retries = retries
        self.remaining = budget
        self.stopped = False

    def __call__(self, url: str) -> str | None:
        if self.stopped or self.remaining <= 0:
            self.stopped = True
            raise FetchStopped(url)
        self.remaining -= 1
        for attempt in range(self.retries + 1):
            time.sleep(self.pause)
            response = self.client.get(url)
            if response.status_code in _MISSING_STATUSES:
                return None
            if response.status_code not in _RETRY_STATUSES or attempt == self.retries:
                break
            wait = _retry_after(response) if response.status_code == 429 else 1.5 * (attempt + 1)
            time.sleep(wait)
        if response.status_code == 429:
            self.stopped = True
            raise FetchStopped(f"rate-limited at {url}")
        response.raise_for_status()
        return response.text


def load_cache(path: Path) -> MinutesCache:
    """The cache, or an empty one if absent, unreadable or from an old schema."""
    if not path.exists():
        return MinutesCache()
    try:
        return MinutesCache.model_validate(json.loads(path.read_text()))
    except (OSError, ValueError, ValidationError) as exc:
        print(f"warning: ignoring minutes cache {path}: {exc}", file=sys.stderr)
        return MinutesCache()


def save_cache(path: Path, cache: MinutesCache) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cache.model_dump_json())


def _warn(label: str, exc: Exception) -> None:
    print(f"  [warn: minutes {label} failed: {exc}]", file=sys.stderr)


def _scan_mailing_list(get: Getter, cache: MinutesCache, today: date) -> None:
    root = get(MAILING_LIST_BASE)
    if root is None:
        return
    for month in archive_months(root):
        if get.stopped:
            return
        if not month_needs_scan(month, cache, today):
            continue
        # Posts never change once sent: fetch only those not read before.
        seen = dict(cache.months.get(month, {}))
        try:
            for href in minutes_post_hrefs(get(f"{MAILING_LIST_BASE}{month}/") or ""):
                if href not in seen:
                    seen[href] = extract_minutes_urls(get(f"{MAILING_LIST_BASE}{month}/{href}") or "")
        except Exception as exc:  # noqa: BLE001 — keep the last full scan of this month
            _warn(month, exc)
            continue
        cache.months[month] = seen


def refresh_minutes(
    get: Getter, agenda_names: list[str], cache: MinutesCache, today: date
) -> list[Meeting]:
    """Update ``cache`` in place and return every known meeting (untagged).

    Each source and each page fails on its own: a failed fetch keeps the cached
    copy, so an outage never shrinks the index. Once the getter stops (rate
    limit or budget), the rest waits for the next run. Newest pages go first,
    so a partial run still covers the recent calls."""
    try:
        _scan_mailing_list(get, cache, today)
    except Exception as exc:  # noqa: BLE001
        _warn("mailing list", exc)

    candidates = {u for posts in cache.months.values() for urls in posts.values() for u in urls}
    candidates.update(minutes_url_for(d) for d in agenda_dates(agenda_names))
    candidates.update(minutes_url_for(d) for d in recent_dates(today))

    for url in sorted(candidates, reverse=True):
        if get.stopped:
            break
        if not url_needs_fetch(url, cache, today):
            continue
        try:
            html = get(url)
            if html is None:
                if url not in cache.meetings:  # never drop a page we already have
                    cache.missing[url] = today
                continue
            cache.meetings[url] = parse_minutes(html, url)
        except Exception as exc:  # noqa: BLE001 — fetch or parse failed: keep the cached copy
            _warn(url, exc)
            continue
        cache.missing.pop(url, None)

    # Forget probes that are no longer candidates (old recent-date guesses).
    cache.missing = {u: d for u, d in cache.missing.items() if u in candidates}
    return list(cache.meetings.values())


def fetch_agenda_names(client: httpx.Client) -> list[str]:
    response = github_get(client, AGENDAS_API)
    return [item["name"] for item in response.json() if item.get("type") == "file"]
