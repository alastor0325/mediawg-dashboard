from datetime import date, datetime, timedelta, timezone

from mediawg_dashboard.model import (
    ActivityEvent,
    HorizontalReviews,
    InteropStatus,
    Registry,
    RegistryEntry,
    RegistryMeta,
    RegistryStatus,
    RepoStats,
    Spec,
    SpecActivity,
    SpecMeta,
    SpecMilestones,
    SpecStatus,
)
from mediawg_dashboard.render import render_index, summarize_registries


def _registry(
    shortname: str = "webcodecs-codec-registry",
    stage: str = "Registry Draft",
    entries: list[RegistryEntry] | None = None,
    horizontal: HorizontalReviews | None = None,
) -> Registry:
    if entries is None:
        entries = [
            RegistryEntry(value="opus", note="Opus", group="Audio"),
            RegistryEntry(value="vp09.*", note="VP9", group="Video"),
        ]
    return Registry(
        meta=RegistryMeta(
            shortname=shortname,
            title=shortname.replace("-", " ").title(),
            parent="WebCodecs",
            repo="w3c/webcodecs",
            w3c_shortname=shortname,
            tr_url=f"https://www.w3.org/TR/{shortname}/",
            entries=entries,
        ),
        status=RegistryStatus(stage=stage, last_published=date(2026, 2, 12)),
        milestones=SpecMilestones(horizontal=horizontal or HorizontalReviews()),
    )


def _spec(
    shortname: str = "webcodecs",
    stage: str = "WD",
    wpt_path: str | None = "/webcodecs/",
    interop: InteropStatus | None = None,
    activity: SpecActivity | None = None,
) -> Spec:
    return Spec(
        meta=SpecMeta(
            shortname=shortname,
            title=shortname.title(),
            repo=f"w3c/{shortname}",
            w3c_shortname=shortname,
            tr_url=f"https://www.w3.org/TR/{shortname}/",
            wpt_path=wpt_path,
        ),
        status=SpecStatus(
            stage=stage,
            last_tr_publication=date(2026, 5, 5),
            ed_url=f"https://w3c.github.io/{shortname}/",
        ),
        stats=RepoStats(open_issues_count=42, open_prs_count=5, oldest_open_issue_age_days=180),
        interop=interop or InteropStatus(),
        activity=activity or SpecActivity(),
    )


def test_render_returns_html_string():
    html = render_index([_spec()])
    assert html.startswith("<!doctype html>") or html.startswith("<!DOCTYPE html>")
    assert "</html>" in html


def test_render_includes_spec_title():
    html = render_index([_spec("mediasession")])
    assert "Mediasession" in html


def test_render_includes_stage():
    html = render_index([_spec(stage="CR-snapshot")])
    assert "CR-snapshot" in html


def test_render_includes_open_issue_count():
    html = render_index([_spec()])
    assert "42" in html


def test_render_handles_multiple_specs():
    html = render_index([_spec("a"), _spec("b"), _spec("c")])
    assert "A" in html and "B" in html and "C" in html


def test_render_empty_list():
    html = render_index([])
    assert "<html" in html.lower()


def test_render_links_to_repo():
    html = render_index([_spec("webcodecs")])
    assert "https://github.com/w3c/webcodecs" in html


def test_render_opens_links_in_new_tab():
    # A single <base target="_blank"> makes every link open in a new tab.
    html = render_index([_spec("webcodecs")])
    assert '<base target="_blank">' in html


def test_render_links_wordmark_to_mediawg_home():
    html = render_index([_spec("webcodecs")])
    assert 'href="https://www.w3.org/media-wg/"' in html


def test_render_links_to_tr():
    html = render_index([_spec("webcodecs")])
    assert "https://www.w3.org/TR/webcodecs/" in html


def test_render_stage_has_tooltip_with_description():
    html = render_index([_spec(stage="WD")])
    # The WD stage cell should carry a title attribute with the human-readable
    # description so hovering reveals what "WD" means.
    assert 'title="Working Draft' in html


def test_render_stage_tooltip_for_rec():
    html = render_index([_spec(stage="REC")])
    assert 'title="Recommendation' in html


def test_render_stage_tooltip_for_ed_with_no_tr():
    html = render_index([_spec(stage="ED", wpt_path=None)])
    assert 'title="Editor' in html  # "Editor's Draft — ..."


