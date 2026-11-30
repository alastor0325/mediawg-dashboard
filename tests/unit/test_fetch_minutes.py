from datetime import date

import httpx
import pytest

from mediawg_dashboard.fetch.minutes import (
    FetchStopped,
    PoliteGetter,
    load_cache,
    refresh_minutes,
    save_cache,
)
from mediawg_dashboard.minutes import MAILING_LIST_BASE, Meeting, MinutesCache, Topic

TODAY = date(2026, 11, 30)
OLD = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
JOINT = "https://www.w3.org/2023/09/15-webrtc-minutes.html"
AGENDA_URL = "https://www.w3.org/2026/10/13-mediawg-minutes.html"
NOV = f"{MAILING_LIST_BASE}2026Nov/"


def _page(title: str, topic: str) -> str:
    return f"<html><head><title>{title} &ndash; 1 May 2025</title></head><body><section><h3 id=t1>{topic}</h3><p>text</p></section></body></html>"


class FakeSite:
    """A fake getter: URL -> body; unknown URLs are missing (None). A FetchStopped
    value trips the breaker, like PoliteGetter after a persistent 429."""

    def __init__(self, pages):
        self.pages = pages
        self.calls: list[str] = []
        self.stopped = False

    def __call__(self, url):
        self.calls.append(url)
        value = self.pages.get(url)
        if isinstance(value, FetchStopped):
            self.stopped = True
        if isinstance(value, Exception):
            raise value
        return value

    def page_calls(self):
        return [c for c in self.calls if c.endswith("-minutes.html")]


def _base_pages():
    return {
        MAILING_LIST_BASE: '<a href="2023Sep/">x</a><a href="2026Nov/">y</a>',
        f"{MAILING_LIST_BASE}2023Sep/": '<a href="0006.html">Minutes from Media WG and WebRTC joint</a>',
        f"{MAILING_LIST_BASE}2023Sep/0006.html": f"see {JOINT}",
        NOV: "",
        JOINT: _page("WebRTC WG / Media WG Joint Meeting", "EME and WebRTC"),
        AGENDA_URL: _page("Media WG", "Agenda topic"),
    }


# --- refresh_minutes ----------------------------------------------------------

def test_refresh_collects_mail_agenda_and_recent_probe_sources():
    pages = _base_pages()
    probe = "https://www.w3.org/2026/11/12-mediawg-minutes.html"
    pages[probe] = _page("Media WG", "Probe topic")
    cache = MinutesCache()
    meetings = refresh_minutes(
        FakeSite(pages), ["2026-10-13-Media_Working_Group_Teleconference-agenda.md"], cache, TODAY
    )
    assert {m.url for m in meetings} == {JOINT, AGENDA_URL, probe}
    assert cache.months["2023Sep"] == {"0006.html": [JOINT]}


def test_refresh_returns_untagged_meetings():
    meetings = refresh_minutes(FakeSite(_base_pages()), [], MinutesCache(), TODAY)
    assert all(not t.specs for m in meetings for t in m.topics)


def test_refresh_skips_final_cached_pages_and_scanned_months():
    site = FakeSite(_base_pages())
    cache = MinutesCache(
        months={"2023Sep": {"0006.html": [OLD]}},
        meetings={OLD: Meeting(url=OLD, date=date(2025, 3, 11), title="Media WG")},
    )
    refresh_minutes(site, [], cache, TODAY)
    assert OLD not in site.calls
    assert f"{MAILING_LIST_BASE}2023Sep/" not in site.calls


def test_refresh_rescans_current_month_but_reads_only_new_posts():
    pages = _base_pages()
    pages[NOV] = '<a href="0001.html">Minutes 3 Nov</a><a href="0002.html">Minutes 10 Nov</a>'
    pages[NOV + "0002.html"] = f"see {AGENDA_URL}"
    site = FakeSite(pages)
    cache = MinutesCache(months={"2026Nov": {"0001.html": [OLD]}})
    refresh_minutes(site, [], cache, TODAY)
    assert NOV in site.calls and NOV + "0002.html" in site.calls
    assert NOV + "0001.html" not in site.calls
    assert cache.months["2026Nov"] == {"0001.html": [OLD], "0002.html": [AGENDA_URL]}


def test_refresh_records_missing_pages_and_keeps_cached_on_missing():
    recent = "https://www.w3.org/2026/11/24-mediawg-minutes.html"
    cache = MinutesCache(meetings={recent: Meeting(url=recent, date=date(2026, 11, 24), title="Kept")})
    meetings = refresh_minutes(FakeSite(_base_pages()), [], cache, TODAY)  # recent → None
    assert any(m.title == "Kept" for m in meetings)
    assert recent not in cache.missing
    assert "https://www.w3.org/2026/11/23-mediawg-minutes.html" in cache.missing


def test_refresh_keeps_cached_page_when_fetch_errors():
    pages = _base_pages()
    pages[AGENDA_URL] = httpx.ConnectError("down")
    cache = MinutesCache(meetings={AGENDA_URL: Meeting(
        url=AGENDA_URL, date=date(2026, 10, 13), title="Cached",
        topics=[Topic(id="a", title="t")])})
    meetings = refresh_minutes(FakeSite(pages), ["2026-10-13-x-agenda.md"], cache, TODAY)
    assert next(m for m in meetings if m.url == AGENDA_URL).title == "Cached"


