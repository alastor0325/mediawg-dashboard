from datetime import date

from mediawg_dashboard.minutes import (
    ArchivedMinutes,
    MailPost,
    Meeting,
    clean_subject,
    date_words,
    group_title,
    split_by_window,
    index_window_start,
    MinutesCache,
    Topic,
    agenda_dates,
    archive_months,
    build_index,
    canonical_minutes_url,
    extract_minutes_urls,
    issue_links,
    minutes_group,
    minutes_posts,
    minutes_url_for,
    month_needs_scan,
    parse_minutes,
    recent_dates,
    spec_names,
    spec_minutes_summaries,
    tag_meeting,
    url_needs_fetch,
)
from mediawg_dashboard.model import SpecMeta

EME_URL = "https://www.w3.org/2026/11/12-mediawg-minutes.html"

# Trimmed from the real scribe.perl output (2026-11-12 and 2020-05-12 minutes).
MINUTES_HTML = """<!DOCTYPE html><html><head>
<title>Media WG meeting / Encrypted Media Extensions &ndash; 12 November 2026</title></head>
<body>
<h1>&ndash; DRAFT &ndash;<br>Media WG meeting / Encrypted Media Extensions</h1>
<h2>12 November 2026</h2>
<h2>Attendees</h2><div><dl><dt>Present</dt><dd>Jer, Xiaohan, Chris</dd></dl></div>
<h2>Meeting minutes</h2>
<section><p id=1a03 class=irc><cite>&lt;cpn&gt;</cite> agenda: see link</p></section>
<section>
<h3 id=ffff>Continuous Key Rotation</h3>
<p id=2074 class=summary><a href="https://docs.google.com/x">slides</a> (from slide 44)</p>
<p id=bdd4 class="phone s01"><cite>Xiaohan:</cite> I previously proposed relaxing generateRequest<br>
<span id=8d54>&hellip; We found   some complexity</span></p>
<p id=dc64 class="phone s02"><cite>Jer:</cite> Is it the key or the data?</p>
</section>
<section>
<h3 id=2ed9>Clarify KeyStatus behaviour on remove()</h3>
<p id=aa class=summary><a href="https://github.com/w3c/encrypted-media/issues/571">https://github.com/w3c/encrypted-media/issues/571</a></p>
<p id=r01 class=resolution><strong>Resolution:</strong> Keep the released status until close()</p>
</section>
<section>
<h3 id=5ef7>Managed Media Source</h3>
<p id=bb class="phone s01"><cite>Jer:</cite> See <a href="https://github.com/w3c/media-source/pull/360#discussion">PR</a></p>
</section>
<h2>Summary of resolutions</h2>
<ol><li><a href="#r01">Keep the released status until close()</a></li></ol>
<h2>Diagnostics</h2><p>Succeeded: s/foo/bar/</p>
</body></html>"""


def _meta(shortname, title, repo, aliases=None):
    return SpecMeta(
        shortname=shortname, title=title, repo=repo, w3c_shortname=shortname,
        aliases=aliases or [],
    )


METAS = [
    _meta("encrypted-media", "Encrypted Media Extensions", "w3c/encrypted-media", ["EME"]),
    _meta("media-source", "Media Source Extensions", "w3c/media-source", ["MSE", "Managed Media Source"]),
    _meta("webcodecs", "WebCodecs", "w3c/webcodecs", ["Web Codecs"]),
]


# --- URLs ---------------------------------------------------------------------

def test_canonical_url_forces_https_and_drops_fragment_and_query():
    assert canonical_minutes_url("http://www.w3.org/2026/11/12-mediawg-minutes.html#ffff") == EME_URL
    assert canonical_minutes_url(EME_URL + "?x=1") == EME_URL


def test_canonical_url_rejects_non_minutes():
    assert canonical_minutes_url("https://www.w3.org/2026/11/12-mediawg-irc.txt") is None
    assert canonical_minutes_url("https://example.org/2026/11/12-mediawg-minutes.html") is None


def test_extract_minutes_urls_dedupes_and_sorts_any_group():
    text = (
        "see https://www.w3.org/2023/09/15-webrtc-minutes.html and "
        "<a href=\"https://www.w3.org/2023/09/11-mediawg-minutes.html#t01\">x</a> "
        "again http://www.w3.org/2023/09/11-mediawg-minutes.html."
    )
    assert extract_minutes_urls(text) == [
        "https://www.w3.org/2023/09/11-mediawg-minutes.html",
        "https://www.w3.org/2023/09/15-webrtc-minutes.html",
    ]


