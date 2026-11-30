from datetime import date

import pytest

from mediawg_dashboard.fetch.minutes import (
    FetchStopped,
    PoliteGetter,
    Response,
    curl_fetch,
    is_challenge,
    load_cache,
    parse_curl_output,
    refresh_minutes,
    save_cache,
)
from mediawg_dashboard.minutes import MAILING_LIST_BASE, MailPost, Meeting, MinutesCache, Topic

TODAY = date(2026, 11, 30)  # index window starts 2026-05-31
OLD = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
OLD_MAILED = "https://www.w3.org/2023/09/15-webrtc-minutes.html"
MAILED = "https://www.w3.org/2026/09/08-mediawg-minutes.html"
AGENDA_URL = "https://www.w3.org/2026/10/13-mediawg-minutes.html"
SEP = f"{MAILING_LIST_BASE}2026Sep/"
NOV = f"{MAILING_LIST_BASE}2026Nov/"


def _page(title: str, topic: str) -> str:
    return f"<html><head><title>{title} &ndash; 1 May 2025</title></head><body><section><h3 id=t1>{topic}</h3><p>text</p></section></body></html>"


class FakeSite:
    """A fake getter: URL -> body; unknown URLs are missing (None). A FetchStopped
    value trips the breaker, like PoliteGetter after a bot check or a 429."""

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
        MAILING_LIST_BASE: '<a href="2023Sep/">x</a><a href="2026Sep/">y</a><a href="2026Nov/">z</a>',
        f"{MAILING_LIST_BASE}2023Sep/": '<a href="0006.html">Minutes from Media WG and WebRTC joint</a>',
        f"{MAILING_LIST_BASE}2023Sep/0006.html": f"see {OLD_MAILED}",
        SEP: '<a href="0002.html">Minutes from Media WG 8 September</a>',
        SEP + "0002.html": f"see {MAILED}",
        NOV: "",
        MAILED: _page("Media WG", "EME and WebRTC"),
        AGENDA_URL: _page("Media WG", "Agenda topic"),
    }


# --- refresh_minutes ----------------------------------------------------------

def test_refresh_fetches_mail_agenda_and_probe_sources_inside_the_window():
    pages = _base_pages()
    probe = "https://www.w3.org/2026/11/12-mediawg-minutes.html"
    pages[probe] = _page("Media WG", "Probe topic")
    cache = MinutesCache()
    meetings = refresh_minutes(
        FakeSite(pages), ["2026-10-13-Media_Working_Group_Teleconference-agenda.md"], cache, TODAY
    )
    assert {m.url for m in meetings} == {MAILED, AGENDA_URL, probe}
    assert cache.months["2026Sep"] == {
        "0002.html": MailPost(subject="Minutes from Media WG 8 September", urls=[MAILED])
    }


def test_refresh_never_fetches_minutes_older_than_the_window():
    site = FakeSite(_base_pages())
    cache = MinutesCache()
    refresh_minutes(site, ["2020-05-12-x-agenda.md"], cache, TODAY)
    assert OLD_MAILED not in site.calls
    assert "https://www.w3.org/2020/05/12-mediawg-minutes.html" not in site.calls
    # ...but its mail post is recorded, so it can be listed link-only.
    assert cache.months["2023Sep"]["0006.html"].urls == [OLD_MAILED]


def test_refresh_returns_untagged_meetings():
    meetings = refresh_minutes(FakeSite(_base_pages()), [], MinutesCache(), TODAY)
    assert all(not t.specs for m in meetings for t in m.topics)


def test_refresh_skips_final_cached_pages_and_scanned_months():
    site = FakeSite(_base_pages())
    cache = MinutesCache(
        months={"2026Sep": {"0002.html": MailPost(subject="s", urls=[MAILED])}},
        meetings={MAILED: Meeting(url=MAILED, date=date(2026, 9, 8), title="Media WG")},
    )
    refresh_minutes(site, [], cache, TODAY)
    assert MAILED not in site.calls
    assert SEP not in site.calls


def test_refresh_rescans_current_month_but_reads_only_new_posts():
    pages = _base_pages()
    pages[NOV] = '<a href="0001.html">Minutes 3 Nov</a><a href="0002.html">Minutes 10 Nov</a>'
    pages[NOV + "0002.html"] = f"see {AGENDA_URL}"
    site = FakeSite(pages)
    cache = MinutesCache(months={"2026Nov": {"0001.html": MailPost(subject="Minutes 3 Nov", urls=[MAILED])}})
    refresh_minutes(site, [], cache, TODAY)
    assert NOV in site.calls and NOV + "0002.html" in site.calls
    assert NOV + "0001.html" not in site.calls
    assert cache.months["2026Nov"]["0002.html"] == MailPost(subject="Minutes 10 Nov", urls=[AGENDA_URL])


