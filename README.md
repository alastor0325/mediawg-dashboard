# mediawg-dashboard

Read-only, **vendor-neutral** status dashboard for the W3C Media Working Group.
Consolidates each spec's Rec-track stage, next-gate readiness, cross-engine
interop, and health into one daily-refreshed view, with a click-to-expand detail
panel per spec.

## Status

Expandable per-spec view implemented (`make refresh` fetches live data and
renders `output/index.html`). Each row shows **Stage · Next-gate · Interop
(neutral C/F/S tri-dot + all-engines WPT %) · Pulse**, plus a roll-up of how
many specs ship cross-engine. Clicking a spec expands the **New this week**
activity strip (below) and three groups: Standardization & next gate (stage age,
blocker checklist, horizontal-review matrix, charter target vs slippage),
Interoperability (per-engine support, WPT, coverage), and Activity & health
(new-this-week count, open issues/PRs, oldest open issue, commit sparkline).

**Pulse** rolls each spec's health into one tier + reason. "Activity" means
commits **or** discussion, whichever is more recent — a spec can be busy in
issues while its ED sees no commits for months. Clicking **Pulse** sorts by
recency (most recently active first); **Interop** and the registries' **Review**
sort by support/review completeness.

**New-activity notifications.** A spec whose repo saw discussion in the last
**7 days** carries a rust count badge after its title — one per comment (issue,
PR conversation, and inline PR review) plus each opened / closed / merged event.
Expanding the row leads with a **New this week** strip listing those updates
**deduped to one row per issue/PR**, each linking to the thread with what
happened, who took part, and how long ago. The window is computed at build time,
so the strip states its boundary date explicitly. A quiet week shows no badge; a
*failed* fetch shows "—" rather than a false "0" (unknown ≠ zero). Not detected:
reopens and PR review submissions (both need extra per-issue API calls).
Registries carry no badge — most share their parent spec's repo, so repo activity
attributed to a registry would misattribute.

