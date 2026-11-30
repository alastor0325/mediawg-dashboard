// Run by tests/unit/test_minutes_search_js.py (node --test).
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const S = require(path.resolve(__dirname, "../../../static/minutes-search.js"));

function index() {
  return {
    specs: [
      { shortname: "encrypted-media", label: "EME", names: ["Encrypted Media Extensions", "EME"] },
      { shortname: "media-source", label: "MSE", names: ["Media Source Extensions", "MSE", "Managed Media Source"] },
    ],
    meetings: [
      { url: "https://w/2026/11/12", date: "2026-11-12", title: "Media WG meeting / EME", topics: [
        { id: "ffff", title: "Continuous Key Rotation", text: "the CDM may rotate keys without a license request", resolutions: [], links: [], specs: ["encrypted-media"] },
        { id: "2ed9", title: "Clarify KeyStatus behaviour on remove()", text: "status", resolutions: ["Keep released status until close()"], links: [{ label: "#571", url: "https://github.com/w3c/encrypted-media/issues/571" }], specs: ["encrypted-media"] },
        { id: "5ef7", title: "Managed Media Source", text: "detachable source buffers", resolutions: [], links: [], specs: ["media-source"] },
      ]},
      { url: "https://w/2025/03/11", date: "2025-03-11", title: "Media WG", topics: [
        { id: "t1", title: "Charter renewal", text: "EME is in scope; key rotation came up", resolutions: [], links: [], specs: [] },
        { id: "t2", title: "Next meeting", text: "April", resolutions: [], links: [], specs: [] },
      ]},
    ],
  };
}

const titles = (r) => r.hits.map((h) => h.topic.title);

test("normalize lowercases, strips accents and punctuation", () => {
  assert.equal(S.normalize("  KeyStatus — remove()  Café "), "keystatus remove cafe");
});

test("spec alias finds topics tagged with the spec even without the word", () => {
  const r = S.search(index(), { q: "EME", sort: "date" });
  assert.deepEqual(titles(r), ["Continuous Key Rotation", "Clarify KeyStatus behaviour on remove()", "Charter renewal"]);
  assert.equal(r.meetings, 2);
});

test("every word must match (AND)", () => {
  assert.deepEqual(titles(S.search(index(), { q: "key rotation" })), ["Continuous Key Rotation", "Charter renewal"]);
  assert.deepEqual(titles(S.search(index(), { q: "rotation zebra" })), []);
});

test("typo in a title word still matches", () => {
  assert.deepEqual(titles(S.search(index(), { q: "keystatsu" })), ["Clarify KeyStatus behaviour on remove()"]);
});

test("short words get no typo budget", () => {
  assert.equal(S.withinDistance("mse", "eme", 0), false);
  assert.deepEqual(titles(S.search(index(), { q: "msx" })), []);
});

test("score sort puts title matches before text-only matches", () => {
  const r = S.search(index(), { q: "rotation", sort: "score" });
  assert.deepEqual(titles(r), ["Continuous Key Rotation", "Charter renewal"]);
  assert.ok(r.hits[0].score > r.hits[1].score);
});

test("filters: spec, year, resolutions only — with an empty query", () => {
  assert.deepEqual(titles(S.search(index(), { q: "", spec: "media-source" })), ["Managed Media Source"]);
  assert.deepEqual(titles(S.search(index(), { q: "", year: "2025" })), ["Charter renewal", "Next meeting"]);
  assert.deepEqual(titles(S.search(index(), { q: "", res: true })), ["Clarify KeyStatus behaviour on remove()"]);
});

test("snippet prefers a matching resolution and marks the word", () => {
  const t = index().meetings[0].topics[1];
  const segs = S.snippet(t, ["released"]);
  assert.equal(segs.map((s) => s.text).join(""), "RESOLVED: Keep released status until close()");
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), ["released"]);
});