def test_minutes_url_for_pads_month_and_day():
    assert minutes_url_for(date(2020, 5, 2)) == "https://www.w3.org/2020/05/02-mediawg-minutes.html"


def test_archive_months_reads_month_folders():
    html = '<a href="2026Nov/">Nov</a> <a href="2019May/">May</a> <a href="../">up</a>'
    assert archive_months(html) == ["2019May", "2026Nov"]


def test_minutes_post_hrefs_keeps_only_minutes_subjects():
    html = (
        '<li><a id="msg3" href="0003.html">Minutes from Media WG meetings at TPAC 2026</a></li>'
        '<li><a id="msg4" href="0004.html">Agenda for 10 Nov</a></li>'
        '<li><a id="msg5" href="0005.html">Re: [minutes] Media WG 4 Nov</a></li>'
    )
    assert minutes_posts(html) == [
        ("0003.html", "Minutes from Media WG meetings at TPAC 2026"),
        ("0005.html", "Re: [minutes] Media WG 4 Nov"),
    ]


def test_minutes_posts_unescapes_subjects():
    html = '<a id="m" href="0001.html">Minutes: WebRTC &amp; Media WG joint</a>'
    assert minutes_posts(html) == [("0001.html", "Minutes: WebRTC & Media WG joint")]


def test_clean_subject_drops_reply_and_list_prefixes():
    assert clean_subject("Re: [minutes] Minutes from Media WG 4 Nov") == "Minutes from Media WG 4 Nov"
    assert clean_subject("Fwd: Re: Minutes") == "Minutes"
    assert clean_subject("Minutes from TPAC") == "Minutes from TPAC"


def test_agenda_dates_parses_teleconference_and_joint_names():
    names = [
        "2020-05-12-Media_Working_Group_Teleconference-agenda.md",
        "2022-04-25-WebRTC_Working_Group_Media_Working_Group_Joint_Meeting-agenda.md",
        "2024-06-18.pdf",
        "README.md",
    ]
    assert agenda_dates(names) == [date(2020, 5, 12), date(2022, 4, 25)]


def test_recent_dates_counts_back_including_today():
    assert recent_dates(date(2026, 11, 30), 3) == [date(2026, 11, 30), date(2026, 11, 29), date(2026, 11, 28)]


# --- Parsing ------------------------------------------------------------------

def test_parse_minutes_reads_date_and_title_without_the_date_suffix():
    m = parse_minutes(MINUTES_HTML, EME_URL)
    assert m.date == date(2026, 11, 12)
    assert m.title == "Media WG meeting / Encrypted Media Extensions"


def test_parse_minutes_one_topic_per_h3_with_anchor():
    m = parse_minutes(MINUTES_HTML, EME_URL)
    assert [(t.id, t.title) for t in m.topics] == [
        ("ffff", "Continuous Key Rotation"),
        ("2ed9", "Clarify KeyStatus behaviour on remove()"),
        ("5ef7", "Managed Media Source"),
    ]


def test_parse_minutes_text_drops_speaker_names_and_collapses_whitespace():
    t = parse_minutes(MINUTES_HTML, EME_URL).topics[0]
    assert "Xiaohan" not in t.text and "Jer" not in t.text
    assert "I previously proposed relaxing generateRequest" in t.text
    assert "We found some complexity" in t.text
    assert "  " not in t.text


def test_parse_minutes_never_indexes_attendees_or_diagnostics():
    m = parse_minutes(MINUTES_HTML, EME_URL)
    blob = " ".join(t.text + " ".join(t.resolutions) for t in m.topics)
    assert "Present" not in blob and "Succeeded" not in blob


def test_parse_minutes_extracts_resolutions_without_label():
    t = parse_minutes(MINUTES_HTML, EME_URL).topics[1]
    assert t.resolutions == ["Keep the released status until close()"]
    assert "Resolution:" not in t.text


def test_parse_minutes_extracts_github_issue_and_pr_refs():
    m = parse_minutes(MINUTES_HTML, EME_URL)
    assert m.topics[1].issues == ["w3c/encrypted-media#571"]
    assert m.topics[2].issues == ["w3c/media-source#360"]


def test_parse_minutes_joins_urls_split_by_wbr():
    html = (
        "<html><head><title>Media WG &ndash; 1 May 2020</title></head><body><h3 id=t1>T</h3>"
        "<p class=summary><a href='https://docs.google.com/x'>https://<wbr>docs.google.com/<wbr>x</a> (slide 4)</p></body></html>"
    )
    t = parse_minutes(html, "https://www.w3.org/2020/05/01-mediawg-minutes.html").topics[0]
    assert "https://docs.google.com/x (slide 4)" in t.text


