"""Meeting-minutes index: discover, parse, tag and summarise the WG's minutes.

Pure functions only (no I/O) — the fetcher in ``fetch/minutes.py`` wires them to
the network and the on-disk cache.

Sources (none is complete on its own):
* the public-media-wg mailing list — every "Minutes …" post links the pages
  (including joint meetings hosted under another group, e.g. ``-webrtc-``);
* the agenda files in w3c/media-wg/meetings — one per scheduled call;
* a short daily probe of recent dates — minutes go up before anyone mails them.

Minutes are scribe.perl output: one ``<h3 id=…>`` per agenda topic, each inside
its own ``<section>``. Each topic becomes one search result that deep-links to
``<minutes-url>#<h3 id>``. Attendee lists and speaker names are not indexed.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field

from mediawg_dashboard.model import SpecMeta

# A meeting this recent may still be edited by the scribe; re-fetch it each run.
# Older pages are treated as final and served from the cache.
REFRESH_WINDOW_DAYS = 30
# How many days back to probe for minutes that no agenda or mail points to yet.
PROBE_DAYS = 21
# A probe that found nothing is retried for this many days after the meeting
# date; later uploads are still found through the mailing list.
MISSING_RETRY_DAYS = 7
MAILING_LIST_BASE = "https://lists.w3.org/Archives/Public/public-media-wg/"

_MINUTES_RE = re.compile(
    r"https?://www\.w3\.org/(\d{4})/(\d{2})/(\d{2})-([a-z0-9-]+?)-minutes\.html", re.IGNORECASE
)
_MONTH_RE = re.compile(r'href="(\d{4}(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))/"')
_POST_RE = re.compile(r'href="(\d+\.html)">([^<]*)')
_AGENDA_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-.*-agenda\.md$")
_GITHUB_REF_RE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)")
_TITLE_DATE_RE = re.compile(r"\s*[–-]\s*\d{1,2}\s+\w+\s+\d{4}\s*$")
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class Topic(BaseModel):
    id: str  # the <h3 id>, used as the URL fragment
    title: str
    text: str = ""  # discussion text, speaker names stripped
    resolutions: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)  # "owner/repo#N"
    specs: list[str] = Field(default_factory=list)  # spec shortnames


class Meeting(BaseModel):
    url: str
    date: date
    title: str
    topics: list[Topic] = Field(default_factory=list)


class MinutesCache(BaseModel):
    """On-disk state between refreshes (``data/minutes_cache.json``)."""

    # "2026Nov" -> {post href -> minutes URLs it links}; only complete scans are stored.
    months: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    meetings: dict[str, Meeting] = Field(default_factory=dict)  # url → parsed meeting
    missing: dict[str, date] = Field(default_factory=dict)  # url → last day it 404/403'd


class SpecMinutes(BaseModel):
    """What the spec panel shows on its "Last in minutes" line."""

    total: int  # topics tagged with this spec, all time
    latest_date: date
    latest_title: str
    latest_url: str  # minutes URL + #anchor of the first topic that day
    latest_more: int  # other topics for this spec on the same day


# --- URLs + discovery ---------------------------------------------------------

def canonical_minutes_url(url: str) -> str | None:
    """https + no fragment/query, or None if this isn't a W3C minutes page."""
    m = _MINUTES_RE.match(url.strip())
    if not m:
        return None
    y, mo, d, group = m.groups()
    return f"https://www.w3.org/{y}/{mo}/{d}-{group.lower()}-minutes.html"


def minutes_date(url: str) -> date:
    y, mo, d, _ = _MINUTES_RE.match(url).groups()
    return date(int(y), int(mo), int(d))


def extract_minutes_urls(text: str) -> list[str]:
    found = {canonical_minutes_url(m.group(0)) for m in _MINUTES_RE.finditer(text)}
    return sorted(u for u in found if u)


def minutes_url_for(d: date, group: str = "mediawg") -> str:
    return f"https://www.w3.org/{d.year}/{d.month:02d}/{d.day:02d}-{group}-minutes.html"


def archive_months(index_html: str) -> list[str]:
    """Month folders ("2026Nov") listed on the mailing-list archive root."""
    return sorted(set(_MONTH_RE.findall(index_html)), key=_month_key)


def minutes_post_hrefs(month_html: str) -> list[str]:
    """Message links in a month index whose subject mentions minutes."""
    return [href for href, subject in _POST_RE.findall(month_html) if "minutes" in subject.lower()]