def test_render_open_issues_count_is_a_link():
    html = render_index([_spec("webcodecs")])
    assert 'href="https://github.com/w3c/webcodecs/issues"' in html


def test_render_open_prs_count_is_a_link():
    html = render_index([_spec("webcodecs")])
    assert 'href="https://github.com/w3c/webcodecs/pulls"' in html


def test_render_wpt_column_links_to_wpt_fyi_when_path_set():
    html = render_index([_spec("webcodecs", wpt_path="/webcodecs/")])
    assert "wpt.fyi/results/webcodecs" in html or "wpt.fyi/results//webcodecs" in html


def test_render_wpt_column_shows_dash_when_path_not_set():
    html = render_index([_spec("media-playback-quality", wpt_path=None)])
    # Don't link to wpt.fyi for this spec's row.
    # Use a structural assertion: no /results/ link for this spec.
    assert "wpt.fyi/results" not in html


def test_render_includes_wpt_link_for_spec_with_path():
    html = render_index([_spec()])
    assert "wpt.fyi" in html


def test_summarize_counts_specs_and_totals():
    from mediawg_dashboard.render import summarize

    specs = [_spec("a", "WD"), _spec("b", "REC"), _spec("c", "WD")]
    s = summarize(specs)
    assert s["total_specs"] == 3
    assert s["total_issues"] == 42 * 3
    assert s["total_prs"] == 5 * 3
    assert s["by_stage"] == {"WD": 2, "REC": 1}


def test_summarize_empty_list():
    from mediawg_dashboard.render import summarize

    s = summarize([])
    assert s == {
        "total_specs": 0,
        "total_issues": None,  # nothing known -> "—"
        "total_prs": None,
        "by_stage": {},
        "shipping_cross_engine": 0,
    }


def test_summarize_counts_shipping_cross_engine():
    from mediawg_dashboard.render import summarize

    all_ship = _spec("a", interop=InteropStatus(chrome="shipped", firefox="shipped", safari="shipped"))
    partial = _spec("b", interop=InteropStatus(chrome="shipped", firefox="shipped", safari="partial"))
    s = summarize([all_ship, partial])
    assert s["shipping_cross_engine"] == 1


def test_render_shows_next_gate():
    html = render_index([_spec("webcodecs", stage="WD")])
    assert "→CR" in html


def test_render_shows_colored_interop_icons():
    html = render_index([
        _spec("webcodecs", interop=InteropStatus(chrome="shipped", firefox="none", safari="partial"))
    ])
    # Per-engine coloured support icons (green/red/amber via sup-* classes).
    assert "sup sup-shipped" in html
    assert "sup sup-none" in html
    assert "sup sup-partial" in html


def test_render_pulse_dash_without_health_data():
    # No health data -> no pulse mark is applied to a row (the "cell-value pulse-*"
    # wrapper only appears when a pulse is rendered; the CSS class defs don't count).
    html = render_index([_spec("webcodecs")])
    assert "cell-value pulse-" not in html


def test_render_summary_shows_shipping_count():
    html = render_index([
        _spec("a", interop=InteropStatus(chrome="shipped", firefox="shipped", safari="shipped"))
    ])
    assert "1 shipping cross-engine" in html


def test_render_rows_are_expandable():
    html = render_index([_spec("webcodecs")])
    assert 'class="spec-row"' in html
    assert 'class="panel-row"' in html
    assert 'id="panel-webcodecs"' in html
    # Panels start collapsed (hidden) — including in the narrow card layout.
    assert 'id="panel-webcodecs" hidden>' in html


def test_render_expand_affordance_is_discoverable():
    html = render_index([_spec("webcodecs")])
    # Keyboard-operable + a visible caret + a hint.
    assert 'tabindex="0"' in html and 'aria-expanded="false"' in html
    assert 'class="caret"' in html
    assert "click a row to expand" in html


def test_render_table_layout_fixed_keeps_columns_stable():
    # Fixed layout + colgroup so expanding a row can't re-flow the columns.
    html = render_index([_spec("webcodecs")])
    assert "table-layout: fixed" in html
    assert "<colgroup>" in html and 'class="col-interop"' in html


def test_render_cr_blocking_before_horizontal():
    # CR-blocking issues should render above Horizontal reviews in the checklist.
    html = render_index([_spec("webcodecs", stage="WD")])
    assert html.index("CR-blocking issues") < html.index("Horizontal reviews")


