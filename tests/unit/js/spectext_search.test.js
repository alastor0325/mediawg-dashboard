// Run by tests/unit/test_js.py (node --test).
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const S = require(path.resolve(__dirname, "../../../static/spectext-search.js"));

function index() {
  return { specs: [
    { shortname: "encrypted-media", label: "EME", repo: "w3c/encrypted-media", branch: "main",
      sha: "abc", path: "eme.html",
      lines: [189, 190, 191, 192],
      texts: ["used by the user agent to select a CDM and identify the source of a key-related",
              "event. User agents MUST support the Common Key Systems. User agents MAY also",
              "provide additional CDMs with corresponding Key System strings.",
              "A Key System string is always a reverse domain name."] },
    { shortname: "media-capabilities", label: "Media Capabilities", repo: "w3c/media-capabilities",
      branch: "main", sha: "def", path: "index.bs", lines: [140], texts: ["audio and/or video MUST exist."] },
  ] };
}

test("exact match spanning source lines maps to the first and last line", () => {
  const r = S.search(index(), "User agents MUST support the Common Key Systems. User agents MAY also provide additional CDMs");
  assert.equal(r.mode, "exact");
  assert.equal(r.hits.length, 1);
  assert.deepEqual([r.hits[0].first, r.hits[0].last], [190, 191]);
});

test("rendered copy quirks: wrapping, curly quotes, case, step numbers", () => {
  const idx = index();
  idx.specs[1].texts = ["If the “type” is not valid, return false."];
  const r = S.search(idx, '3. If the "type"\n   is NOT valid,  return false.');
  assert.equal(r.mode, "exact");
  assert.equal(r.hits[0].spec.shortname, "media-capabilities");
});

test("partial match finds the longest run of the pasted words", () => {
  const r = S.search(index(), "User agents MUST support the Common Key Systems and some edited ending");
  assert.equal(r.mode, "partial");
  assert.equal(r.matched, 8);
  assert.equal(r.total, 12);
  assert.equal(r.hits[0].first, 190);
});

test("no match reports none", () => {
  assert.equal(S.search(index(), "completely unrelated words here zebra").mode, "none");
});

test("spec filter limits the search", () => {
  assert.equal(S.search(index(), "MUST exist", { spec: "encrypted-media" }).mode, "none");
  assert.equal(S.search(index(), "MUST exist", { spec: "media-capabilities" }).mode, "exact");
});

test("links pin the commit with a line range", () => {
  const hit = S.search(index(), "MUST support the Common Key Systems. User agents MAY also provide").hits[0];
  assert.deepEqual(S.links(hit), {
    source: "https://github.com/w3c/encrypted-media/blob/abc/eme.html#L190-L191",
    blame: "https://github.com/w3c/encrypted-media/blame/abc/eme.html#L190-L191",
    history: "https://github.com/w3c/encrypted-media/commits/main/eme.html",
    raw: "https://raw.githubusercontent.com/w3c/encrypted-media/abc/eme.html",
  });
  assert.equal(S.lineAnchor(5, 5), "#L5");
  assert.equal(S.lineRange(5, 7, "–"), "5–7");
});

test("context marks only the matched words, in original case, with a line either side", () => {
  const hit = S.search(index(), "the Common Key Systems").hits[0];
  assert.deepEqual(S.context(hit), [
    { text: "used by the user agent to select a CDM and identify the source of a key-related event. User agents MUST support ", mark: false },
    { text: "the Common Key Systems", mark: true },
    { text: ". User agents MAY also provide additional CDMs with corresponding Key System strings.", mark: false },
  ]);
});

test("context marks a match that spans punctuation and a line break", () => {
  const hit = S.search(index(), "Common Key Systems User agents MAY also provide").hits[0];
  assert.equal(S.context(hit).find((s) => s.mark).text, "Common Key Systems. User agents MAY also provide");
});

test("step numbers are stripped at the start of every pasted line", () => {
  assert.equal(S.cleanQuery("1. Let x be y.\n  2. If x, abort."), "let x be y if x abort");
});

test("any run of 3+ words counts as partial, however long the paste", () => {
  const filler = Array(30).fill("zzz").join(" ");
  const r = S.search(index(), filler + " MUST support the " + filler);
  assert.equal(r.mode, "partial");
  assert.equal(r.matched, 3);
});

test("status line states caps instead of hiding them", () => {
  const base = { hits: [], matched: 0, total: 80, pasted: 80, max: 20 };
  assert.equal(S.statusText({ ...base, mode: "exact", hits: Array(20).fill({}), matched: 80 }, 9, false),
    "20+ exact matches across 9 specs");
  assert.match(S.statusText({ ...base, mode: "exact", hits: [{}], pasted: 200 }, 9, true),
    /^1 exact match · first 80 of 200 words used$/);
  assert.match(S.statusText({ ...base, mode: "partial", hits: [{}], matched: 12, total: 20, pasted: 20 }, 9, false),
    /Closest: 12 of 20 words in a row$/);
  assert.match(S.statusText({ ...base, mode: "none" }, 9, false), /not even 3 words in a row/);
});

test("cleanQuery drops leading step numbers and bullets; marks are punctuation", () => {
  assert.equal(S.cleanQuery("3.1. Key System ¶"), "key system");
  assert.equal(S.cleanQuery("• a bullet"), "a bullet");
  assert.equal(S.cleanQuery("§ Key System"), "key system");
});

test("punctuation differences don't matter: brackets, apostrophes, dashes", () => {
  const idx = index();
  idx.specs[1].texts = ["Let configuration's type be [RFC6381] codecs — see below."];
  assert.equal(S.search(idx, "Let configuration’s type be RFC6381 codecs - see below", { spec: "media-capabilities" }).mode, "exact");
});

test("partial search returns the longest run (binary search over run length)", () => {
  const idx = index();
  idx.specs[1].texts = ["one two three four five six seven eight nine ten"];
  const r = S.search(idx, "zero one two three four five six seven X Y Z", { spec: "media-capabilities" });
  assert.equal(r.mode, "partial");
  assert.equal(r.matched, 7);
});

test("long pastes are cut to 80 words", () => {
  const r = S.search(index(), Array(200).fill("word").join(" "));
  assert.equal(r.total, 80);
});

test("hash round-trips", () => {
  assert.deepEqual(S.parseHash(S.buildHash({ q: "MUST exist", spec: "x" })), { q: "MUST exist", spec: "x" });
  assert.equal(S.buildHash({ q: "", spec: "" }), "");
});

test("double quotes are ignored on both sides (tools quote enum values differently)", () => {
  const idx = index();
  idx.specs[1].texts = ['If readyState is in the ""ended"" state then run the steps.'];
  assert.equal(S.search(idx, 'If readyState is in the "ended" state then run', { spec: "media-capabilities" }).mode, "exact");
  assert.equal(S.search(idx, "If readyState is in the ended state then run", { spec: "media-capabilities" }).mode, "exact");
});