test("snippet trims long text around the match with ellipses", () => {
  const t = { text: "a ".repeat(300) + "needle " + "b ".repeat(300), resolutions: [] };
  const joined = S.snippet(t, ["needle"], 60).map((s) => s.text).join("");
  assert.ok(joined.startsWith("…") && joined.endsWith("…") && joined.includes("needle"));
});

test("highlight escapes regex characters in the query", () => {
  assert.deepEqual(S.highlight("call remove() now", ["remove()"]).filter((s) => s.mark).map((s) => s.text), ["remove()"]);
});

test("hash round-trips state and omits defaults", () => {
  const st = { q: "key rotation", spec: "encrypted-media", year: "2026", res: true, sort: "score" };
  assert.deepEqual(S.parseHash(S.buildHash(st)), st);
  assert.equal(S.buildHash({ q: "", spec: "", year: "", res: false, sort: "date" }), "");
  assert.equal(S.parseHash("#spec=media-source").sort, "date");
});

test("isActive is false only for the empty browse state", () => {
  assert.equal(S.isActive(S.parseHash("")), false);
  assert.equal(S.isActive(S.parseHash("#sort=score")), false);
  assert.equal(S.isActive(S.parseHash("#year=2026")), true);
});

test("words match at a word start, not inside another word", () => {
  const idx = index();
  idx.meetings[1].topics[1].text = "the implementation of the element";
  // "eme" must not hit "implementation"/"element"; tag + "EME is in scope" still do.
  assert.deepEqual(titles(S.search(idx, { q: "eme" })), ["Continuous Key Rotation", "Clarify KeyStatus behaviour on remove()", "Charter renewal"]);
  // A prefix of a word still matches: "key" finds "keys" and "KeyStatus".
  assert.ok(titles(S.search(idx, { q: "key" })).includes("Clarify KeyStatus behaviour on remove()"));
  assert.ok(titles(S.search(idx, { q: "implement" })).includes("Next meeting"));
});

test("highlight and snippet mark only word-start matches", () => {
  assert.deepEqual(S.highlight("EME implementation", ["eme"]).filter((s) => s.mark).map((s) => s.text), ["EME"]);
  const segs = S.snippet({ text: "an implementation detail; EME later", resolutions: [] }, ["eme"]);
  assert.deepEqual(segs.filter((s) => s.mark).map((s) => s.text), ["EME"]);
});

function withArchived() {
  const idx = index();
  idx.archived = [
    { url: "https://w/2024/06/18", date: "2024-06-18", date_label: "18 Jun 2024", when: "18 June 2024", title: "Media WG minutes", subject: "Minutes from W3C Media WG meeting 18 June 2024" },
    { url: "https://w/2023/09/15", date: "2023-09-15", date_label: "15 Sep 2023", when: "15 September 2023", title: "webrtc minutes", subject: "Minutes from Media WG and WebRTC WG joint meeting" },
  ];
  return idx;
}

test("link-only older minutes match on date, group title and mail subject", () => {
  const urls = (r) => r.archived.map((a) => a.url);
  assert.deepEqual(urls(S.search(withArchived(), { q: "june 2024" })), ["https://w/2024/06/18"]);
  assert.deepEqual(urls(S.search(withArchived(), { q: "webrtc" })), ["https://w/2023/09/15"]);
  assert.deepEqual(urls(S.search(withArchived(), { q: "joint" })), ["https://w/2023/09/15"]);
  // Topics of old minutes are unknown, so a topic word finds no old rows.
  assert.deepEqual(urls(S.search(withArchived(), { q: "rotation" })), []);
});

test("link-only rows follow the year filter and drop out under spec/resolution filters", () => {
  const idx = withArchived();
  assert.equal(S.search(idx, { q: "", year: "2023" }).archived.length, 1);
  assert.equal(S.search(idx, { q: "minutes", spec: "encrypted-media" }).archived.length, 0);
  assert.equal(S.search(idx, { q: "minutes", res: true }).archived.length, 0);
});

test("an index without link-only rows still searches", () => {
  assert.deepEqual(S.search(index(), { q: "eme" }).archived, []);
});