def test_refresh_records_missing_pages_and_keeps_cached_on_missing():
    recent = "https://www.w3.org/2026/11/24-mediawg-minutes.html"
    cache = MinutesCache(meetings={recent: Meeting(url=recent, date=date(2026, 11, 24), title="Kept")})
    meetings = refresh_minutes(FakeSite(_base_pages()), [], cache, TODAY)  # recent -> None
    assert any(m.title == "Kept" for m in meetings)
    assert recent not in cache.missing
    assert "https://www.w3.org/2026/11/23-mediawg-minutes.html" in cache.missing


def test_refresh_keeps_cached_page_when_fetch_errors():
    pages = _base_pages()
    pages[AGENDA_URL] = RuntimeError("curl failed")
    cache = MinutesCache(meetings={AGENDA_URL: Meeting(
        url=AGENDA_URL, date=date(2026, 10, 13), title="Cached",
        topics=[Topic(id="a", title="t")])})
    meetings = refresh_minutes(FakeSite(pages), ["2026-10-13-x-agenda.md"], cache, TODAY)
    assert next(m for m in meetings if m.url == AGENDA_URL).title == "Cached"


def test_refresh_keeps_going_when_one_page_fails_to_parse(monkeypatch):
    from mediawg_dashboard.fetch import minutes as fm

    real = fm.parse_minutes

    def flaky(html, url):
        if url == MAILED:
            raise ValueError("odd page")
        return real(html, url)

    monkeypatch.setattr(fm, "parse_minutes", flaky)
    meetings = refresh_minutes(FakeSite(_base_pages()), ["2026-10-13-x-agenda.md"], MinutesCache(), TODAY)
    assert [m.url for m in meetings] == [AGENDA_URL]


def test_refresh_survives_mailing_list_outage():
    pages = _base_pages()
    pages[MAILING_LIST_BASE] = RuntimeError("down")
    meetings = refresh_minutes(FakeSite(pages), ["2026-10-13-x-agenda.md"], MinutesCache(), TODAY)
    assert [m.url for m in meetings] == [AGENDA_URL]


def test_refresh_keeps_previous_month_scan_when_a_month_fails():
    pages = _base_pages()
    pages[NOV] = RuntimeError("down")
    kept = {"0001.html": MailPost(subject="s", urls=[AGENDA_URL])}
    cache = MinutesCache(months={"2026Nov": dict(kept)})
    refresh_minutes(FakeSite(pages), [], cache, TODAY)
    assert cache.months["2026Nov"] == kept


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
    pages[SEP] = FetchStopped("list")
    site = FakeSite(pages)
    cache = MinutesCache()
    refresh_minutes(site, [], cache, TODAY)
    assert "2023Sep" in cache.months and "2026Sep" not in cache.months
    assert site.page_calls() == []


def test_refresh_prunes_probes_that_are_no_longer_candidates():
    stale = "https://www.w3.org/2026/01/02-mediawg-minutes.html"
    cache = MinutesCache(missing={stale: date(2026, 1, 2)})
    refresh_minutes(FakeSite(_base_pages()), [], cache, TODAY)
    assert stale not in cache.missing


# --- cache --------------------------------------------------------------------

def test_cache_round_trip(tmp_path):
    path = tmp_path / "c.json"
    cache = MinutesCache(months={"2026Nov": {"0001.html": MailPost(subject="Minutes", urls=[OLD])}},
                         missing={MAILED: TODAY},
                         meetings={OLD: Meeting(url=OLD, date=date(2025, 3, 11), title="Media WG")})
    save_cache(path, cache)
    assert load_cache(path) == cache


def test_load_cache_absent_corrupt_or_old_schema_is_empty(tmp_path):
    assert load_cache(tmp_path / "nope.json") == MinutesCache()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert load_cache(bad) == MinutesCache()
    old = tmp_path / "old.json"
    old.write_text('{"months": {"2026Nov": {"0001.html": ["https://x"]}}}')  # pre-subject schema
    assert load_cache(old) == MinutesCache()


# --- curl transport + bot-check detection ------------------------------------

def test_parse_curl_output_splits_body_from_trailer():
    r = parse_curl_output("<html>a\nb</html>\n200\t\t")
    assert r == Response(200, "", False, "<html>a\nb</html>")


def test_parse_curl_output_reads_retry_after():
    assert parse_curl_output("x\n429\t7\t").retry_after == "7"


def test_challenge_detected_by_cf_mitigated_header():
    assert parse_curl_output("<html></html>\n403\t\tchallenge").challenged


