/* Spec text search over window.SPECTEXT_INDEX (spectext-data.js). Pasted
 * rendered text is matched against each spec's source rendered per line; a
 * hit maps back to source line numbers for source/blame/history links. Exact
 * match first; else the longest run of the pasted words that appears.
 * Pure core is exported for Node tests; DOM wiring is browser-only. */
(function (root) {
  "use strict";

  // Same text either side, as words: lower case, every run of punctuation or
  // whitespace becomes one space. Copies and sources differ mostly in
  // punctuation (curly vs straight quotes, enum values quoted by one tool and
  // not the other, brackets around references), never in the words.
  function normalize(s) {
    return String(s || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  }

  // Rendered-only furniture a copy picks up at the start of each pasted line:
  // step numbers ("3.", "1.2.") and bullets. Pilcrows and section marks are
  // punctuation, so normalize drops them.
  function cleanQuery(q) {
    return normalize(String(q || "").replace(/^[ \t]*(?:\d+(?:\.\d+)*\.|[•·*-])[ \t]+/gm, ""));
  }

  const MAX_WORDS = 80;

  function prepare(spec) {
    if (spec._joined !== undefined) return spec;
    const starts = [];
    let pos = 0;
    const parts = spec.texts.map((t) => {
      const n = normalize(t);
      starts.push(pos);
      pos += n.length + 1;
      return n;
    });
    spec._joined = parts.join(" ");
    spec._starts = starts;
    return spec;
  }

  // Index of the text line containing character offset `at`.
  function lineIndexAt(spec, at) {
    const s = spec._starts;
    let lo = 0, hi = s.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (s[mid] <= at) lo = mid; else hi = mid - 1;
    }
    return lo;
  }

  function hitFor(spec, start, piece) {
    const a = lineIndexAt(spec, start);
    const b = lineIndexAt(spec, start + Math.max(piece.length - 1, 0));
    return { spec, piece, firstIdx: a, lastIdx: b, first: spec.lines[a], last: spec.lines[b] };
  }

  // Every place `piece` occurs, across the given specs (up to `max`).
  function collect(specs, piece, max) {
    const hits = [];
    for (const spec of specs) {
      let i = spec._joined.indexOf(piece);
      while (i !== -1 && hits.length < max) {
        hits.push(hitFor(spec, i, piece));
        i = spec._joined.indexOf(piece, i + 1);
      }
    }
    return hits;
  }

  // Hits for any run of `k` consecutive words.
  function runsOf(specs, words, k, max) {
    const seen = new Set();
    let hits = [];
    for (let i = 0; i + k <= words.length && hits.length < max; i++) {
      const piece = words.slice(i, i + k).join(" ");
      if (seen.has(piece)) continue;
      seen.add(piece);
      hits = hits.concat(collect(specs, piece, max - hits.length));
    }
    return hits;
  }

  /* -> {mode: "exact"|"partial"|"none", hits, matched, total, pasted, max}.
   * `matched` = words the hit covers, `total` = words searched (a paste is cut
   * to MAX_WORDS; `pasted` is its full word count), `max` = the hit cap. */
  function search(index, q, opts) {
    opts = opts || {};
    const all = cleanQuery(q).split(" ").filter(Boolean);
    const words = all.slice(0, MAX_WORDS);
    const specs = index.specs.filter((s) => !opts.spec || s.shortname === opts.spec).map(prepare);
    const max = opts.max || 20;
    const out = (mode, hits, matched) => ({ mode, hits, matched, total: words.length, pasted: all.length, max });
    if (!words.length) return out("none", [], 0);
    const exact = collect(specs, words.join(" "), max);
    if (exact.length) return out("exact", exact, words.length);
    // Partial: the longest run of 3+ consecutive words found anywhere. A run
    // of k words implies runs of every shorter length, so binary-search k.
    let lo = Math.min(words.length, 3);
    let hi = words.length - 1, best = null;
    while (lo <= hi) {
      const k = (lo + hi) >> 1;
      const hits = runsOf(specs, words, k, max);
      if (hits.length) { best = { k, hits }; lo = k + 1; } else hi = k - 1;
    }
    return best ? out("partial", best.hits, best.k) : out("none", [], 0);
  }

  // "#L5" or "#L5-L7" (sep "-L"), or "5" / "5–7" for display (sep "–").
  function lineRange(first, last, sep) {
    return first === last ? String(first) : first + sep + last;
  }

  function lineAnchor(first, last) {
    return "#L" + lineRange(first, last, "-L");
  }

  function links(hit) {
    const s = hit.spec, a = lineAnchor(hit.first, hit.last);
    const at = s.repo + "/{kind}/" + s.sha + "/" + s.path;
    return {
      source: "https://github.com/" + at.replace("{kind}", "blob") + a,
      blame: "https://github.com/" + at.replace("{kind}", "blame") + a,
      history: "https://github.com/" + s.repo + "/commits/" + s.branch + "/" + s.path,
      raw: "https://raw.githubusercontent.com/" + s.repo + "/" + s.sha + "/" + s.path,
    };
  }

  /* The matched lines plus one line either side, in their original text (not
   * the normalized copy used for matching), as [{text, mark}] with only the
   * matched words marked: their words in order, any punctuation between. */
  function context(hit) {
    const s = hit.spec;
    const from = Math.max(hit.firstIdx - 1, 0), to = Math.min(hit.lastIdx + 1, s.texts.length - 1);
    const text = s.texts.slice(from, to + 1).join(" ");
    const words = hit.piece.split(" ").map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const m = new RegExp("(?<![\\p{L}\\p{N}])" + words.join("[^\\p{L}\\p{N}]+") + "(?![\\p{L}\\p{N}])", "iu").exec(text);
    if (!m) return [{ text, mark: false }];
    return [
      { text: text.slice(0, m.index), mark: false },
      { text: m[0], mark: true },
      { text: text.slice(m.index + m[0].length), mark: false },
    ].filter((seg) => seg.text);
  }

  function parseHash(hash) {
    const p = new URLSearchParams(String(hash || "").replace(/^#/, ""));
    return { q: p.get("q") || "", spec: p.get("spec") || "" };
  }

  function buildHash(st) {
    const p = new URLSearchParams();
    if (st.q) p.set("q", st.q);
    if (st.spec) p.set("spec", st.spec);
    const s = p.toString();
    return s ? "#" + s : "";
  }

  const api = { normalize, cleanQuery, prepare, search, links, context, lineAnchor, lineRange, parseHash, buildHash, statusText };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.SpecTextSearch = api;

  // ---------------------------------------------------------------- DOM wiring
  if (typeof document === "undefined") return;

  const MIN_CHARS = 8;
  const rawCache = {};

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function link(cls, text, href) {
    const a = el("a", cls, text);
    a.href = href;
    return a;
  }

  const OPEN_RAW = 1;  // results whose source lines load straight away

  // The raw source lines (markup and all) into `pre`; the file is fetched
  // once per spec, the first time any of its hits is opened.
  function fillRaw(hit, pre) {
    const s = hit.spec;
    rawCache[s.shortname] = rawCache[s.shortname] ||
      fetch(links(hit).raw).then((r) => (r.ok ? r.text() : Promise.reject(r.status))).then((t) => t.split("\n"));
    rawCache[s.shortname].then((lines) => {
      const from = Math.max(hit.first - 1, 1), to = Math.min(hit.last + 1, lines.length);
      for (let n = from; n <= to; n++) {
        const row = el("span", n >= hit.first && n <= hit.last ? "sraw-line sraw-hit" : "sraw-line");
        row.appendChild(el("span", "sraw-num", String(n)));
        row.appendChild(el("span", "sraw-code", lines[n - 1]));
        pre.appendChild(row);
      }
    }).catch(() => { pre.textContent = "Source lines unavailable — open the file link above."; });
  }

  function resultNode(hit, open) {
    const card = el("section", "sres");
    const head = el("div", "sres-head");
    head.appendChild(el("span", "sres-spec", hit.spec.label));
    const l = links(hit);
    // The answer itself: file:lines, linking to those lines at the indexed commit.
    head.appendChild(link("sres-loc", hit.spec.path + ":" + lineRange(hit.first, hit.last, "–") + " ↗", l.source));
    head.appendChild(link("sres-link", "blame ↗", l.blame));
    head.appendChild(link("sres-link", "history ↗", l.history));
    card.appendChild(head);
    const p = el("p", "sres-text");
    for (const seg of context(hit)) p.appendChild(seg.mark ? el("mark", null, seg.text) : document.createTextNode(seg.text));
    card.appendChild(p);
    const details = el("details", "sraw-box");
    const summary = el("summary", "sraw-toggle");
    summary.appendChild(el("span", "sraw-caret", "▸"));
    summary.appendChild(document.createTextNode("source lines"));
    details.appendChild(summary);
    const pre = el("pre", "sraw");
    details.appendChild(pre);
    let filled = false;
    const fill = () => { if (!filled) { filled = true; fillRaw(hit, pre); } };
    details.addEventListener("toggle", () => { if (details.open) fill(); });
    if (open) { details.open = true; fill(); }
    card.appendChild(details);
    return card;
  }

  // The status line: what matched, plus any cap that applied (never silent).
  function statusText(r, nSpecs, filtered) {
    const where = filtered ? "" : " across " + nSpecs + " specs";
    const count = r.hits.length >= r.max ? r.max + "+" : String(r.hits.length);
    const cut = r.pasted > r.total ? " · first " + r.total + " of " + r.pasted + " words used" : "";
    if (r.mode === "exact") return count + " exact match" + (r.hits.length === 1 ? "" : "es") + where + cut;
    if (r.mode === "partial") {
      return "No exact match. Closest: " + r.matched + " of " + r.total + " words in a row" +
        (r.hits.length > 1 ? " (" + count + " places)" : "") + cut;
    }
    return "No match" + where + " (not even 3 words in a row). The text may be generated by the build " +
      "(numbering, indexes), or changed since the indexed commit." + cut;
  }

  function init() {
    const index = root.SPECTEXT_INDEX;
    const q = document.getElementById("sq");
    if (!index || !q) return;
    const spec = document.getElementById("sspec");
    const status = document.getElementById("sstatus");
    const results = document.getElementById("sresults");

    let last = null;
    function run(updateHash) {
      const st = { q: q.value, spec: spec.value };
      const key = cleanQuery(st.q) + "\u0000" + st.spec;
      if (key === last) return;  // same words, same filter: nothing to redo
      last = key;
      if (updateHash) history.replaceState(null, "", buildHash({ q: st.q.trim(), spec: st.spec }) || location.pathname);
      results.textContent = "";
      if (cleanQuery(st.q).length < MIN_CHARS) {
        status.textContent = st.q.trim() ? "Paste a little more text (a phrase or a sentence)." : "";
        return;
      }
      const r = search(index, st.q, { spec: st.spec });
      status.textContent = statusText(r, index.specs.length, Boolean(st.spec));
      r.hits.forEach((hit, i) => results.appendChild(resultNode(hit, i < OPEN_RAW)));
    }

    const st = parseHash(location.hash);
    q.value = st.q;
    spec.value = st.spec;
    run(false);
    let timer = null;
    q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => run(true), 200); });
    spec.addEventListener("change", () => run(true));
    window.addEventListener("hashchange", () => { const h = parseHash(location.hash); q.value = h.q; spec.value = h.spec; run(false); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(typeof window !== "undefined" ? window : globalThis);
