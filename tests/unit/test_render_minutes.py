import json
from datetime import date, datetime, timezone

from mediawg_dashboard.minutes import (
    ArchivedMinutes,
    Meeting,
    SpecMinutes,
    Topic,
    build_index,
    format_meeting_date,
    minutes_stats,
)
from mediawg_dashboard.model import RepoStats, Spec, SpecMeta, SpecStatus
from mediawg_dashboard.render import data_js, render_index, render_minutes

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
EME = SpecMeta(shortname="encrypted-media", title="Encrypted Media Extensions",
               repo="w3c/encrypted-media", w3c_shortname="encrypted-media", aliases=["EME"])
URL = "https://www.w3.org/2026/11/12-mediawg-minutes.html"


def _meetings():
    return [
        Meeting(url=URL, date=date(2026, 11, 12), title="Media WG meeting / Encrypted Media Extensions",
                topics=[
                    Topic(id="ffff", title="Continuous Key Rotation", text="rotate keys", specs=["encrypted-media"]),
                    Topic(id="2ed9", title="KeyStatus on remove()", resolutions=["Keep it"],
                          issues=["w3c/encrypted-media#571"], specs=["encrypted-media"]),
                ]),
        Meeting(url="https://www.w3.org/2020/05/12-mediawg-minutes.html", date=date(2020, 5, 12),
                title="Media WG call", topics=[Topic(id="t1", title="TPAC <F2F>", specs=[])]),
    ]


def _archived():
    return ArchivedMinutes(url="https://www.w3.org/2019/09/16-mediawg-minutes.html",
                           date=date(2019, 9, 16), title="Minutes from Media WG TPAC 2019")


def _index():
    return build_index(_meetings(), [EME])


def _spec():
    return Spec(meta=EME, status=SpecStatus(stage="WD"), stats=RepoStats(open_issues_count=1, open_prs_count=0))


# --- pure helpers -------------------------------------------------------------

def test_format_meeting_date_has_no_leading_zero():
    assert format_meeting_date(date(2026, 3, 1)) == "1 Mar 2026"


def test_minutes_stats_counts_and_span():
    s = minutes_stats(_meetings(), [_archived()])
    assert s == {"meetings": 2, "topics": 3, "resolutions": 1, "tagged": 2,
                 "latest": date(2026, 11, 12), "archived": 1, "archived_first_year": 2019}


def test_minutes_stats_empty():
    assert minutes_stats([])["meetings"] == 0
    assert minutes_stats([])["latest"] is None


# --- Minutes page -------------------------------------------------------------

def test_minutes_page_latest_tile_splits_day_month_and_year():
    html = render_minutes(_index(), _meetings(), NOW)
    tile = html.split("Latest minutes")[0].rsplit('class="stat"', 1)[1] + html.split("Latest minutes")[1][:200]
    assert "12 Nov" in tile and "2026" in tile


def test_both_pages_share_the_head_with_their_own_title():
    assert "<title>MediaWG · Minutes</title>" in render_minutes(_index(), _meetings(), NOW)
    assert "<title>MediaWG · Ledger</title>" in render_index([_spec()], NOW)


def test_status_only_css_stays_off_the_minutes_page():
    assert "footer .legend" not in render_minutes(_index(), _meetings(), NOW)
    assert "footer .legend" in render_index([_spec()], NOW)


def test_minutes_page_marks_minutes_tab_current():
    html = render_minutes(_index(), _meetings(), NOW)
    assert '<a href="minutes.html" target="_self" aria-current="page">Minutes</a>' in html
    assert '<a href="index.html" target="_self">Status</a>' in html


def test_minutes_page_lists_meetings_newest_first_with_topic_anchors():
    html = render_minutes(_index(), _meetings(), NOW)
    assert html.index("12 Nov 2026") < html.index("12 May 2020")
    assert f'href="{URL}#ffff"' in html


def test_minutes_page_shows_spec_tag_and_issue_link():
    html = render_minutes(_index(), _meetings(), NOW)
    assert '<span class="spec-tag">EME</span>' in html
    assert '<a class="mtopic-issue" href="https://github.com/w3c/encrypted-media/issues/571">#571</a>' in html
    assert "◇" not in html  # refs may be PRs; no issue glyph