def test_challenge_detected_by_just_a_moment_page():
    assert is_challenge(429, "", "<!DOCTYPE html><html><head><title>Just a moment...</title>")
    assert not is_challenge(200, "", "<title>Just a moment</title> as page content")
    assert not is_challenge(404, "", "<title>Not found</title>")


def test_curl_fetch_raises_when_curl_fails(monkeypatch):
    class Done:
        returncode, stdout, stderr = 6, b"", b"Could not resolve host"

    monkeypatch.setattr("mediawg_dashboard.fetch.minutes.subprocess.run", lambda *a, **k: Done())
    with pytest.raises(RuntimeError, match="Could not resolve host"):
        curl_fetch(OLD)


def test_curl_fetch_tolerates_invalid_utf8(monkeypatch):
    class Done:
        returncode, stdout, stderr = 0, b"caf\xed latin-1 mail\n200\t\t", b""

    monkeypatch.setattr("mediawg_dashboard.fetch.minutes.subprocess.run", lambda *a, **k: Done())
    assert curl_fetch(OLD).body == "caf\ufffd latin-1 mail"


def test_curl_fetch_passes_no_auth_and_follows_redirects(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, b"ok\n200\t\t", b""

    def run(cmd, **kw):
        seen["cmd"] = cmd
        return Done()

    monkeypatch.setattr("mediawg_dashboard.fetch.minutes.subprocess.run", run)
    assert curl_fetch(OLD).body == "ok"
    assert "-L" in seen["cmd"] and not any("authorization" in c.lower() for c in seen["cmd"])


# --- PoliteGetter -------------------------------------------------------------

def _getter(replies, **kw):
    """PoliteGetter over a scripted fetch; ``replies`` is a list of Responses
    (the last one repeats). Returns (getter, calls)."""
    calls = []

    def fetch(url):
        calls.append(url)
        return replies[min(len(calls), len(replies)) - 1]

    return PoliteGetter(fetch, pause=0, **kw), calls


def _r(status, body="body", retry_after="", challenged=False):
    return Response(status, retry_after, challenged, body)


@pytest.fixture
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr("mediawg_dashboard.fetch.minutes.time.sleep", sleeps.append)
    return sleeps


@pytest.mark.parametrize("status,expected", [(200, "body"), (404, None), (403, None), (410, None)])
def test_getter_maps_missing_statuses_to_none(status, expected):
    get, _ = _getter([_r(status)])
    assert get(OLD) == expected


def test_getter_stops_on_bot_check_instead_of_marking_missing():
    get, calls = _getter([_r(403, challenged=True)])
    with pytest.raises(FetchStopped):
        get(OLD)
    assert get.stopped
    with pytest.raises(FetchStopped):
        get(MAILED)
    assert len(calls) == 1


def test_getter_raises_on_server_error_after_retries(no_sleep):
    get, _ = _getter([_r(503)])
    with pytest.raises(RuntimeError, match="HTTP 503"):
        get(OLD)
    assert not get.stopped  # a 5xx is a page error, not a reason to stop the run


def test_getter_honours_retry_after_then_succeeds(no_sleep):
    get, _ = _getter([_r(429, retry_after="7"), _r(200, "ok")])
    assert get(OLD) == "ok"
    assert 7.0 in no_sleep


def test_getter_caps_retry_after(no_sleep):
    get, _ = _getter([_r(429, retry_after="9999"), _r(200, "ok")])
    get(OLD)
    assert max(no_sleep) == 60


def test_getter_trips_after_persistent_429_and_makes_no_more_requests(no_sleep):
    get, calls = _getter([_r(429)])
    with pytest.raises(FetchStopped):
        get(OLD)
    assert get.stopped
    n = len(calls)
    with pytest.raises(FetchStopped):
        get(MAILED)
    assert len(calls) == n


def test_getter_stops_when_budget_is_used():
    get, calls = _getter([_r(200, "ok")], budget=2)
    get(OLD)
    get(MAILED)
    with pytest.raises(FetchStopped):
        get(AGENDA_URL)
    assert get.stopped and len(calls) == 2


def test_refresh_drops_text_of_pages_that_aged_out_but_keeps_the_title():
    aged = Meeting(url=OLD, date=date(2025, 3, 11), title="Media WG call",
                   topics=[Topic(id="a", title="t", text="long discussion")])
    cache = MinutesCache(meetings={OLD: aged})
    refresh_minutes(FakeSite(_base_pages()), [], cache, TODAY)
    assert cache.meetings[OLD].topics == [] and cache.meetings[OLD].title == "Media WG call"
