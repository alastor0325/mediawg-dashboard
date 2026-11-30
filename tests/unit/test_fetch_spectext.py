import httpx

from mediawg_dashboard.fetch.spectext import (
    fetch_head_sha,
    fetch_raw,
    load_spectext_cache,
    refresh_spec_sources,
    save_spectext_cache,
)
from mediawg_dashboard.model import SpecMeta
from mediawg_dashboard.spectext import RENDER_VERSION, SpecSource


def _meta(shortname="eme", source="index.bs", branch="main"):
    return SpecMeta(shortname=shortname, title=shortname.upper(), repo=f"w3c/{shortname}",
                    w3c_shortname=shortname, source=source, source_branch=branch)


def _src(sha="s1", texts=("old",), version=RENDER_VERSION):
    return SpecSource(shortname="eme", repo="w3c/eme", path="index.bs", branch="main",
                      sha=sha, render_version=version, lines=[1], texts=list(texts))


def test_refresh_fetches_and_strips_a_new_source():
    calls = []
    sources = refresh_spec_sources(
        [_meta()], {},
        get_sha=lambda repo, branch: "s2",
        get_raw=lambda repo, sha, path: calls.append((repo, sha, path)) or "<p>\n[=Key System=] text\n</p>\n",
    )
    assert calls == [("w3c/eme", "s2", "index.bs")]
    assert sources["eme"].sha == "s2"
    assert (sources["eme"].lines, sources["eme"].texts) == ([2], ["Key System text"])


def test_refresh_reuses_cached_text_when_the_commit_is_unchanged():
    def no_raw(*a):
        raise AssertionError("raw file must not be fetched")

    sources = refresh_spec_sources([_meta()], {"eme": _src("s1")},
                                   get_sha=lambda r, b: "s1", get_raw=no_raw)
    assert sources["eme"].texts == ["old"]


def test_refresh_rerenders_when_the_renderer_changed_even_on_the_same_commit():
    sources = refresh_spec_sources([_meta()], {"eme": _src("s1", version="old-renderer")},
                                   get_sha=lambda r, b: "s1", get_raw=lambda *a: "fresh\n")
    assert sources["eme"].texts == ["fresh"] and sources["eme"].render_version == RENDER_VERSION


def test_refresh_refetches_when_the_source_path_changes():
    sources = refresh_spec_sources([_meta(source="index.html")], {"eme": _src("s1")},
                                   get_sha=lambda r, b: "s1", get_raw=lambda *a: "new\n")
    assert sources["eme"].path == "index.html" and sources["eme"].texts == ["new"]


def test_refresh_keeps_the_cached_copy_when_github_fails():
    def boom(*a):
        raise httpx.ConnectError("down")

    sources = refresh_spec_sources([_meta()], {"eme": _src("s1")}, get_sha=boom, get_raw=boom)
    assert sources["eme"].texts == ["old"]


def test_refresh_omits_a_spec_that_fails_with_no_cache():
    def boom(*a):
        raise httpx.ConnectError("down")

    assert refresh_spec_sources([_meta()], {}, get_sha=boom, get_raw=boom) == {}


def test_refresh_skips_specs_without_a_source():
    sources = refresh_spec_sources([_meta(source=None)], {}, get_sha=lambda *a: "x",
                                   get_raw=lambda *a: "x")
    assert sources == {}


def test_cache_round_trip_and_bad_file(tmp_path):
    path = tmp_path / "c.json"
    save_spectext_cache(path, {"eme": _src()})
    assert load_spectext_cache(path) == {"eme": _src()}
    path.write_text("{bad")
    assert load_spectext_cache(path) == {}
    assert load_spectext_cache(tmp_path / "none.json") == {}


def test_fetch_head_sha_and_raw_use_the_github_endpoints():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if "api.github.com" in req.url.host:
            return httpx.Response(200, json={"sha": "abc"})
        return httpx.Response(200, text="raw body")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_head_sha(client, "w3c/eme", "main") == "abc"
        assert fetch_raw(client, "w3c/eme", "abc", "index.bs") == "raw body"
    assert seen == [
        "https://api.github.com/repos/w3c/eme/commits/main",
        "https://raw.githubusercontent.com/w3c/eme/abc/index.bs",
    ]
