from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Stage = Literal[
    "ED",
    "FPWD",
    "WD",
    "CR-snapshot",
    "CR-draft",
    "CR",
    "PR",
    "REC",
    "NOTE",
    "Discontinued",
    "unknown",
]


STAGE_DESCRIPTIONS: dict[str, str] = {
    "ED": "Editor's Draft — living document in GitHub; not yet published to /TR/.",
    "FPWD": "First Public Working Draft — first /TR/ publication; triggers IPR commitments and horizontal review eligibility.",
    "WD": "Working Draft — periodic /TR/ publications as the spec evolves.",
    "CR": "Candidate Recommendation — feature-complete; calls for implementations.",
    "CR-snapshot": "Candidate Recommendation Snapshot — formal publication that triggers wide review.",
    "CR-draft": "Candidate Recommendation Draft — continuous publication between CR Snapshots.",
    "PR": "Proposed Recommendation — implementations exist; AC reviewing for final approval.",
    "REC": "Recommendation — final W3C standard.",
    "NOTE": "Group Note — non-normative deliverable.",
    "Discontinued": "Discontinued — work abandoned or superseded.",
    "unknown": "Stage could not be determined from W3C API.",
}


class SpecMeta(BaseModel):
    shortname: str
    title: str
    repo: str
    w3c_shortname: str
    tr_url: str | None = None
    wpt_path: str | None = None
    charter_target: str | None = None  # neutral config fact, e.g. "CR Q4 2025"
    bcd_path: str | None = None  # MDN browser-compat-data key, e.g. api.MediaSource
    hr_shortname: str | None = None  # horizontal-issue-tracker shortname (defaults to shortname)
    hr_query: str | None = None  # title to match in the request repos (defaults to title)
    published_rec: str | None = None  # ISO date of a prior REC (spec is now being revised)
    # Other names the WG uses for the spec ("EME", "MSE"). Used to tag
    # meeting-minutes topics that don't spell out the title.
    aliases: list[str] = Field(default_factory=list)
    # The spec's source file in its repo (Bikeshed .bs or ReSpec .html) and the
    # branch it lives on; used by spec text search. None = not searchable.
    source: str | None = None
    source_branch: str = "main"

    @property
    def label(self) -> str:
        """Shortest name for the spec ("EME", "PiP"; the title if it has no alias)."""
        return min([self.title, *self.aliases], key=len)


class SpecStatus(BaseModel):
    stage: Stage
    last_tr_publication: date | None = None
    ed_url: str | None = None


class RepoStats(BaseModel):
    # None = the fetch failed (unknown), rendered as "—" — distinct from a real 0.
    open_issues_count: int | None = None
    open_prs_count: int | None = None
    oldest_open_issue_age_days: int | None = None


# --- Expandable-view types (all vendor-neutral) ---

SupportState = Literal["shipped", "partial", "none", "unknown"]
ReviewState = Literal["resolved", "open", "requested", "na", "unknown"]
BlockerState = Literal["done", "open", "partial", "unknown"]
PulseTier = Literal["on-track", "watch", "at-risk"]


class HorizontalReviews(BaseModel):
    """State of the 5 W3C horizontal reviews for a spec."""

    a11y: ReviewState = "unknown"
    i18n: ReviewState = "unknown"
    privacy: ReviewState = "unknown"
    security: ReviewState = "unknown"
    tag: ReviewState = "unknown"


class SpecMilestones(BaseModel):
    """Process facts that gate the next Rec-track transition.

    Fields are optional/unknown by default; fetchers or config populate them.
    """

    horizontal: HorizontalReviews = Field(default_factory=HorizontalReviews)
    # group -> the request-repo issue URL that set its state (for chip deep-links).
    horizontal_urls: dict[str, str] = Field(default_factory=dict)
    impl_report_ready: bool | None = None
    ac_review_done: bool | None = None
    cr_blocking_issues_open: int | None = None


class InteropStatus(BaseModel):
    """Shipping reality, presented evenly across engines (alphabetical).

    Support (chrome/firefox/safari + versions + mdn_url) comes from MDN
    browser-compat-data; WPT numbers come from wpt.fyi experimental (nightly)
    runs, both all-engines and per-engine (passes, total).
    """

    chrome: SupportState = "unknown"
    firefox: SupportState = "unknown"
    safari: SupportState = "unknown"
    chrome_version: str | None = None
    firefox_version: str | None = None
    safari_version: str | None = None
    mdn_url: str | None = None
    all_engines_wpt: float | None = None  # 0..100
    wpt_test_count: int | None = None
    wpt_chrome: tuple[int, int] | None = None  # (passes, total), nightly
    wpt_firefox: tuple[int, int] | None = None
    wpt_safari: tuple[int, int] | None = None
    interop_focus_year: int | None = None