def test_parse_minutes_tolerates_anchors_without_href():
    html = (
        "<html><head><title>Media WG &ndash; 1 May 2020</title></head><body>"
        "<h3 id=t1>Topic</h3><a name=x>anchor</a><p><a>no href</a> text</p></body></html>"
    )
    t = parse_minutes(html, "https://www.w3.org/2020/05/01-mediawg-minutes.html").topics[0]
    assert t.issues == [] and "text" in t.text


def test_parse_minutes_bare_link_sibling_is_a_ref():
    html = (
        "<html><head><title>Media WG &ndash; 1 May 2020</title></head><body>"
        "<h3 id=t1>Topic</h3><a href='https://github.com/w3c/webcodecs/issues/9'>#9</a></body></html>"
    )
    t = parse_minutes(html, "https://www.w3.org/2020/05/01-mediawg-minutes.html").topics[0]
    assert t.issues == ["w3c/webcodecs#9"]


def test_parse_minutes_with_no_topics_returns_empty_list():
    html = "<html><head><title>Media WG &ndash; 1 May 2020</title></head><body></body></html>"
    m = parse_minutes(html, "https://www.w3.org/2020/05/01-mediawg-minutes.html")
    assert m.topics == [] and m.title == "Media WG"


# --- Spec tagging -------------------------------------------------------------

def test_spec_names_are_title_then_aliases():
    assert spec_names(METAS[0]) == ["Encrypted Media Extensions", "EME"]


def test_tag_meeting_by_alias_in_topic_title():
    m = Meeting(url=EME_URL, date=date(2026, 1, 1), title="Media WG",
                topics=[Topic(id="a", title="EME: persistent usage record")])
    assert tag_meeting(m, METAS).topics[0].specs == ["encrypted-media"]


def test_tag_meeting_alias_needs_word_boundary():
    m = Meeting(url=EME_URL, date=date(2026, 1, 1), title="Media WG",
                topics=[Topic(id="a", title="Themes for TPAC")])
    assert tag_meeting(m, METAS).topics[0].specs == []


def test_tag_meeting_by_linked_repo():
    m = Meeting(url=EME_URL, date=date(2026, 1, 1), title="Media WG",
                topics=[Topic(id="a", title="Issue triage", issues=["w3c/webcodecs#12"])])
    assert tag_meeting(m, METAS).topics[0].specs == ["webcodecs"]


def test_tag_meeting_untagged_topic_inherits_meeting_title_specs():
    m = tag_meeting(parse_minutes(MINUTES_HTML, EME_URL), METAS)
    # Own title/links say nothing, so it inherits "Encrypted Media Extensions" from the meeting title.
    assert m.topics[0].specs == ["encrypted-media"]
    # Own tag wins: MMS is MSE even inside an EME meeting.
    assert m.topics[2].specs == ["media-source"]


def test_tag_meeting_keeps_spec_order_stable_and_unique():
    m = Meeting(url=EME_URL, date=date(2026, 1, 1), title="Media WG",
                topics=[Topic(id="a", title="MSE and EME", issues=["w3c/media-source#1"])])
    assert tag_meeting(m, METAS).topics[0].specs == ["encrypted-media", "media-source"]


# --- Cache policy -------------------------------------------------------------

TODAY = date(2026, 11, 30)


def test_month_needs_scan_when_never_seen():
    assert month_needs_scan("2024Jun", MinutesCache(), TODAY)


def test_month_needs_scan_current_and_previous_month_every_run():
    cache = MinutesCache(months={"2026Nov": {}, "2026Oct": {}, "2026Sep": {}})
    assert month_needs_scan("2026Nov", cache, TODAY)
    assert month_needs_scan("2026Oct", cache, TODAY)
    assert not month_needs_scan("2026Sep", cache, TODAY)


def test_month_needs_scan_previous_month_across_year_boundary():
    cache = MinutesCache(months={"2025Dec": {}})
    assert month_needs_scan("2025Dec", cache, date(2026, 1, 5))


def _cached(url, d):
    return Meeting(url=url, date=d, title="Media WG")


def test_url_needs_fetch_never_fetches_outside_the_window():
    old = "https://www.w3.org/2024/06/18-mediawg-minutes.html"
    assert index_window_start(TODAY) > date(2024, 6, 18)
    assert not url_needs_fetch(old, MinutesCache(), TODAY)


