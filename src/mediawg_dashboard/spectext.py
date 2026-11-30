"""Spec text search: map rendered spec text back to its source lines.

Text copied from a rendered spec rarely matches the source, because the source
wraps it in markup: HTML tags (``<dfn>``, ``<a>``, ``<code>``) and the
Bikeshed/ReSpec shorthands (``[=term=]``, ``{{MediaKeys}}``, ``|var|``,
``[[!REF]]``). ``strip_markup`` renders each source line to the plain text a
reader sees, keeping the source line number, so the browser can find pasted
text and link to the exact lines (source, blame, history) at a pinned commit.

Pure functions only; ``fetch/spectext.py`` does the I/O.
"""

from __future__ import annotations

import hashlib
import re
from html import unescape
from pathlib import Path

from pydantic import BaseModel, Field

from mediawg_dashboard.model import SpecMeta

# Whole regions a reader never sees: comments, scripts, styles, and Bikeshed's
# data blocks (metadata, anchors, link defaults, biblio).
_SKIP = (
    r"<!--.*?-->"
    r"|<script\b.*?</script\s*>"
    r"|<style\b.*?</style\s*>"
    r"|<pre\s+class\s*=\s*['\"]?(?:metadata|anchors|link-defaults|biblio|ignored-specs)\b[^>]*>.*?</pre\s*>"
)
_TOKEN = re.compile(
    rf"(?P<skip>{_SKIP})"
    r"|(?P<elem><\{(?P<elem_t>[^}\n]+?)\}>)"  # <{video}>
    r"|(?P<tag></?(?P<tag_n>[a-zA-Z][\w-]*)\b[^>]*>)"
    r"|(?P<dfn>\[=(?P<dfn_t>(?:\[\[[^\]\n]*\]\]|[^=\]\n])+?)=\])"  # [=term=], [=[[slot]]=]
    r"|(?P<op>\[\$(?P<op_t>[^$\]\n]+?)\$\])"  # [$abstract op$]
    r"|(?P<idl>\{\{(?P<idl_t>[^}\n]+?)\}\})"  # {{Interface/member}}
    r"|(?P<ref>\[\[!?(?P<ref_t>[^\]\s]+?)\]\])"  # [[!RFC2119]]; ids have no spaces
    r"|(?P<var>\|(?P<var_t>[A-Za-z](?:[\w -]*\w)?)(?::[\w.-]+)?\|)"  # |promise|, |list:Type|
    r"|(?P<md>`(?P<md_t>[^`\n]+)`)"  # markdown `code`
    r"|(?P<css>''(?P<css_t>[^'\n]+?)'')"  # ''auto''
    r"|(?P<ent>&(?:[a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);)",
    re.S | re.I,
)
# Identifies the renderer: a hash of this module's source, so any change to
# the rules re-renders cached sources even when a spec's commit hasn't moved.
RENDER_VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]

# Markdown list markers at the start of a source line ("1. ", "* ", and
# Bikeshed's definition lists ": term" / ":: definition"): the rendered list
# draws them, but they aren't part of the copied text.
_LIST_MARKER = re.compile(r"^(?:\d+\.|[*+-]|::?)\s+")
# Bikeshed sources start with a metadata block; ReSpec sources are plain HTML.
_BIKESHED = re.compile(r"<pre\s+class\s*=\s*['\"]?metadata\b", re.I)
# Syntax only Bikeshed has (markdown and its extra link forms). In a ReSpec
# file these characters are literal text.
_BIKESHED_ONLY = {"elem", "op", "md", "css"}
# Tags that start a new block: rendered as a break, so words don't run together.
_BLOCK_TAGS = {
    "p", "div", "li", "ul", "ol", "dl", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6",
    "section", "table", "thead", "tbody", "tr", "td", "th", "br", "hr", "pre",
    "blockquote", "aside", "figure", "figcaption", "details", "summary", "header",
    "footer", "nav", "main", "caption",
}


class SpecSource(BaseModel):
    """One spec's source file at a commit, rendered to plain text per line."""

    shortname: str
    repo: str
    path: str
    branch: str
    sha: str
    render_version: str = ""  # RENDER_VERSION the texts were rendered with
    lines: list[int] = Field(default_factory=list)  # 1-based source line of each text
    texts: list[str] = Field(default_factory=list)  # that line's rendered text


def render_shorthand(target: str) -> str:
    """The text Bikeshed/ReSpec shows for a [=…=] or {{…}} link target:
    explicit link text after "|", else the last "/" segment (method
    arguments are kept: "Session/generateRequest(a, b)" -> "generateRequest(a, b)")."""
    if "|" in target:
        return target.rsplit("|", 1)[1].strip()
    head, paren, args = target.partition("(")
    return head.rsplit("/", 1)[-1].strip() + paren + args


_RENDER = {
    "skip": lambda m: "",
    "tag": lambda m: " " if m.group("tag_n").lower() in _BLOCK_TAGS else "",
    "dfn": lambda m: render_shorthand(m.group("dfn_t")),
    "op": lambda m: render_shorthand(m.group("op_t")),
    "idl": lambda m: render_shorthand(m.group("idl_t")),
    "ref": lambda m: f"[{m.group('ref_t')}]",
    "elem": lambda m: m.group("elem_t"),
    "var": lambda m: m.group("var_t"),
    "md": lambda m: m.group("md_t"),
    "css": lambda m: m.group("css_t"),
    "ent": lambda m: unescape(m.group(0)),
}


def strip_markup(source: str, bikeshed: bool | None = None) -> list[tuple[int, str]]:
    """[(source line, rendered text)] for every line that renders any text.
    ``bikeshed`` (detected from the metadata block when None) turns on the
    markdown and Bikeshed-only shorthands."""
    if bikeshed is None:
        bikeshed = bool(_BIKESHED.search(source))
    out: dict[int, list[str]] = {}
    line = 1

    def emit(text: str) -> None:
        nonlocal line
        for i, part in enumerate(text.split("\n")):
            if i:
                line += 1
            if part:
                out.setdefault(line, []).append(part)

    pos = 0
    for m in _TOKEN.finditer(source):
        emit(source[pos:m.start()])
        pos = m.end()
        kind = m.lastgroup  # the outer group: each kind's sub-group closes first
        if kind in _BIKESHED_ONLY and not bikeshed:
            emit(m.group(0))  # literal text in a ReSpec file
            continue
        text = _RENDER[kind](m)
        if text:
            out.setdefault(line, []).append(text)
        line += m.group(0).count("\n")  # newlines inside a tag/skip block render nothing
    emit(source[pos:])

    rendered = []
    for n in sorted(out):
        text = " ".join("".join(out[n]).split())
        if bikeshed:
            text = _LIST_MARKER.sub("", text)
        if text:
            rendered.append((n, text))
    return rendered


def build_spectext_index(sources: list[SpecSource], metas: list[SpecMeta]) -> dict:
    """The payload spectext-search.js reads: per spec (config order), its
    rendered lines and where they live (repo, branch, commit, path); the browser
    builds the GitHub links from those."""
    by_name = {s.shortname: s for s in sources}
    return {"specs": [
        {
            "shortname": meta.shortname, "label": meta.label, "title": meta.title,
            "repo": src.repo, "branch": src.branch, "sha": src.sha, "path": src.path,
            "lines": src.lines, "texts": src.texts,
        }
        for meta in metas if (src := by_name.get(meta.shortname))
    ]}
