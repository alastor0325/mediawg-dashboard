from datetime import datetime, timezone

from mediawg_dashboard.model import SpecMeta
from mediawg_dashboard.render import render_minutes, render_spectext
from mediawg_dashboard.spectext import SpecSource, build_spectext_index

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
META = SpecMeta(shortname="encrypted-media", title="Encrypted Media Extensions",
                repo="w3c/encrypted-media", w3c_shortname="x", aliases=["EME"],
                source="encrypted-media-respec.html")
SRC = SpecSource(shortname="encrypted-media", repo="w3c/encrypted-media",
                 path="encrypted-media-respec.html", branch="main", sha="abcdef1234567",
                 lines=[191], texts=["User agents MUST support the Common Key Systems."])


def _html():
    return render_spectext(build_spectext_index([SRC], [META]), NOW)


def test_spectext_page_marks_its_tab_current():
    assert '<a href="spectext.html" target="_self" aria-current="page">Spec text</a>' in _html()


def test_every_page_has_the_spec_text_tab():
    from mediawg_dashboard.minutes import build_index
    assert 'href="spectext.html"' in render_minutes(build_index([], [META]), [], NOW)


def test_spectext_page_has_input_filter_status_and_loads_data_then_script():
    html = _html()
    for needle in ('id="sq"', 'id="sspec"', 'aria-live="polite"', 'id="sresults"'):
        assert needle in html
    assert '<option value="encrypted-media">EME</option>' in html
    assert html.index('src="spectext-data.js"') < html.index('src="spectext-search.js"')


def test_spectext_page_lists_indexed_sources_at_their_commit():
    html = _html()
    assert "encrypted-media-respec.html" in html
    assert ('href="https://github.com/w3c/encrypted-media/blob/abcdef1234567/'
            'encrypted-media-respec.html" title="abcdef1234567">@abcdef1 ↗</a>') in html


def test_spectext_page_footer_states_method_and_limits():
    footer = _html().split("<footer>")[1]
    assert "<code>[=term=]</code>" in footer and "<code>{{Interface/member}}</code>" in footer
    assert "first 80 words" in footer and "3 or more" in footer
    assert "ignores case, punctuation" in footer


def test_spectext_page_empty_state():
    assert "No spec sources indexed yet." in render_spectext({"specs": []}, NOW)