def test_url_needs_fetch_new_url():
    assert url_needs_fetch(EME_URL, MinutesCache(), TODAY)


def test_url_needs_fetch_old_cached_meeting_is_final():
    url = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
    cache = MinutesCache(meetings={url: _cached(url, date(2025, 3, 11))})
    assert not url_needs_fetch(url, cache, TODAY)


def test_url_needs_fetch_recent_cached_meeting_is_refreshed():
    cache = MinutesCache(meetings={EME_URL: _cached(EME_URL, date(2026, 11, 12))})
    assert url_needs_fetch(EME_URL, cache, TODAY)


def test_url_needs_fetch_old_missing_url_is_not_reprobed():
    url = "https://www.w3.org/2024/06/11-mediawg-minutes.html"
    cache = MinutesCache(missing={url: date(2026, 1, 1)})
    assert not url_needs_fetch(url, cache, TODAY)


def test_url_needs_fetch_recent_missing_url_is_reprobed():
    url = "https://www.w3.org/2026/11/24-mediawg-minutes.html"
    cache = MinutesCache(missing={url: date(2026, 11, 29)})
    assert url_needs_fetch(url, cache, TODAY)


def test_url_needs_fetch_missing_url_stops_after_a_week():
    # Still inside the 30-day refresh window, but a probe that found nothing
    # for more than a week is left to the mailing-list scan.
    url = "https://www.w3.org/2026/11/20-mediawg-minutes.html"
    cache = MinutesCache(missing={url: date(2026, 11, 29)})
    assert not url_needs_fetch(url, cache, TODAY)


# --- Index + per-spec summary ------------------------------------------------

def _tagged():
    older = Meeting(
        url="https://www.w3.org/2025/03/11-mediawg-minutes.html", date=date(2025, 3, 11),
        title="Media WG", topics=[Topic(id="t1", title="EME: HDCP", specs=["encrypted-media"])],
    )
    newer = tag_meeting(parse_minutes(MINUTES_HTML, EME_URL), METAS)
    return [older, newer]


def test_build_index_sorts_meetings_newest_first_and_lists_specs():
    idx = build_index(_tagged(), METAS)
    assert [m["date"] for m in idx["meetings"]] == ["2026-11-12", "2025-03-11"]
    assert idx["meetings"][0]["date_label"] == "12 Nov 2026"
    assert idx["specs"][0] == {
        "shortname": "encrypted-media", "label": "EME",
        "names": ["Encrypted Media Extensions", "EME"],
    }


def test_build_index_topic_shape_has_no_attendee_field():
    topic = build_index(_tagged(), METAS)["meetings"][0]["topics"][1]
    assert set(topic) == {"id", "title", "text", "resolutions", "links", "specs"}
    assert topic["resolutions"] == ["Keep the released status until close()"]


def test_build_index_counts_resolutions_per_meeting():
    assert build_index(_tagged(), METAS)["meetings"][0]["resolutions"] == 1


def test_issue_links_short_label_for_own_repo_full_ref_elsewhere():
    links = issue_links(["w3c/encrypted-media#571", "whatwg/html#5306"], {"w3c/encrypted-media"})
    assert links == [
        {"label": "#571", "url": "https://github.com/w3c/encrypted-media/issues/571"},
        {"label": "whatwg/html#5306", "url": "https://github.com/whatwg/html/issues/5306"},
    ]


def test_build_index_link_labels_use_the_topic_spec_repo():
    topic = build_index(_tagged(), METAS)["meetings"][0]["topics"][1]
    assert topic["links"] == [{"label": "#571", "url": "https://github.com/w3c/encrypted-media/issues/571"}]


def test_build_index_spec_label_falls_back_to_title_without_alias():
    metas = [_meta("audio-session", "Audio Session", "w3c/audio-session")]
    assert build_index([], metas)["specs"][0]["label"] == "Audio Session"


def test_build_index_spec_label_is_the_shortest_name():
    # "Web Codecs" is an alias, but the title is the shorter, canonical label.
    labels = [s["label"] for s in build_index([], METAS)["specs"]]
    assert labels == ["EME", "MSE", "WebCodecs"]


def test_spec_minutes_summary_latest_day_and_totals():
    s = spec_minutes_summaries(_tagged())["encrypted-media"]
    assert s.total == 3
    assert s.latest_date == date(2026, 11, 12)
    assert s.latest_title == "Continuous Key Rotation"
    assert s.latest_url == EME_URL + "#ffff"
    assert s.latest_more == 1  # the other EME topic that day (MMS is MSE)