class EngineRow(BaseModel):
    """One engine's interop line for the detail panel."""

    name: str  # Chrome / Firefox / Safari
    state: SupportState
    glyph: str
    version: str | None = None
    wpt: str | None = None  # "14/40" or None
    href: str | None = None  # MDN compat anchor


class SpecHealth(BaseModel):
    """Activity/health inputs for the Pulse signal (populated by fetchers)."""

    # Commits only. The Pulse signal combines this with discussion recency
    # (SpecActivity.last_discussion_days) in the view layer — a spec can be very
    # active in issues while its ED sees no commits for months.
    days_since_commit: int | None = None
    oldest_blocking_issue_days: int | None = None
    charter_target: str | None = None  # e.g. "CR Q1 2026"
    charter_overdue: bool = False
    commit_months: list[tuple[str, int]] = Field(default_factory=list)  # (YYYY-MM, count), last 6mo


class Blocker(BaseModel):
    label: str
    state: BlockerState
    kind: str = ""  # horizontal / cr_blocking / impl_report / ac_review


# --- Recent activity ("new this week") ---------------------------------------
#
# One ActivityEvent per counted thing: each comment, and each state change. The
# UI dedupes them into one ActivityThread per issue/PR, so the badge (events)
# and the list (threads) can legitimately differ — see docs/expandable-view-plan.md.

ActivityKind = Literal["issue", "pr"]
ActivityEventKind = Literal["comment", "opened", "closed", "merged"]

# How far back counts as "new". Lives here (the leaf module) so the stored
# default and the fetch/view window can't drift apart; re-exported by activity.py.
ACTIVITY_WINDOW_DAYS = 7


class ActivityEvent(BaseModel):
    """One counted event on an issue/PR, carrying its thread's identity.

    ``at`` is stored so a last-known-good list re-filters (and decays) correctly
    against a fresh window instead of freezing at its original one.
    """

    number: int
    kind: ActivityKind
    title: str
    url: str
    state: str = ""  # open / closed / merged — the thread's state, not the event's
    event: ActivityEventKind
    author: str | None = None  # None when the actor isn't in the payload
    at: datetime


class SpecActivity(BaseModel):
    """A spec's recent-activity events. ``known=False`` = the fetch failed, so
    the UI must render "—" rather than a false "0"."""

    window_days: int = ACTIVITY_WINDOW_DAYS
    events: list[ActivityEvent] = Field(default_factory=list)
    known: bool = False
    # Days since the newest issue/PR update, NOT limited to the window — Pulse
    # needs to know about discussion older than 7 days too.
    last_discussion_days: int | None = None


class ActivityThread(BaseModel):
    """One issue/PR with all its window events folded into one display row.

    No ``state`` field: what the row shows is ``summary`` (the events that
    happened in the window), so the thread's current open/closed state would be
    a stored-but-unrendered field.
    """

    number: int
    kind: ActivityKind
    title: str
    url: str
    event_count: int
    summary: str  # e.g. "opened · 3 comments"
    authors: str  # e.g. "alice, bob +1" ("" when unknown)
    days_ago: int
    ago: str = ""  # rendered recency, e.g. "2d ago"


class ActivityDigest(BaseModel):
    """The rendered view of a spec's window: threads + the counts that reconcile
    the badge with the list."""

    threads: list[ActivityThread] = Field(default_factory=list)
    event_count: int = 0
    thread_count: int = 0
    overflow: int = 0  # threads beyond the display cap
    since: date | None = None


class Pulse(BaseModel):
    tier: PulseTier
    reason: str = ""


class Spec(BaseModel):
    meta: SpecMeta
    status: SpecStatus
    stats: RepoStats
    milestones: SpecMilestones = Field(default_factory=SpecMilestones)
    interop: InteropStatus = Field(default_factory=InteropStatus)
    health: SpecHealth = Field(default_factory=SpecHealth)
    # Defaulted (not required) so a last_good.json written before this field
    # existed still validates — laststate.py drops entries that don't.
    activity: SpecActivity = Field(default_factory=SpecActivity)


