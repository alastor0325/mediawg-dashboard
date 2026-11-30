from mediawg_dashboard.model import SpecMeta
from mediawg_dashboard.spectext import (
    RENDER_VERSION,
    SpecSource,
    build_spectext_index,
    render_shorthand,
    strip_markup,
)


def _lines(src, bikeshed=True):
    return strip_markup(src, bikeshed=bikeshed)


# --- shorthand rendering -----------------------------------------------------

def test_render_shorthand_uses_the_last_path_segment():
    assert render_shorthand("map/exists") == "exists"
    assert render_shorthand("MediaCapabilitiesInfo/supported") == "supported"
    assert render_shorthand("MediaKeys") == "MediaKeys"


def test_render_shorthand_prefers_explicit_link_text():
    assert render_shorthand("map/exist|exists") == "exists"


def test_render_shorthand_keeps_method_parens_and_strips_enum_quotes():
    assert render_shorthand("MediaKeySession/generateRequest(initDataType, initData)") == \
        "generateRequest(initDataType, initData)"
    assert render_shorthand('MediaKeySessionType/"temporary"') == '"temporary"'


# --- strip_markup ------------------------------------------------------------

def test_strip_markup_keeps_text_per_source_line():
    src = "<p>\n  The input is a\n  {{MediaDecodingConfiguration}} dictionary.\n</p>\n"
    assert _lines(src) == [(2, "The input is a"), (3, "MediaDecodingConfiguration dictionary.")]


def test_strip_markup_renders_bikeshed_and_respec_shorthands():
    src = (
        "<code>audio</code> MUST [=map/exist=].\n"
        "User agents MUST support the [=Common Key Systems=] and |promise| per [[!RFC2119]].\n"
        "The <{video}> element and ''auto'' value.\n"
    )
    assert _lines(src) == [
        (1, "audio MUST exist."),
        (2, "User agents MUST support the Common Key Systems and promise per [RFC2119]."),
        (3, "The video element and auto value."),
    ]


def test_strip_markup_tag_spanning_lines_stays_on_its_text_lines():
    src = 'For a <dfn\n  id="x">valid\n  MediaConfiguration</dfn>, all MUST hold.\n'
    assert _lines(src) == [(1, "For a"), (2, "valid"), (3, "MediaConfiguration, all MUST hold.")]


def test_strip_markup_block_tags_separate_words():
    assert _lines("<li>one</li><li>two</li>\n") == [(1, "one two")]


def test_strip_markup_inline_tags_do_not_add_spaces():
    assert _lines("a <em>b</em>c <code>d</code>.\n") == [(1, "a bc d.")]


def test_strip_markup_unescapes_entities():
    assert _lines("a &lt;b&gt; &amp; &quot;c&quot; &#x2014; d\n") == [(1, 'a <b> & "c" — d')]


def test_strip_markup_skips_comments_scripts_styles_and_metadata():
    src = (
        "<pre class='metadata'>\nTitle: X\nShortname: x\n</pre>\n"
        "<script>var respecConfig = {a: 1};</script>\n"
        "<style>p { color: red }</style>\n"
        "<!-- a comment\nover lines -->\n"
        "Kept text.\n"
    )
    assert _lines(src) == [(9, "Kept text.")]


def test_strip_markup_keeps_idl_blocks():
    src = "<pre class=idl>\ninterface MediaKeys {\n};\n</pre>\n"
    assert _lines(src) == [(2, "interface MediaKeys {"), (3, "};")]


def test_strip_markup_counts_lines_across_skipped_blocks():
    src = "<!--\n\n\n-->\nafter\n"
    assert _lines(src) == [(5, "after")]


# --- links + index -----------------------------------------------------------

def _source():
    return SpecSource(shortname="encrypted-media", repo="w3c/encrypted-media",
                      path="encrypted-media-respec.html", branch="main", sha="abc123",
                      lines=[191, 192], texts=["User agents MUST support", "the Common Key Systems."])


def test_build_spectext_index_ships_lines_texts_and_location():
    meta = SpecMeta(shortname="encrypted-media", title="Encrypted Media Extensions",
                    repo="w3c/encrypted-media", w3c_shortname="x", aliases=["EME"])
    spec = build_spectext_index([_source()], [meta])["specs"][0]
    assert spec == {
        "shortname": "encrypted-media", "label": "EME", "title": "Encrypted Media Extensions",
        "repo": "w3c/encrypted-media", "branch": "main", "sha": "abc123",
        "path": "encrypted-media-respec.html",
        "lines": [191, 192], "texts": ["User agents MUST support", "the Common Key Systems."],
    }


def test_build_spectext_index_skips_specs_without_a_source():
    meta = SpecMeta(shortname="other", title="Other", repo="w3c/other", w3c_shortname="o")
    assert build_spectext_index([_source()], [meta])["specs"] == []


def test_strip_markup_renders_abstract_op_links():
    assert _lines("running [$check MIME type support$] with it\n") == [(1, "running check MIME type support with it")]


def test_strip_markup_renders_markdown_code_and_drops_list_markers():
    src = '    1. If {{AudioDecoder/[[state]]}} is not `"configured"`, throw.\n    * a bullet\n'
    assert _lines(src) == [(1, 'If [[state]] is not "configured", throw.'), (2, "a bullet")]


def test_strip_markup_renders_typed_and_multiword_variables():
    src = "Let |HTMLMediaElement textTracks list:TextTrackList| equal |x|.\n"
    assert _lines(src) == [(1, "Let HTMLMediaElement textTracks list equal x.")]


def test_strip_markup_pipes_in_prose_are_not_variables():
    assert _lines("a | b and c || d\n") == [(1, "a | b and c || d")]


def test_strip_markup_internal_slots_with_spaces_are_not_references():
    src = "<dfn>[[codec implementation]]</dfn> per [[HTML]] and [[!webrtc]].\n"
    assert _lines(src) == [(1, "[[codec implementation]] per [HTML] and [webrtc].")]


def test_strip_markup_drops_definition_list_markers():
    src = ": [[codec implementation]]\n:: Underlying decoder implementation. See\n    [=[[codec implementation]]=].\n"
    assert _lines(src) == [
        (1, "[[codec implementation]]"),
        (2, "Underlying decoder implementation. See"),
        (3, "[[codec implementation]]."),
    ]


def test_bikeshed_is_detected_from_the_metadata_block():
    bs = "<pre class='metadata'>\nTitle: X\n</pre>\n1. Let `x` be ''auto''.\n"
    assert strip_markup(bs) == [(4, "Let x be auto.")]


def test_respec_html_keeps_markdown_like_text_literal():
    src = "<p>\n- a dash that wraps, `ticks` and ''quotes'' stay\n1. as does this\n</p>\n"
    assert strip_markup(src) == [
        (2, "- a dash that wraps, `ticks` and ''quotes'' stay"),
        (3, "1. as does this"),
    ]


def test_respec_html_still_renders_shared_shorthands():
    assert strip_markup("<p>[=CDM=] and {{MediaKeys}} with |promise|</p>\n") == [
        (1, "CDM and MediaKeys with promise")
    ]


def test_render_version_is_a_hash_of_the_renderer():
    assert isinstance(RENDER_VERSION, str) and len(RENDER_VERSION) == 12
