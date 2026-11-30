from mediawg_dashboard.cli import _safe, cmd_brief, main


def test_brief_command_returns_zero():
    assert cmd_brief() == 0


def test_safe_returns_the_value_on_success():
    failed: set[str] = set()
    assert _safe("x", lambda: 42, None, failed, "k") == 42
    assert failed == set()


def test_safe_degrades_and_records_the_failure_key():
    failed: set[str] = set()

    def boom():
        raise RuntimeError("api down")

    assert _safe("x", boom, None, failed, "k") is None
    assert failed == {"k"}


def test_safe_shares_one_key_across_several_calls():
    """The three activity calls all record "activity", so any one failing marks
    the whole axis unknown instead of reporting a partial count."""
    failed: set[str] = set()

    def boom():
        raise RuntimeError("api down")

    _safe("a", lambda: [1], None, failed, "activity")
    _safe("b", boom, None, failed, "activity")
    assert failed == {"activity"}


def test_no_args_returns_nonzero():
    assert main([]) != 0


def test_unknown_command_returns_nonzero():
    assert main(["wat"]) != 0


def test_refresh_minutes_falls_back_to_cache_on_failure(tmp_path, monkeypatch):
    from datetime import date

    from mediawg_dashboard import cli
    from mediawg_dashboard.fetch.minutes import save_cache
    from mediawg_dashboard.minutes import Meeting, MinutesCache, Topic
    from mediawg_dashboard.model import SpecMeta

    path = tmp_path / "minutes_cache.json"
    url = "https://www.w3.org/2026/11/12-mediawg-minutes.html"
    aged = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
    save_cache(path, MinutesCache(meetings={
        url: Meeting(url=url, date=date(2026, 11, 12), title="Media WG",
                     topics=[Topic(id="a", title="EME keys")]),
        aged: Meeting(url=aged, date=date(2025, 3, 11), title="Media WG call"),
    }))
    monkeypatch.setattr(cli, "MINUTES_CACHE_PATH", path)
    monkeypatch.setattr(cli, "fetch_agenda_names", lambda c: [])

    def boom(*a, **k):
        raise RuntimeError("w3.org down")

    monkeypatch.setattr(cli, "refresh_minutes", boom)
    metas = [SpecMeta(shortname="encrypted-media", title="Encrypted Media Extensions",
                      repo="w3c/encrypted-media", w3c_shortname="x", aliases=["EME"])]
    meetings, archived = cli._refresh_minutes(None, metas, date(2026, 11, 30))
    assert [m.url for m in meetings] == [url]
    assert meetings[0].topics[0].specs == ["encrypted-media"]  # re-tagged from cache
    assert [a.url for a in archived] == [aged]  # aged out of the window: link-only
