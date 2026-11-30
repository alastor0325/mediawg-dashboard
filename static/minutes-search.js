/* Minutes search over window.MINUTES_INDEX (minutes-data.js). Every query word
 * must match at a word start in the title (or within 1-2 typos of a title
 * word), a tagged spec's names, a resolution, or the text; that order is the
 * score order. Pure core is exported for Node tests; DOM wiring is browser-only. */
(function (root) {
  "use strict";

  function normalize(s) {
    return String(s || "")
      .normalize("NFKD").replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  function tokenize(q) {
    const n = normalize(q);
    return n ? n.split(" ") : [];
  }

  // True when the edit distance between a and b is <= max (early exit).
  function withinDistance(a, b, max) {
    if (Math.abs(a.length - b.length) > max) return false;
    let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      const cur = [i];
      let best = i;
      for (let j = 1; j <= b.length; j++) {
        const cost = a[i - 1] === b[j - 1] ? 0 : 1;
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
        best = Math.min(best, cur[j]);
      }
      if (best > max) return false;
      prev = cur;
    }
    return prev[b.length] <= max;
  }

  function typoBudget(token) {
    if (token.length >= 8) return 2;
    if (token.length >= 4) return 1;
    return 0;
  }

  // Fields are normalized to space-separated words, so a word-start match is
  // " " + token inside " " + field. Matching inside a word made "eme" hit
  // "implementation" and "element". prepare() stores the hot fields already
  // padded, so scoreTopic does this check without building strings.
  function hasWord(field, token) {
    return (" " + field).includes(" " + token);
  }

  // Same, for an already space-padded field and token (the per-keystroke path).
  function countOccurrences(paddedHay, paddedNeedle) {
    let n = 0, i = paddedHay.indexOf(paddedNeedle);
    while (i !== -1 && n < 4) { n++; i = paddedHay.indexOf(paddedNeedle, i + paddedNeedle.length); }
    return n;
  }

  // Word-start regex over raw (un-normalized) text, for snippets + highlights.
  // Memoized: one query renders up to 300 snippets with the same tokens.
  let regexKey = null, regexCache = {};
  function wordRegex(tokens, flags) {
    if (!tokens.length) return null;
    const key = tokens.join(" ");
    if (key !== regexKey) { regexKey = key; regexCache = {}; }
    if (!regexCache[flags]) {
      const escaped = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      regexCache[flags] = new RegExp("(?<![\\p{L}\\p{N}])(" + escaped.join("|") + ")", flags + "u");
    }
    const re = regexCache[flags];
    re.lastIndex = 0;
    return re;
  }

  // Precompute the normalized, space-padded fields once per index (cached on
  // the topic), so scoring never rebuilds a string per keystroke.
  function prepare(index) {
    const specNames = {};
    for (const s of index.specs) specNames[s.shortname] = normalize(s.names.join(" "));
    for (const m of index.meetings) {
      for (const t of m.topics) {
        if (t._n) continue;
        const title = normalize(t.title);
        const resList = t.resolutions.map(normalize);
        t._n = {
          title: " " + title,
          titleWords: title.split(" "),
          tags: " " + t.specs.map((sn) => specNames[sn] || "").join(" "),
          res: " " + resList.join(" "),
          resList,
          text: " " + normalize(t.text),
        };
      }
    }
    // Link-only rows match on title (group), spelled-out date and mail subject.
    for (const a of index.archived || []) {
      if (!a._n) a._n = normalize([a.title, a.when, a.subject].join(" "));
    }
    return index;
  }

  // Score one topic; 0 means "does not match every word".
  function scoreTopic(topic, tokens) {
    const n = topic._n;
    let score = 0;
    for (const tok of tokens) {
      const padded = " " + tok;
      const budget = typoBudget(tok);
      let s = 0;
      if (n.title.includes(padded)) s = 6;
      else if (n.tags.includes(padded)) s = 5;
      else if (budget && n.titleWords.some((w) => withinDistance(tok, w, budget))) s = 3;
      if (n.res.includes(padded)) s = Math.max(s, 3);
      if (!s && n.text.includes(padded)) s = 1 + 0.25 * countOccurrences(n.text, padded);
      if (!s) return 0;
      score += s;
    }
    return score;
  }

  /* opts: {q, spec, year, res, sort}. Returns {hits, meetings} where hits are
   * {meeting, topic, score}, ordered newest-first (sort="date") or by score. */
  function search(index, opts) {
    prepare(index);
    const tokens = tokenize(opts.q);
    const hits = [];
    const meetingSet = new Set();
    index.meetings.forEach((m) => {
      if (opts.year && !m.date.startsWith(opts.year)) return;
      for (const t of m.topics) {
        if (opts.spec && !t.specs.includes(opts.spec)) continue;
        if (opts.res && !t.resolutions.length) continue;
        const score = tokens.length ? scoreTopic(t, tokens) : 1;
        if (!score) continue;
        hits.push({ meeting: m, topic: t, score });
        meetingSet.add(m.url);
      }
    });
    // Stable sort: equal scores keep newest-first meeting order.
    if (opts.sort === "score") hits.sort((a, b) => b.score - a.score);
    return { hits, meetings: meetingSet.size, archived: searchArchived(index, opts, tokens) };
  }

  /* Older minutes are link-only (never fetched): they match on their date and
   * title words only, and have no spec tags or resolutions to filter on. */
  function searchArchived(index, opts, tokens) {
    if (opts.spec || opts.res) return [];
    const out = [];
    for (const a of index.archived || []) {
      if (opts.year && !a.date.startsWith(opts.year)) continue;
      if (tokens.every((tok) => hasWord(a._n, tok))) out.push(a);
    }
    return out;
  }

  /* A short excerpt around the first query word, as [{text, mark}] segments so
   * the caller can render with textContent (minutes text is never HTML). Uses a
   * matching resolution first, else the discussion text. */
  function snippet(topic, tokens, width) {
    width = width || 200;
    const resList = topic._n ? topic._n.resList : topic.resolutions.map(normalize);
    const ri = resList.findIndex((r) => tokens.some((t) => hasWord(r, t)));
    const res = ri === -1 ? null : topic.resolutions[ri];
    const source = res ? "RESOLVED: " + res : topic.text;
    if (!source) return [];
    const re = wordRegex(tokens, "i");
    const at = re ? source.search(re) : -1;
    let start = at <= 0 ? 0 : Math.max(0, at - Math.floor(width / 3));
    let end = Math.min(source.length, start + width);
    let piece = source.slice(start, end);
    if (start > 0) piece = "…" + piece;
    if (end < source.length) piece += "…";
    return highlight(piece, tokens);
  }

  function highlight(text, tokens) {
    const re = wordRegex(tokens, "gi");
    if (!re) return [{ text, mark: false }];
    const out = [];
    let last = 0, m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) out.push({ text: text.slice(last, m.index), mark: false });
      out.push({ text: m[0], mark: true });
      last = m.index + m[0].length;
    }
    if (last < text.length) out.push({ text: text.slice(last), mark: false });
    return out;
  }

  // "#q=EME&spec=encrypted-media&year=2026&res=1&sort=score" <-> state object.
  function parseHash(hash) {
    const p = new URLSearchParams(String(hash || "").replace(/^#/, ""));
    return {
      q: p.get("q") || "",
      spec: p.get("spec") || "",
      year: p.get("year") || "",
      res: p.get("res") === "1",
      sort: p.get("sort") === "score" ? "score" : "date",
    };
  }

  function buildHash(state) {
    const p = new URLSearchParams();
    if (state.q) p.set("q", state.q);
    if (state.spec) p.set("spec", state.spec);
    if (state.year) p.set("year", state.year);
    if (state.res) p.set("res", "1");
    if (state.sort === "score") p.set("sort", "score");
    const s = p.toString();
    return s ? "#" + s : "";
  }

  function isActive(state) {
    return Boolean(state.q || state.spec || state.year || state.res);
  }

  const api = { normalize, tokenize, hasWord, withinDistance, prepare, scoreTopic, search, snippet, highlight, parseHash, buildHash, isActive };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.MinutesSearch = api;

  // ---------------------------------------------------------------- DOM wiring
  if (typeof document === "undefined") return;

  const MAX_RESULTS = 300;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function topicNode(hit, tokens, labels) {
    const li = el("li", "mtopic");
    const head = el("div", "mtopic-head");
    const a = el("a", "mtopic-title", hit.topic.title);
    a.href = hit.meeting.url + "#" + hit.topic.id;
    head.appendChild(el("span", "mtopic-mark", "§"));
    head.appendChild(a);
    for (const sn of hit.topic.specs) head.appendChild(el("span", "spec-tag", labels[sn] || sn));
    if (hit.topic.resolutions.length) {
      const r = el("span", "mtopic-res", "resolved");
      r.title = hit.topic.resolutions.join(" · ");
      head.appendChild(r);
    }
    for (const link of hit.topic.links.slice(0, 3)) {
      const ia = el("a", "mtopic-issue", link.label);
      ia.href = link.url;
      head.appendChild(ia);
    }
    li.appendChild(head);
    if (tokens.length) {
      const segs = snippet(hit.topic, tokens);
      if (segs.length) {
        const p = el("p", "mtopic-snip");
        for (const s of segs) p.appendChild(s.mark ? el("mark", null, s.text) : document.createTextNode(s.text));
        li.appendChild(p);
      }
    }
    return li;
  }

  // Text with the query's words wrapped in <mark> (built with textContent).
  function marked(tag, cls, text, tokens) {
    const e = el(tag, cls);
    for (const seg of highlight(text, tokens || [])) {
      e.appendChild(seg.mark ? el("mark", null, seg.text) : document.createTextNode(seg.text));
    }
    return e;
  }

  function meetingHead(m, tokens) {
    const h = el("div", "mres-head");
    h.appendChild(el("span", "mtg-date", m.date_label));
    h.appendChild(marked("span", "mtg-title", m.title, tokens));
    const a = el("a", "mtg-link", "minutes ↗");
    a.href = m.url;
    h.appendChild(a);
    return h;
  }


  function init() {
    const index = root.MINUTES_INDEX;
    const form = document.getElementById("msearch");
    if (!index || !form) return;
    const q = document.getElementById("mq");
    const spec = document.getElementById("mspec");
    const year = document.getElementById("myear");
    const res = document.getElementById("mres");
    const sort = document.getElementById("msort");
    const status = document.getElementById("mstatus");
    const results = document.getElementById("mresults");
    const browse = document.getElementById("mbrowse");
    const labels = {};
    for (const s of index.specs) labels[s.shortname] = s.label;

    const read = () => ({ q: q.value.trim(), spec: spec.value, year: year.value, res: res.checked, sort: sort.value });
    const write = (st) => { q.value = st.q; spec.value = st.spec; year.value = st.year; res.checked = st.res; sort.value = st.sort; };

    function run(updateHash) {
      const st = read();
      if (updateHash) history.replaceState(null, "", buildHash(st) || location.pathname);
      results.textContent = "";
      if (!isActive(st)) {
        browse.hidden = false;
        results.hidden = true;
        status.textContent = "";
        return;
      }
      browse.hidden = true;
      results.hidden = false;
      const tokens = tokenize(st.q);
      const { hits, meetings, archived } = search(index, st);
      const spec_hit = index.specs.find((s) => tokens.length && s.names.concat([s.label]).some((n) => normalize(n) === tokens.join(" ")));
      const plural = (n, w) => n + " " + w + (n === 1 ? "" : "s");
      const parts = [hits.length
        ? plural(hits.length, "topic") + " in " + plural(meetings, "meeting") + " (" + index.window_label + ")"
        : "No topics in the " + index.window_label];
      if (spec_hit && hits.length) parts.push("includes topics tagged " + spec_hit.label);
      if (archived.length) parts.push(archived.length + " older minutes, link only");
      if (hits.length > MAX_RESULTS) parts.push("showing the first " + MAX_RESULTS + " — narrow the search");
      status.textContent = hits.length || archived.length
        ? parts.join(" · ")
        : "Nothing matches. Try fewer words, or clear the filters.";
      const shown = hits.slice(0, MAX_RESULTS);
      renderTopics(st, shown, tokens);
      renderArchived(archived.slice(0, MAX_RESULTS), tokens);
    }

    function renderArchived(list, tokens) {
      if (!list.length) return;
      const head = el("div", "section-head");
      head.appendChild(el("span", "section-label", "— Older minutes · link only"));
      head.appendChild(el("span", "section-rule"));
      results.appendChild(head);
      for (const a of list) {
        const sec = el("section", "mres mres-archived");
        const h = meetingHead(a, tokens);
        sec.appendChild(h);
        if (a.subject) sec.appendChild(marked("p", "mres-sub", "announced: " + a.subject, tokens));
        results.appendChild(sec);
      }
    }

    function renderTopics(st, shown, tokens) {
      if (st.sort === "score") {
        const ul = el("ul", "mtopics mtopics-flat");
        for (const h of shown) {
          const li = topicNode(h, tokens, labels);
          const meta = el("div", "mtopic-meta", h.meeting.date_label + " · " + h.meeting.title);
          li.insertBefore(meta, li.firstChild);
          ul.appendChild(li);
        }
        results.appendChild(ul);
        return;
      }
      let group = null, current = null;
      for (const h of shown) {
        if (h.meeting !== current) {
          current = h.meeting;
          const sec = el("section", "mres");
          sec.appendChild(meetingHead(h.meeting));
          group = el("ul", "mtopics");
          sec.appendChild(group);
          results.appendChild(sec);
        }
        group.appendChild(topicNode(h, tokens, labels));
      }
    }

    write(parseHash(location.hash));
    run(false);
    let timer = null;
    q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => run(true), 120); });
    for (const c of [spec, year, res, sort]) c.addEventListener("change", () => run(true));
    form.addEventListener("submit", (e) => { e.preventDefault(); run(true); });
    window.addEventListener("hashchange", () => { write(parseHash(location.hash)); run(false); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && document.activeElement !== q && !/input|select|textarea/i.test(document.activeElement.tagName)) {
        e.preventDefault();
        q.focus();
      }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})(typeof window !== "undefined" ? window : globalThis);