def agenda_dates(filenames: list[str]) -> list[date]:
    """Meeting dates from the agenda files in w3c/media-wg/meetings."""
    out = []
    for name in filenames:
        m = _AGENDA_RE.match(name)
        if m:
            out.append(date(*(int(g) for g in m.groups())))
    return sorted(out)


def recent_dates(today: date, days: int = PROBE_DAYS) -> list[date]:
    return [today - timedelta(days=i) for i in range(days)]


def _month_key(month: str) -> tuple[int, int]:
    return int(month[:4]), _MONTHS.index(month[4:]) + 1


# --- Parsing ------------------------------------------------------------------

def _clean(text: str) -> str:
    return " ".join(text.replace("…", "…").split())


def _section_nodes(h3: Tag) -> list[Tag]:
    """The topic body: the rest of the h3's <section>, or (no section wrapper)
    the siblings up to the next heading."""
    nodes = []
    for sib in h3.next_siblings:
        if isinstance(sib, Tag):
            if sib.name in ("h2", "h3"):
                break
            nodes.append(sib)
    return nodes


def _paragraph_text(p: Tag) -> str:
    for cite in p.find_all("cite"):  # speaker name / IRC nick
        cite.decompose()
    for wbr in p.find_all("wbr"):  # line-break hints inside URLs; would split them
        wbr.decompose()
    p.smooth()  # merge the text pieces the <wbr>s separated
    return _clean(p.get_text(" "))


def parse_minutes(html: str, url: str) -> Meeting:
    soup = BeautifulSoup(html, "html.parser")
    raw_title = soup.title.get_text() if soup.title else ""
    title = _clean(_TITLE_DATE_RE.sub("", _clean(raw_title))) or "Meeting"
    topics: list[Topic] = []
    for h3 in soup.find_all("h3"):
        anchor = h3.get("id")
        if not anchor:
            continue
        text_parts: list[str] = []
        resolutions: list[str] = []
        issues: list[str] = []
        for node in _section_nodes(h3):
            anchors = node.find_all("a", href=True)
            if node.name == "a" and node.get("href"):
                anchors.insert(0, node)
            for a in anchors:
                m = _GITHUB_REF_RE.match(a["href"])
                if m:
                    ref = f"{m.group(1)}#{m.group(2)}"
                    if ref not in issues:
                        issues.append(ref)
            classes = node.get("class") or []
            if "resolution" in classes:
                label = node.find("strong")
                if label:
                    label.decompose()
                resolutions.append(_clean(node.get_text(" ")))
                continue
            text = _paragraph_text(node)
            if text:
                text_parts.append(text)
        topics.append(Topic(
            id=anchor, title=_clean(h3.get_text(" ")), text=" ".join(text_parts),
            resolutions=resolutions, issues=issues,
        ))
    return Meeting(url=url, date=minutes_date(url), title=title, topics=topics)


# --- Spec tagging -------------------------------------------------------------

def spec_names(meta: SpecMeta) -> list[str]:
    """Names a topic can use for a spec: its title, then its aliases."""
    return [meta.title, *meta.aliases]


def _name_pattern(meta: SpecMeta) -> re.Pattern:
    """Any of the spec's names as a whole word ("EME" but not "themes")."""
    names = "|".join(re.escape(n) for n in spec_names(meta))
    return re.compile(rf"(?<!\w)(?:{names})(?!\w)", re.IGNORECASE)


def _specs_for(text: str, issues: list[str], patterns: list[tuple[SpecMeta, re.Pattern]]) -> list[str]:
    repos = {ref.split("#")[0].lower() for ref in issues}
    return [m.shortname for m, pat in patterns if pat.search(text) or m.repo.lower() in repos]


def tag_meeting(meeting: Meeting, metas: list[SpecMeta]) -> Meeting:
    """Tag each topic with the specs it discusses — by name/alias in its title or
    a link into the spec's repo. A topic with no tag of its own inherits the
    specs named in the meeting title ("Media WG meeting / Encrypted Media
    Extensions"), since spec-focused calls title topics without the spec name."""
    patterns = [(m, _name_pattern(m)) for m in metas]
    inherited = _specs_for(meeting.title, [], patterns)
    topics = []
    for t in meeting.topics:
        own = _specs_for(t.title, t.issues, patterns)
        topics.append(t.model_copy(update={"specs": own or inherited}))
    return meeting.model_copy(update={"topics": topics})


