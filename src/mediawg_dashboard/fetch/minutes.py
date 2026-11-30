"""Fetch + cache the WG's meeting minutes (see ``minutes.py`` for the sources).

Minutes almost never change once a meeting is a month old, so parsed pages live
in ``data/minutes_cache.json`` and only new or recent pages are fetched. The
first run scans the mailing-list history (for link-only rows) over a couple of
daily runs (see ``MAX_REQUESTS_PER_RUN``); later runs need about 10 requests.
Pages older than the index window are never fetched.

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
import subprocess
from typing import Callable, NamedTuple, Protocol

import httpx
from pydantic import ValidationError

from mediawg_dashboard.fetch.github import github_get
from mediawg_dashboard.minutes import (
    MAILING_LIST_BASE,
    MailPost,
    Meeting,
    MinutesCache,
    agenda_dates,
    archive_months,
    extract_minutes_urls,
    index_window_start,
    minutes_posts,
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
# second, and at most this many requests per run, so the first scan of the
# mailing-list history spreads over a couple of daily runs.
REQUEST_PAUSE_S = 1.0
MAX_REQUESTS_PER_RUN = 400
_DEFAULT_RETRY_AFTER_S = 20
_MAX_RETRY_AFTER_S = 60
# curl writes this after the body: status, Retry-After, cf-mitigated.
_CURL_TRAILER = "\n%{http_code}\t%header{retry-after}\t%header{cf-mitigated}"


class Response(NamedTuple):
    status: int
    retry_after: str  # the Retry-After header, "" if absent
    challenged: bool  # Cloudflare served its bot check instead of the page
    body: str


Fetch = Callable[[str], Response]


class Getter(Protocol):
    stopped: bool

    def __call__(self, url: str) -> str | None: ...


class FetchStopped(Exception):
    """The getter is out of budget or was refused; no more requests this run."""


def is_challenge(status: int, cf_mitigated: str, body: str) -> bool:
    """Cloudflare's "Just a moment…" bot check, served in place of the page.
    It must stop the run, not count as a missing page."""
    return cf_mitigated.strip().lower() == "challenge" or (
        status in (403, 429, 503) and "<title>Just a moment" in body[:2000]
    )


def parse_curl_output(out: str) -> Response:
    body, _, trailer = out.rpartition("\n")
    status, retry_after, cf_mitigated = (trailer.split("\t") + ["", ""])[:3]
    code = int(status or 0)
    return Response(code, retry_after.strip(), is_challenge(code, cf_mitigated, body), body)


def curl_fetch(url: str, timeout: int = 30) -> Response:
    """GET with the system curl (w3.org's bot check refuses Python HTTP clients)."""
    result = subprocess.run(
        ["curl", "-sS", "-L", "--max-time", str(timeout), "-w", _CURL_TRAILER, url],
        capture_output=True, timeout=timeout + 10,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"curl failed ({result.returncode}): {stderr}")
    # Old list mail isn't always valid UTF-8; a bad byte must not lose the page.
    return parse_curl_output(result.stdout.decode("utf-8", "replace"))


def _retry_after(value: str) -> float:
    try:
        return min(float(value), _MAX_RETRY_AFTER_S)
    except ValueError:
        return _DEFAULT_RETRY_AFTER_S


class PoliteGetter:
    """GET for w3.org pages: no GitHub auth headers, a pause before each request,
    a retry on 429 (honouring Retry-After) and 5xx, and a circuit breaker. After
    a bot check, a 429 that persists, or once ``budget`` requests are used,
    ``stopped`` is set and every later call raises FetchStopped without
    touching the network."""

    def __init__(
        self, fetch: Fetch = curl_fetch, pause: float = REQUEST_PAUSE_S,
        retries: int = 2, budget: int = MAX_REQUESTS_PER_RUN,
    ) -> None:
        self.fetch = fetch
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
            response = self.fetch(url)
            if response.challenged:
                self.stopped = True
                raise FetchStopped(f"bot check at {url}")
            if response.status in _MISSING_STATUSES:
                return None
            if response.status not in _RETRY_STATUSES or attempt == self.retries:
                break
            wait = _retry_after(response.retry_after) if response.status == 429 else 1.5 * (attempt + 1)
            time.sleep(wait)
        if response.status == 429:
            self.stopped = True
            raise FetchStopped(f"rate-limited at {url}")
        if not 200 <= response.status < 300:
            raise RuntimeError(f"HTTP {response.status} for {url}")
        return response.body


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
            for href, subject in minutes_posts(get(f"{MAILING_LIST_BASE}{month}/") or ""):
                if href not in seen:
                    body = get(f"{MAILING_LIST_BASE}{month}/{href}") or ""
                    seen[href] = MailPost(subject=subject, urls=extract_minutes_urls(body))
        except Exception as exc:  # noqa: BLE001 — keep the last full scan of this month
            _warn(month, exc)
            continue
        cache.months[month] = seen


def refresh_minutes(
    get: Getter, agenda_names: list[str], cache: MinutesCache, today: date
) -> list[Meeting]:
    """Update ``cache`` in place and return every fetched meeting (untagged).
    Only minutes inside the index window are fetched (see ``url_needs_fetch``).

    Each source and each page fails on its own: a failed fetch keeps the cached
    copy, so an outage never shrinks the index. Once the getter stops (rate
    limit or budget), the rest waits for the next run. Newest pages go first,
    so a partial run still covers the recent calls."""
    try:
        _scan_mailing_list(get, cache, today)
    except Exception as exc:  # noqa: BLE001
        _warn("mailing list", exc)

    candidates = {u for posts in cache.months.values() for post in posts.values() for u in post.urls}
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
    # Aged-out pages are only ever shown link-only: keep the title, drop the text.
    start = index_window_start(today)
    for url, m in cache.meetings.items():
        if m.date < start and m.topics:
            cache.meetings[url] = m.model_copy(update={"topics": []})
    return list(cache.meetings.values())


def fetch_agenda_names(client: httpx.Client) -> list[str]:
    response = github_get(client, AGENDAS_API)
    return [item["name"] for item in response.json() if item.get("type") == "file"]