def test_render_panel_has_three_groups():
    html = render_index([_spec("webcodecs")])
    assert "Standardization" in html
    assert "Interoperability" in html
    assert "Activity" in html


def test_render_activity_section_fields():
    from mediawg_dashboard.model import SpecHealth

    spec = _spec("webcodecs")
    spec.health = SpecHealth(
        commit_months=[("2026-02", 1), ("2026-03", 0), ("2026-04", 4),
                       ("2026-05", 2), ("2026-06", 0), ("2026-07", 3)]
    )
    html = render_index([spec])
    # Commit sparkline (6 bars) + total, plus the kept signals; dropped ones gone.
    assert 'class="spark"' in html
    assert html.count('class="spark-bar"') == 6
    assert "10 in 6mo" in html  # total commits
    assert "Open issues" in html and "Open PRs" in html
    assert "backlog" not in html
    assert "Oldest blocking" not in html


def test_render_panel_lists_engines():
    html = render_index([_spec("webcodecs")])
    assert "Chromium" in html and "Firefox" in html and "Safari" in html


def test_render_charter_behind_tag_links_to_charter_when_overdue():
    from mediawg_dashboard.model import SpecHealth

    spec = _spec("webcodecs")
    spec.health = SpecHealth(charter_target="CR Q1 2026", charter_overdue=True)
    html = render_index([spec])
    assert "behind charter" in html
    assert "media-wg-charter.html#deliverables" in html
    assert "CR Q1 2026" in html  # in the tooltip


def test_render_no_charter_row_when_on_track():
    from mediawg_dashboard.model import SpecHealth

    spec = _spec("webcodecs")
    spec.health = SpecHealth(charter_target="CR Q1 2026", charter_overdue=False)
    html = render_index([spec])
    # On-track: no standalone charter clutter.
    assert "behind charter" not in html


def test_render_panel_shows_published_rec_when_set():
    from mediawg_dashboard.model import SpecMeta

    spec = _spec("encrypted-media", stage="WD")
    spec.meta = SpecMeta(
        shortname="encrypted-media",
        title="Encrypted Media Extensions",
        repo="w3c/encrypted-media",
        w3c_shortname="encrypted-media-2",
        tr_url="https://www.w3.org/TR/encrypted-media-2/",
        published_rec="2017-09-18",
    )
    html = render_index([spec])
    # Label is "REC published" (distinct from "Last published"); value is the date.
    assert "REC published" in html
    assert "2017-09-18" in html
    assert "https://www.w3.org/TR/2017/REC-encrypted-media-20170918/" in html


def test_render_panel_no_published_rec_when_absent():
    html = render_index([_spec("webcodecs")])
    assert "REC published" not in html


def test_render_rec_tail_badge_for_published_spec():
    from mediawg_dashboard.model import SpecMeta

    spec = _spec("encrypted-media")
    spec.meta = SpecMeta(
        shortname="encrypted-media", title="Encrypted Media Extensions",
        repo="w3c/encrypted-media", w3c_shortname="encrypted-media-2",
        published_rec="2017-09-18",
    )
    html = render_index([spec])
    assert 'class="rec-badge"' in html  # small tail badge after the title
    # No badge for a spec without a prior REC.
    assert 'class="rec-badge"' not in render_index([_spec("webcodecs")])


def test_render_panel_shows_blocker_checklist():
    # A WD spec's next gate is CR; the panel lists its concrete blocker labels
    # (no broad "wide review" item).
    html = render_index([_spec("webcodecs", stage="WD")])
    assert "Horizontal reviews" in html
    assert "CR-blocking issues" in html
    assert "Wide review" not in html


def test_render_summary_includes_totals():
    html = render_index([_spec("a", "WD"), _spec("b", "REC")])
    # Total open issues across two specs (42 + 42 = 84) should appear.
    assert ">84<" in html
    # Stage labels should appear in the summary strip.
    assert "WD" in html and "REC" in html


# --- Registries section ---


def test_render_no_registries_section_when_empty():
    # No registries → no second table (nothing to show).
    html = render_index([_spec()])
    assert 'id="registries"' not in html


def test_render_registries_section_appears():
    html = render_index([_spec()], registries=[_registry()])
    assert 'id="registries"' in html
    assert "registry track" in html
    assert "Webcodecs Codec Registry" in html