# --- Cache policy -------------------------------------------------------------

def _previous_month(today: date) -> str:
    first = today.replace(day=1) - timedelta(days=1)
    return f"{first.year}{_MONTHS[first.month - 1]}"


def month_needs_scan(month: str, cache: MinutesCache, today: date) -> bool:
    """A month's mail is final once it's over; the current and previous month
    can still gain "Minutes" posts (minutes are often mailed weeks later)."""
    current = f"{today.year}{_MONTHS[today.month - 1]}"
    return month not in cache.months or month in (current, _previous_month(today))


def url_needs_fetch(url: str, cache: MinutesCache, today: date) -> bool:
    horizon = today - timedelta(days=REFRESH_WINDOW_DAYS)
    if url in cache.meetings:
        return cache.meetings[url].date >= horizon
    if url in cache.missing:
        return minutes_date(url) >= today - timedelta(days=MISSING_RETRY_DAYS)
    return True


# --- Index + per-spec summary ------------------------------------------------

def _label(meta: SpecMeta) -> str:
    """Shortest name for the spec ("EME", "PiP"; the title if it has no alias)."""
    return min(spec_names(meta), key=len)


def newest_first(meetings: list[Meeting]) -> list[Meeting]:
    return sorted(meetings, key=lambda m: (m.date, m.url), reverse=True)


def issue_links(issues: list[str], own_repos: set[str]) -> list[dict]:
    """Label + URL for each linked ref. The minutes link issues and PRs alike
    (GitHub redirects /issues/N to a PR), so the label names no kind. A ref in
    one of the topic's own spec repos reads "#N"; any other repo is spelled out
    ("whatwg/html#5306"), so a reader sees it lives elsewhere."""
    links = []
    for ref in issues:
        repo, num = ref.split("#")
        label = f"#{num}" if repo.lower() in own_repos else ref
        links.append({"label": label, "url": f"https://github.com/{repo}/issues/{num}"})
    return links


def _topic_payload(t: Topic, repos: dict[str, str]) -> dict:
    own = {repos[sn] for sn in t.specs if sn in repos}
    payload = t.model_dump(exclude={"issues"})
    payload["links"] = issue_links(t.issues, own)
    return payload


def build_index(meetings: list[Meeting], metas: list[SpecMeta]) -> dict:
    """The payload both the browse list (server-rendered) and the in-browser
    search read, so labels and links are computed once, here."""
    repos = {m.shortname: m.repo.lower() for m in metas}
    return {
        "specs": [
            {"shortname": m.shortname, "label": _label(m), "names": spec_names(m)}
            for m in metas
        ],
        "meetings": [
            {
                "url": m.url,
                "date": m.date.isoformat(),
                "date_label": format_meeting_date(m.date),
                "title": m.title,
                "resolutions": sum(len(t.resolutions) for t in m.topics),
                "topics": [_topic_payload(t, repos) for t in m.topics],
            }
            for m in newest_first(meetings)
        ],
    }


def spec_minutes_summaries(meetings: list[Meeting]) -> dict[str, SpecMinutes]:
    totals = Counter(sn for m in meetings for t in m.topics for sn in t.specs)
    out: dict[str, SpecMinutes] = {}
    for meeting in newest_first(meetings):
        for topic in meeting.topics:
            for shortname in topic.specs:
                if shortname in out:
                    continue
                same_day = sum(1 for t in meeting.topics if shortname in t.specs)
                out[shortname] = SpecMinutes(
                    total=totals[shortname], latest_date=meeting.date, latest_title=topic.title,
                    latest_url=f"{meeting.url}#{topic.id}", latest_more=same_day - 1,
                )
    return out


def format_meeting_date(d: date) -> str:
    """"12 Nov 2026" — the minutes' own date style, without a leading zero."""
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def minutes_stats(meetings: list[Meeting]) -> dict:
    """Counts for the Minutes page's summary strip."""
    topics = [t for m in meetings for t in m.topics]
    dates = [m.date for m in meetings]
    return {
        "meetings": len(meetings),
        "topics": len(topics),
        "resolutions": sum(len(t.resolutions) for t in topics),
        "tagged": sum(1 for t in topics if t.specs),
        "first_year": min(dates).year if dates else None,
        "latest": max(dates) if dates else None,
    }