def test_spec_minutes_summary_absent_for_untagged_spec():
    assert "webcodecs" not in spec_minutes_summaries(_tagged())


# --- Index window: indexed vs link-only --------------------------------------

def _meeting(url, d, title="Media WG"):
    return Meeting(url=url, date=d, title=title, topics=[Topic(id="a", title="t")])


def test_split_by_window_indexes_recent_and_links_older():
    recent = "https://www.w3.org/2026/11/12-mediawg-minutes.html"
    aged = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
    mailed_old = "https://www.w3.org/2023/09/15-webrtc-minutes.html"
    mailed_recent = "https://www.w3.org/2026/10/27-mediawg-minutes.html"
    cache = MinutesCache(
        meetings={recent: _meeting(recent, date(2026, 11, 12)), aged: _meeting(aged, date(2025, 3, 11), "Media WG call")},
        months={"2023Sep": {"0006.html": MailPost(subject="Re: Minutes from Media WG and WebRTC joint", urls=[mailed_old])},
                "2026Oct": {"0001.html": MailPost(subject="Minutes 27 Oct", urls=[mailed_recent])}},
    )
    indexed, archived = split_by_window(cache, TODAY)
    assert [m.url for m in indexed] == [recent]
    assert archived == [
        ArchivedMinutes(url=aged, date=date(2025, 3, 11), title="Media WG call"),
        ArchivedMinutes(url=mailed_old, date=date(2023, 9, 15), title="webrtc minutes",
                        subject="Minutes from Media WG and WebRTC joint"),
    ]  # newest first; the mailed recent URL is not link-only


def test_split_by_window_never_titles_a_page_with_a_mail_subject():
    # One mail announced three TPAC days; its subject's date fits only one.
    urls = [f"https://www.w3.org/2022/09/{d}-mediawg-minutes.html" for d in (14, 15, 16)]
    cache = MinutesCache(months={"2022Sep": {"0001.html": MailPost(
        subject="Media WG - TPAC 2022 meeting - 2022-09-16", urls=urls)}})
    _, archived = split_by_window(cache, TODAY)
    assert {a.title for a in archived} == {"Media WG minutes"}
    assert {a.subject for a in archived} == {"Media WG - TPAC 2022 meeting - 2022-09-16"}


def test_group_title_names_media_wg_and_other_groups_by_slug():
    assert group_title("https://www.w3.org/2022/09/14-mediawg-minutes.html") == "Media WG minutes"
    assert group_title("https://www.w3.org/2022/09/14-tt-minutes.html") == "tt minutes"


def test_split_by_window_prefers_the_parsed_title_for_an_aged_page():
    url = "https://www.w3.org/2025/03/11-mediawg-minutes.html"
    cache = MinutesCache(
        meetings={url: _meeting(url, date(2025, 3, 11), "Media WG")},
        months={"2025Mar": {"0002.html": MailPost(subject="Minutes from Media WG meeting 11 March 2025", urls=[url])}},
    )
    _, archived = split_by_window(cache, TODAY)
    assert [a.title for a in archived] == ["Media WG"]


def test_date_words_spell_out_the_month():
    assert date_words(date(2024, 6, 18)) == "18 June 2024"


def test_build_index_carries_link_only_minutes_without_topics():
    a = ArchivedMinutes(url="https://www.w3.org/2024/06/18-mediawg-minutes.html",
                        date=date(2024, 6, 18), title="Minutes from W3C Media WG meeting 18 June 2024")
    idx = build_index([], METAS, [a])
    assert idx["archived"] == [{
        "url": a.url, "date": "2024-06-18", "date_label": "18 Jun 2024",
        "when": "18 June 2024", "title": a.title, "subject": "",
    }]
    assert idx["meetings"] == []


def test_minutes_group_reads_the_url_slug():
    assert minutes_group("https://www.w3.org/2023/09/15-webrtc-minutes.html") == "webrtc"


def test_window_label_names_the_index_window():
    from mediawg_dashboard.minutes import WINDOW_LABEL
    assert WINDOW_LABEL == "last 6 months"
    assert build_index([], METAS)["window_label"] == WINDOW_LABEL


def test_indexed_meetings_carry_no_search_date_words():
    # Only link-only rows are searched by date; indexed meetings don't need it.
    assert "when" not in build_index(_tagged(), METAS)["meetings"][0]