def test_render_registries_are_independent_table():
    # Two separate <table class="ledger"> with distinct ids so each sorts alone.
    html = render_index([_spec("webcodecs")], registries=[_registry()])
    assert 'id="specs"' in html
    assert 'id="registries"' in html
    # The generalized script wires every ledger, not just #specs.
    assert 'querySelectorAll("table.ledger")' in html
    assert 'getElementById("specs")' not in html


def test_render_registry_shows_stage_and_next_gate():
    html = render_index([_spec()], registries=[_registry(stage="Registry Draft")])
    assert "Registry Draft" in html
    # First level shows the short "→Snapshot"; the full name is in the panel/tooltip.
    assert "→Snapshot" in html
    assert "Candidate Snapshot" in html


def test_render_registry_shows_entry_count_from_entries():
    entries = [RegistryEntry(value=str(i)) for i in range(13)]
    html = render_index([_spec()], registries=[_registry(entries=entries)])
    # Count is derived from the entry list (first-level column + panel header).
    assert ">13<" in html or "· 13" in html


def test_render_registry_lists_entries_with_groups():
    entries = [
        RegistryEntry(value="opus", note="Opus", group="Audio"),
        RegistryEntry(value="vp09.*", note="VP9", group="Video"),
    ]
    html = render_index([_spec()], registries=[_registry(entries=entries)])
    # Grouped entries render one column per group, side by side.
    assert "opus" in html and "Opus" in html
    assert "vp09.*" in html and "VP9" in html
    assert 'class="entry-cols"' in html
    assert 'class="entry-group"' in html  # Audio / Video sub-headings


def test_render_registry_bare_values_as_tags():
    # Values with no notes (e.g. HDCP versions) render as a compact token list,
    # not a row-per-value table that wastes space.
    entries = [RegistryEntry(value=v) for v in ("1.0", "1.1", "2.3")]
    html = render_index([_spec()], registries=[_registry(entries=entries)])
    assert 'class="entry-tags"' in html
    assert 'class="entry-list"' not in html and 'class="entry-cols"' not in html
    assert "1.0" in html and "2.3" in html


def test_render_entries_value_wraps_not_overflow_regression():
    # Regression guard: a long registered value must be ALLOWED to wrap so it
    # can never spill out of the panel box. `white-space: nowrap` on .entry-val
    # caused exactly that overflow — it must not come back.
    import re

    entries = [RegistryEntry(value="backgroundSegmentationMask", note="Segmentation mask")]
    html = render_index([_spec()], registries=[_registry(entries=entries)])
    assert "backgroundSegmentationMask" in html
    block = re.search(r"\.entry-val\s*\{[^}]*\}", html)
    assert block, "entry-val CSS rule missing"
    assert "nowrap" not in block.group(0)
    assert "overflow-wrap" in block.group(0)


def test_render_both_ledgers_share_colgroup_for_alignment():
    # Regression guard: both sections must use the SAME column classes so their
    # columns line up (Stage under Stage, Next under Next, …). The registries
    # table must not reintroduce its own col-r* widths.
    html = render_index([_spec()], registries=[_registry()])
    assert html.count('<col class="col-stage">') == 2
    assert html.count('<col class="col-next">') == 2
    assert "col-rstage" not in html and "col-rnext" not in html


def test_render_registry_value_note_list_when_ungrouped():
    entries = [
        RegistryEntry(value="cenc", note="ISO Common Encryption"),
        RegistryEntry(value="webm", note="WebM"),
    ]
    html = render_index([_spec()], registries=[_registry(entries=entries)])
    assert 'class="entry-list"' in html
    assert 'class="entry-cols"' not in html and 'class="entry-tags"' not in html
    assert "cenc" in html and "ISO Common Encryption" in html


def test_render_registry_review_column():
    h = HorizontalReviews(a11y="resolved", i18n="open", privacy="open", security="open", tag="open")
    html = render_index([_spec()], registries=[_registry(horizontal=h)])
    assert "1/5" in html


def test_render_registry_panel_has_two_groups():
    html = render_index([_spec()], registries=[_registry()])
    assert 'id="rpanel-webcodecs-codec-registry"' in html
    assert "panel-two" in html
    # The removed "not shipped or tested" note must not reappear.
    assert "shipped or tested" not in html