A second **Registries** ledger (registry track, Process §6.5) sits below the
specs table: each of the 6 MediaWG registries shows **Stage · Next-gate
(→ Candidate Snapshot) · horizontal Review (n/5) · Entries**, expanding to a
two-group panel (Registry & next gate with the blocker checklist + 5 review
chips; Table with entry count / pending). It shares the specs' stage/gate/review
model but drops the interop/WPT/pulse axes (a registry documents values, it
isn't shipped or tested). The two tables are fully independent — sorting one
never reorders the other.

**Minutes tab** (`minutes.html`). A second page, reached by the **Status ·
Minutes** tabs in the masthead, indexes the WG's public meeting minutes on
w3.org. The **last 6 months** are indexed in full: each agenda topic (one
`<h3>` in the scribe.perl minutes) is one entry that deep-links to its own
section of the minutes. With an empty search box the page lists those meetings,
newest first; expand a meeting to see its topics. Typing searches topic titles,
resolutions and the discussion text in the browser. Every word must match; a typo in a title word is tolerated; title and
spec-tag matches rank above text-only matches. Filters: spec, year, resolutions
only; sort: newest first or best match. The search state lives in the URL hash
(`minutes.html#q=key+rotation&spec=encrypted-media`), so a search can be shared.
Attendee lists and speaker labels are not indexed (names said inside the
discussion stay, as part of the record).

**Older minutes** (back to 2019) are never fetched. They are listed as plain
links titled from the URL ("Media WG minutes", "webrtc minutes"), found by
search on their date ("june 2024"), group, or the subject of the mail that
announced them ("TPAC"); the Year filter covers them too. Their topics are not searchable, because their content isn't
fetched.

Topics are **tagged with a spec** when the topic title names it (its title or an
`aliases` entry in `config/specs.yaml`, e.g. `EME`, `MMS`), or links into its
repo. A topic with no tag of its own takes the specs named in the meeting title
("Media WG meeting / Encrypted Media Extensions"). A search for a spec's name
(e.g. "EME") also finds topics tagged with that spec. Each spec's panel on the
Status page shows **Last in minutes**: the newest tagged topic in the last 6
months, how many more topics about the spec were discussed that day, and a link
to all of them on the Minutes tab.

Minutes are found from three sources, because none is complete: "Minutes" posts
on the public-media-wg mailing list (this also covers joint meetings hosted by
other groups), the agenda files in `w3c/media-wg/meetings`, and a probe of the
last 21 days (minutes are often online before anyone mails them). Pages are
fetched with the system `curl`: w3.org's Cloudflare bot check refuses Python
HTTP clients. Requests are paced at one per second with a per-run budget; a 429
or a Cloudflare check page stops fetching for the run (it is never recorded as
a missing page) and the next run continues. Parsed pages and the mailing-list
scan are cached in `data/minutes_cache.json`; pages for meetings older than 30
days are final. The first refresh takes a few minutes (it reads the mailing-list
history once); later refreshes take seconds. If a fetch fails, the cached copy
is kept.

**Spec text tab** (`spectext.html`). Paste text copied from a rendered spec to
find the source lines it came from, for `git blame` / history. A plain search in
the repo misses such text, because the source wraps it in markup. At refresh,
each spec's source file (`source` / `source_branch` in `config/specs.yaml`) is
read from GitHub at its branch head and rendered to plain text line by line:
tags are dropped and `[=term=]`, `{{Interface/member}}`, `|var|` and `[[!REF]]`
become the words a reader sees (plus `[$op$]`, markdown lists and `` `code` ``
in Bikeshed sources, detected by their metadata block). In the browser the
pasted text is matched against that rendering, ignoring case, punctuation, line
wrapping and a step number or bullet at the start of each pasted line; the
first 80 words of a paste are used (the status line says so when it cuts).
Each hit shows the spec and `file:lines` (a link to those lines, pinned to the
indexed commit), **blame** at that commit and the file's **history**, the
rendered text with the matched words marked, and the raw source lines. With no
exact match, the longest run of 3 or more pasted words is shown ("Closest: 12 of
20 words in a row"). Text the build generates (section and step numbers,
indexes, reference lists) is not in the source and can't be found. Renderings
are cached in `data/spectext_cache.json` by commit and renderer version; a
failed fetch keeps the last good copy.

Data sources: W3C API (stage/dates, incl. registry status), GitHub API (repo
issues → backlog/blocking, commits → activity; `issues?since` +
`issues/comments?since` + `pulls/comments?since` → the new-activity window; the
horizontal groups' **request repos** — a11y/i18n/privacy/security-request + w3ctag/design-reviews — matched by
spec title → the 5 horizontal-review states, closed=resolved / open=in-progress),
wpt.fyi (interop test scores), webstatus.dev (per-engine support), and neutral
config facts (charter targets + registry entry counts in `config/specs.yaml`).
Any single source failing degrades that field to "unknown" rather than aborting
the refresh.

Design notes and phase plan: `docs/expandable-view-plan.md`,
`docs/spec-process-flow.md`, `docs/spec-inventory.md`.

## Quick start

```sh
make install       # creates .venv and installs deps via uv
make refresh       # fetches data and renders the dashboard
make brief         # prints the morning brief (no-op in Phase 0)
make test          # runs unit tests (incl. the pages' search JS, if node is installed)
make clean         # removes generated output and caches
```

## Layout

```
src/mediawg_dashboard/   Python package
config/specs.yaml        The 9 MediaWG specs + 6 registries tracked
templates/               Jinja2 templates (index = Status, minutes = Minutes;
                         _base.css.j2 + _masthead.html.j2 are shared)
static/                  Copied into output/ (favicon, minutes/spectext search JS)
tests/unit/              Unit tests, mock all I/O
tests/integration/       Integration tests (real I/O), if any
output/                  Rendered HTML (gitignored)
data/cache/              API response cache (gitignored)
data/history.json        Daily snapshots for trend signals (gitignored)
data/minutes_cache.json  Parsed meeting minutes + mailing-list scan state (gitignored)
data/spectext_cache.json Spec sources rendered per line, by commit (gitignored)
data/annotations.yaml    Optional personal layer (gitignored)
```

## Dev flow

All code changes follow the **mediawg-dashboard Dev Loop** in `.claude/skills/mediawg-dashboard-dev/skill.md`.

## License

Not yet licensed. Will be decided if/when upstream contribution becomes a real prospect.