def test_refresh_keeps_going_when_one_page_fails_to_parse(monkeypatch):
    from mediawg_dashboard.fetch import minutes as fm

    real = fm.parse_minutes

    def flaky(html, url):
        if url == JOINT:
            raise ValueError("odd page")
        return real(html, url)

    monkeypatch.setattr(fm, "parse_minutes", flaky)
    meetings = refresh_minutes(FakeSite(_base_pages()), ["2026-10-13-x-agenda.md"], MinutesCache(), TODAY)
    assert [m.url for m in meetings] == [AGENDA_URL]


def test_refresh_survives_mailing_list_outage():
    pages = _base_pages()
    pages[MAILING_LIST_BASE] = httpx.ConnectError("down")
    meetings = refresh_minutes(FakeSite(pages), ["2026-10-13-x-agenda.md"], MinutesCache(), TODAY)
    assert [m.url for m in meetings] == [AGENDA_URL]


def test_refresh_keeps_previous_month_scan_when_a_month_fails():
    pages = _base_pages()
    pages[NOV] = httpx.ConnectError("down")
    cache = MinutesCache(months={"2026Nov": {"0001.html": [AGENDA_URL]}})
    refresh_minutes(FakeSite(pages), [], cache, TODAY)
    assert cache.months["2026Nov"] == {"0001.html": [AGENDA_URL]}


def test_refresh_stops_fetching_pages_once_the_getter_stops():
    pages = _base_pages()
    newest = "https://www.w3.org/2026/11/30-mediawg-minutes.html"
    pages[newest] = FetchStopped(newest)
    site = FakeSite(pages)
    cache = MinutesCache()
    refresh_minutes(site, ["2026-10-13-x-agenda.md"], cache, TODAY)
    assert site.page_calls() == [newest]  # newest first, then stop
    assert newest not in cache.missing  # a stop is not "missing"


def test_refresh_stopped_during_mailing_list_keeps_scanned_months_and_skips_pages():
    pages = _base_pages()
    pages[NOV] = FetchStopped("list")
    site = FakeSite(pages)
    cache = MinutesCache()
    refresh_minutes(site, [], cache, TODAY)
    assert cache.months["2023Sep"] == {"0006.html": [JOINT]}
    assert "2026Nov" not in cache.months
    assert site.page_calls() == []


def test_refresh_prunes_probes_that_are_no_longer_candidates():
    stale = "https://www.w3.org/2026/01/02-mediawg-minutes.html"
    cache = MinutesCache(missing={stale: date(2026, 1, 2)})
    refresh_minutes(FakeSite(_base_pages()), [], cache, TODAY)
    assert stale not in cache.missing


# --- cache --------------------------------------------------------------------

def test_cache_round_trip(tmp_path):
    path = tmp_path / "c.json"
    cache = MinutesCache(months={"2026Nov": {"0001.html": [OLD]}}, missing={JOINT: TODAY},
                         meetings={OLD: Meeting(url=OLD, date=date(2025, 3, 11), title="Media WG")})
    save_cache(path, cache)
    assert load_cache(path) == cache


def test_load_cache_absent_corrupt_or_old_schema_is_empty(tmp_path):
    assert load_cache(tmp_path / "nope.json") == MinutesCache()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert load_cache(bad) == MinutesCache()
    old = tmp_path / "old.json"
    old.write_text('{"months": {"2026Nov": ["https://x"]}}')  # pre-href schema
    assert load_cache(old) == MinutesCache()


# --- PoliteGetter -------------------------------------------------------------

def _getter(handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PoliteGetter(client, pause=0, **kw)


@pytest.fixture
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr("mediawg_dashboard.fetch.minutes.time.sleep", sleeps.append)
    return sleeps


@pytest.mark.parametrize("status,expected", [(200, "body"), (404, None), (403, None), (410, None)])
def test_getter_maps_missing_statuses_to_none(status, expected):
    assert _getter(lambda req: httpx.Response(status, text="body"))(OLD) == expected


def test_getter_sends_no_github_auth():
    seen = {}

    def handler(req):
        seen.update(req.headers)
        return httpx.Response(200, text="ok")

    _getter(handler)(OLD)
    assert "authorization" not in seen


def test_getter_raises_on_server_error_after_retries(no_sleep):
    get = _getter(lambda req: httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        get(OLD)
    assert not get.stopped  # a 5xx is a page error, not a reason to stop the run


def test_getter_honours_retry_after_then_succeeds(no_sleep):
    replies = iter([httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(200, text="ok")])
    assert _getter(lambda req: next(replies))(OLD) == "ok"
    assert 7.0 in no_sleep


def test_getter_caps_retry_after(no_sleep):
    replies = iter([httpx.Response(429, headers={"retry-after": "9999"}), httpx.Response(200, text="ok")])
    _getter(lambda req: next(replies))(OLD)
    assert max(no_sleep) == 60


def test_getter_trips_after_persistent_429_and_makes_no_more_requests(no_sleep):
    calls = []

    def handler(req):
        calls.append(req.url)
        return httpx.Response(429)

    get = _getter(handler)
    with pytest.raises(FetchStopped):
        get(OLD)
    assert get.stopped
    n = len(calls)
    with pytest.raises(FetchStopped):
        get(JOINT)
    assert len(calls) == n


def test_getter_stops_when_budget_is_used():
    calls = []

    def handler(req):
        calls.append(req.url)
        return httpx.Response(200, text="ok")

    get = _getter(handler, budget=2)
    get(OLD)
    get(JOINT)
    with pytest.raises(FetchStopped):
        get(AGENDA_URL)
    assert get.stopped and len(calls) == 2