def test_minutes_page_marks_resolved_topics_and_spells_out_resolutions():
    html = render_minutes(_index(), _meetings(), NOW)
    assert '<span class="mtopic-res" title="Keep it">resolved</span>' in html
    assert "2 topics · 1 resolution<" in html


def test_minutes_page_escapes_topic_titles():
    html = render_minutes(_index(), _meetings(), NOW)
    assert "TPAC &lt;F2F&gt;" in html and "TPAC <F2F>" not in html


def test_minutes_page_has_search_controls_and_loads_data_then_script():
    html = render_minutes(_index(), _meetings(), NOW)
    for needle in ('id="mq"', 'id="mspec"', 'id="myear"', 'id="mres"', 'id="msort"', 'aria-live="polite"'):
        assert needle in html
    assert html.index('src="minutes-data.js"') < html.index('src="minutes-search.js"')
    assert '<option value="encrypted-media">EME</option>' in html
    assert '<option value="2020">2020</option>' in html


def test_minutes_page_never_shows_attendees():
    assert "Attendees" not in render_minutes(_index(), _meetings(), NOW)


def test_both_pages_name_the_window_from_one_label():
    from mediawg_dashboard.minutes import WINDOW_LABEL
    assert f"Meetings · {WINDOW_LABEL}" in render_minutes(_index(), _meetings(), NOW)
    assert f"none in the {WINDOW_LABEL}" in render_index([_spec()], NOW, minutes={})


def test_minutes_page_empty_state():
    html = render_minutes(build_index([], [EME]), [], NOW)
    assert "No minutes in the last 6 months yet" in html
    assert '<p class="marchived-note">' not in html


def test_minutes_page_explains_link_only_older_minutes():
    a = _archived()
    html = render_minutes(build_index(_meetings(), [EME], [a]), _meetings(), NOW, [a])
    assert "1 older minutes, back to 2019, are not indexed" in html
    assert '<a href="#year=2019" target="_self">2019</a>' in html
    assert "+ 1 older, link only (since 2019)" in html
    assert '<option value="2019">2019</option>' in html  # year filter covers link-only rows


def test_minutes_page_browse_list_shows_only_indexed_meetings():
    a = _archived()
    html = render_minutes(build_index(_meetings(), [EME], [a]), _meetings(), NOW, [a])
    browse = html.split('id="mbrowse"')[1].split('<p class="marchived-note">')[0]
    assert a.url not in browse


def test_minutes_data_js_is_parseable_and_safe():
    js = data_js("MINUTES_INDEX", _index())
    assert js.startswith("window.MINUTES_INDEX = ") and js.endswith(";\n")
    payload = json.loads(js[len("window.MINUTES_INDEX = "):-2])
    assert payload["meetings"][0]["date"] == "2026-11-12"
    assert "</" not in js  # can't close a script tag even if inlined


# --- Status page: tabs + "Last in minutes" ------------------------------------

def test_status_page_marks_status_tab_current():
    html = render_index([_spec()], NOW)
    assert '<a href="index.html" target="_self" aria-current="page">Status</a>' in html


def test_panel_last_in_minutes_links_topic_and_filtered_tab():
    summary = SpecMinutes(total=37, latest_date=date(2026, 11, 12), latest_title="Continuous Key Rotation",
                          latest_url=URL + "#ffff", latest_more=2)
    html = render_index([_spec()], NOW, minutes={"encrypted-media": summary})
    assert "Last in minutes" in html
    assert f'href="{URL}#ffff"' in html and "12 Nov 2026 · Continuous Key Rotation" in html
    assert "+2 more that day" in html
    assert 'href="minutes.html#spec=encrypted-media" target="_self"' in html and "all 37" in html


def test_panel_last_in_minutes_omits_more_when_single_topic():
    summary = SpecMinutes(total=1, latest_date=date(2026, 11, 12), latest_title="X",
                          latest_url=URL + "#a", latest_more=0)
    html = render_index([_spec()], NOW, minutes={"encrypted-media": summary})
    assert "more that day" not in html


def test_panel_last_in_minutes_none_found():
    html = render_index([_spec()], NOW, minutes={})
    panel = html.split("Last in minutes")[1].split("</dd>")[0]
    assert "none in the last 6 months" in panel


def test_panel_last_in_minutes_unknown_shows_dash():
    html = render_index([_spec()], NOW, minutes=None)
    panel = html.split("Last in minutes")[1].split("</dd>")[0]
    assert '<span class="dash">—</span>' in panel