def test_render_registry_panel_starts_hidden():
    html = render_index([_spec()], registries=[_registry()])
    assert 'id="rpanel-webcodecs-codec-registry" hidden>' in html


def test_summarize_registries_counts_advanced():
    regs = [
        _registry("a", stage="Registry Draft"),
        _registry("b", stage="Candidate Snapshot"),
        _registry("c", stage="W3C Registry"),
    ]
    s = summarize_registries(regs)
    assert s["total"] == 3
    assert s["at_snapshot"] == 2  # Snapshot + W3C Registry


def test_summarize_registries_empty():
    assert summarize_registries([]) == {"total": 0, "at_snapshot": 0}


# ---------------- "new this week" activity (P7) ----------------

NOW = datetime(2026, 8, 4, 12, 0, tzinfo=timezone.utc)


def _event(number=1, event="comment", days_ago=1, author="alice", kind="issue", title=None):
    return ActivityEvent(
        number=number,
        kind=kind,
        title=title or f"thread {number}",
        url=f"https://github.com/w3c/webcodecs/issues/{number}",
        state="open",
        event=event,
        author=author,
        at=NOW - timedelta(days=days_ago),
    )


def _render_with(activity: SpecActivity) -> str:
    return render_index([_spec(activity=activity)], NOW)


def test_render_shows_the_new_activity_badge_with_the_event_count():
    html = _render_with(SpecActivity(known=True, events=[_event(), _event(number=2)]))
    assert 'class="new-badge"' in html
    assert ">2<" in html


def test_render_badge_absent_when_nothing_is_new():
    """Meaningful-only: a quiet week shows no pill, not a "0" pill."""
    html = _render_with(SpecActivity(known=True, events=[]))
    assert 'class="new-badge"' not in html  # the CSS rule always exists; the markup must not


def test_render_badge_absent_when_activity_unknown():
    html = _render_with(SpecActivity(known=False))
    assert 'class="new-badge"' not in html


def test_render_badge_uses_accent_not_a_status_colour():
    """The badge is interactive (it opens the panel), so it must not borrow
    --signal-rose, which means bad/blocked/at-risk."""
    html = _render_with(SpecActivity(known=True, events=[_event()]))
    badge_css = html.split(".new-badge {")[1].split("}")[0]
    assert "var(--accent)" in badge_css
    assert "signal-rose" not in badge_css


def test_render_activity_strip_lists_threads_with_links():
    html = _render_with(
        SpecActivity(known=True, events=[_event(number=812, title="Clarify colorSpace")])
    )
    assert 'class="actstrip"' in html
    assert "Clarify colorSpace" in html
    assert "https://github.com/w3c/webcodecs/issues/812" in html
    assert "#812" in html


def test_render_activity_strip_dedupes_multiple_events_on_one_thread():
    events = [_event(number=5), _event(number=5, days_ago=2), _event(number=5, days_ago=3)]
    html = _render_with(SpecActivity(known=True, events=events))
    assert html.count('class="act-title"') == 1
    assert "3 comments" in html


def test_render_activity_strip_states_the_window_boundary():
    html = _render_with(SpecActivity(known=True, events=[_event()]))
    # "this week" alone is ambiguous on a daily rebuild — the date must be shown.
    assert "since 2026-07-28" in html


def test_render_activity_strip_marks_prs_and_issues_by_shape():
    html = _render_with(
        SpecActivity(known=True, events=[_event(number=1, kind="pr"), _event(number=2)])
    )
    assert "◆" in html and "◇" in html


def test_render_activity_strip_shows_authors():
    html = _render_with(SpecActivity(known=True, events=[_event(author="alice")]))
    assert "alice" in html


def test_render_activity_strip_overflow_link_is_explicit():
    events = [_event(number=n) for n in range(1, 12)]
    html = _render_with(SpecActivity(known=True, events=events))
    assert "+ 3 more threads" in html  # never a silent truncation


def test_render_activity_strip_absent_when_nothing_new():
    assert 'class="actstrip"' not in _render_with(SpecActivity(known=True, events=[]))


def test_render_panel_new_this_week_row_is_zero_when_known_and_empty():
    html = _render_with(SpecActivity(known=True, events=[]))
    assert "New this week" in html


def test_render_panel_new_this_week_row_is_dash_when_unknown():
    """Unknown ≠ zero: a failed fetch must not read as a quiet week."""
    html = _render_with(SpecActivity(known=False))
    row = html.split(">New this week</dt>")[1].split("</dd>")[0]
    assert "—" in row
    assert ">0<" not in row