class SpecView(BaseModel):
    """Everything the template renders for one spec row + its expand panel.

    A typed payload (not a bare dict) so template access is schema-checked and
    can grow safely across P3–P5.
    """

    spec: Spec
    next_gate: str | None
    readiness: str | None  # ready / blocked / unknown (None if terminal)
    readiness_glyph: str | None  # colour+shape mark for the readiness
    blocker_rows: list[tuple[str, str, str | None, str, str]]  # (glyph, label, href, state, kind)
    horizontal_rows: list[tuple[str, str, str]]  # (name, state, href) — nested under the horizontal blocker
    engine_rows: list[EngineRow]
    wpt_href: str | None
    stage_age_days: int | None
    stage_age_label: str
    pulse: Pulse | None
    published_rec: str | None = None  # ISO date of a prior REC, if any
    published_rec_href: str | None = None  # link to that REC
    commit_spark: list[tuple[str, int, int]] = Field(default_factory=list)  # (label, count, height%)
    commit_total: int = 0  # commits across the sparkline window
    # None = activity unknown (fetch failed, no last-good) → render "—", no badge.
    activity: ActivityDigest | None = None
    oldest_open_label: str = "—"  # age of the longest-open issue, e.g. "3y 2m"
    # Numeric sort keys for columns whose rendered text sorts meaninglessly
    # (emitted as data-sort; see analysis.activity_sort_key / interop_sort_key).
    pulse_sort: int = 0
    interop_sort: int = 0


# --- Registry Track (Process §6.5) — a separate, simpler lifecycle than the
# Rec track, with a different gate and no interop/WPT axis. Vendor-neutral. ---

RegistryStage = Literal[
    "Registry Draft",
    "Candidate Snapshot",
    "W3C Registry",
    "unknown",
]


REGISTRY_STAGE_DESCRIPTIONS: dict[str, str] = {
    "Registry Draft": "Registry Draft — initial /TR/ publication of a registry; needs wide/horizontal review to advance.",
    "Candidate Snapshot": "Candidate Registry Snapshot — stabilised for AC review after wide review is complete.",
    "W3C Registry": "W3C Registry — the final, AC-approved registry (the registry track's endpoint).",
    "unknown": "Stage could not be determined from the W3C API.",
}


class RegistryEntry(BaseModel):
    """One registered value in a registry (config-maintained fact)."""

    value: str  # the registered key/value, e.g. "vp09.*" or "2.3"
    note: str | None = None  # human label / mapped media types
    group: str = ""  # optional sub-heading, e.g. "Audio" / "Video" ("" = none)


class RegistryMeta(BaseModel):
    shortname: str
    title: str
    parent: str  # short parent-spec label, e.g. "MSE" / "EME" / "WebCodecs"
    repo: str  # where horizontal-review labels live (may be the parent's repo)
    w3c_shortname: str
    tr_url: str | None = None
    hr_shortname: str | None = None  # horizontal-issue-tracker shortname (defaults to w3c_shortname)
    hr_query: str | None = None  # title to match in the request repos (defaults to title)
    entries: list[RegistryEntry] = Field(default_factory=list)  # registered values (count = len)


class RegistryStatus(BaseModel):
    stage: RegistryStage
    last_published: date | None = None


class Registry(BaseModel):
    meta: RegistryMeta
    status: RegistryStatus
    # Reuse SpecMilestones: the Draft→Snapshot gate is tracked via the 5
    # horizontal reviews; Snapshot→W3C Registry needs AC review.
    milestones: SpecMilestones = Field(default_factory=SpecMilestones)


class RegistryView(BaseModel):
    """Everything the template renders for one registry row + its expand panel.

    Shares the Stage / Next-gate / horizontal-review shape with SpecView; drops
    the interop/WPT/pulse axes (N/A for a value registry); adds the entry count
    as the registry-specific "living" signal.
    """

    registry: Registry
    next_gate: str | None
    readiness: str | None  # ready / blocked / unknown (None if terminal)
    readiness_glyph: str | None
    review_label: str  # e.g. "0/5" (resolved / considered horizontal reviews)
    review_state: str  # done / partial / open / unknown (aggregate)
    review_glyph: str  # colour+shape mark for the aggregate review state
    # Numeric sort key: "0/5" parses to 0 for every row, so the Review column
    # sorted as a no-op. Unresolved count — most-complete first ascending.
    review_sort: int = 0
    blocker_rows: list[tuple[str, str, str | None, str, str]]  # (glyph, label, href, state, kind)
    horizontal_rows: list[tuple[str, str, str]]  # (name, state, href)
    stage_age_days: int | None
    stage_age_label: str
    # entry_count is read straight off registry.meta in the template (no copy).