def test_render_panel_drops_the_duplicate_pulse_row():
    """Regression guard: Pulse lives in the first-level column only — the panel
    row repeated the same dot and reason text verbatim."""
    html = render_index([_spec()], NOW)
    panel = html.split('class="panel"')[1]
    assert "<dt>Pulse</dt>" not in panel


def test_render_panel_shows_oldest_open_issue_age():
    """oldest_open_issue_age_days was computed but rendered nowhere before P7."""
    html = render_index([_spec()], NOW)
    assert "Oldest open" in html
    assert "6mo" in html  # 180 days


def test_render_panel_oldest_open_dash_when_unknown():
    spec = _spec()
    spec.stats.oldest_open_issue_age_days = None
    html = render_index([spec], NOW)
    row = html.split(">Oldest open</dt>")[1].split("</dd>")[0]
    assert "—" in row


# --- responsive invariants (docs/ux-visual-rules.md § Responsive layout) -------


def test_activity_list_uses_overflow_safe_grid_tracks():
    """A bare 1fr around a long title lets the row force horizontal scroll."""
    html = render_index([_spec()], NOW)
    rule = html.split(".actlist li {")[1].split("}")[0]
    assert "minmax(0, 1fr)" in rule


def test_activity_titles_are_allowed_to_wrap():
    html = render_index([_spec()], NOW)
    rule = html.split(".act-title {")[1].split("}")[0]
    assert "overflow-wrap: anywhere" in rule
    assert "nowrap" not in rule


def test_activity_strip_header_wraps_at_narrow_widths():
    html = render_index([_spec()], NOW)
    rule = html.split(".actstrip-head {")[1].split("}")[0]
    assert "flex-wrap: wrap" in rule


def test_activity_strip_stacks_and_left_aligns_in_the_card_layout():
    html = render_index([_spec()], NOW)
    narrow = "".join(html.split("@media (max-width: 900px)")[1:])
    assert ".actlist li { grid-template-columns: 1.2rem minmax(0, 1fr)" in narrow
    assert ".actstrip-more { text-align: left; }" in narrow


def test_render_strip_omits_thread_count_when_it_adds_nothing():
    """"2 updates in 2 threads" repeats the first number — meaningful-only."""
    html = _render_with(SpecActivity(known=True, events=[_event(1), _event(2)]))
    head = html.split('class="actstrip-head"')[1].split("</div>")[0]
    assert "2 updates" in head
    assert "in 2 threads" not in head


def test_render_strip_shows_thread_count_when_it_differs():
    events = [_event(1), _event(1, days_ago=2), _event(2)]
    html = _render_with(SpecActivity(known=True, events=events))
    head = html.split('class="actstrip-head"')[1].split("</div>")[0]
    assert "3 updates" in head and "in 2 threads" in head


def test_render_panel_row_omits_thread_count_when_equal():
    html = _render_with(SpecActivity(known=True, events=[_event(1), _event(2)]))
    row = html.split(">New this week</dt>")[1].split("</dd>")[0]
    assert "thread" not in row


# ---------------- sortable columns carry explicit keys ----------------


def test_render_pulse_cell_carries_a_numeric_sort_key():
    """Sorting on the cell text ordered Pulse alphabetically ("active" <
    "blocker open 2309d" < "no activity 272d")."""
    html = render_index([_spec()], NOW)
    pulse_cell = html.split('class="pulse"')[1].split(">")[0]
    assert "data-sort=" in pulse_cell


def test_render_interop_cell_carries_a_numeric_sort_key():
    html = render_index([_spec()], NOW)
    cell = html.split('class="interop"')[1].split(">")[0]
    assert "data-sort=" in cell


def test_render_sort_js_prefers_data_sort_over_cell_text():
    html = render_index([_spec()], NOW)
    assert "dataset.sort" in html


def test_render_interop_and_pulse_headers_show_a_sort_glyph():
    """They were already sortable (every th gets a handler) but showed no glyph,
    so the affordance lied."""
    html = render_index([_spec()], NOW)
    head = html.split("<thead>")[1].split("</thead>")[0]
    for column in ("Interop", "Pulse"):
        cell = head.split(column)[1].split("</th>")[0]
        assert "sort-glyph" in cell, column
