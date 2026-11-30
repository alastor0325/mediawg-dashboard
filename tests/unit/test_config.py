from pathlib import Path

from mediawg_dashboard.config import load_specs

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config" / "specs.yaml"

SAMPLE_YAML = """
specs:
  - shortname: webcodecs
    title: WebCodecs
    repo: w3c/webcodecs
    tr: https://www.w3.org/TR/webcodecs/
    charter_target: CR Q1 2026
    bcd_path: api.VideoDecoder
  - shortname: autoplay
    title: Autoplay Policy Detection
    repo: w3c/autoplay
    w3c_shortname: autoplay-detection
    tr: https://www.w3.org/TR/autoplay-detection/
"""


def test_load_specs_returns_list_of_meta(tmp_path):
    cfg = tmp_path / "specs.yaml"
    cfg.write_text(SAMPLE_YAML)
    specs = load_specs(cfg)
    assert len(specs) == 2
    assert specs[0].shortname == "webcodecs"
    assert specs[1].w3c_shortname == "autoplay-detection"


def test_load_specs_w3c_shortname_defaults_to_shortname(tmp_path):
    cfg = tmp_path / "specs.yaml"
    cfg.write_text(SAMPLE_YAML)
    specs = load_specs(cfg)
    assert specs[0].w3c_shortname == "webcodecs"


def test_repo_specs_yaml_parses():
    # Regression: the shipped config must load (a stray line once broke refresh).
    specs = load_specs(REPO_CONFIG)
    assert len(specs) == 9
    assert all(s.shortname and s.repo for s in specs)


def test_load_specs_parses_charter_and_bcd(tmp_path):
    cfg = tmp_path / "specs.yaml"
    cfg.write_text(SAMPLE_YAML)
    specs = load_specs(cfg)
    assert specs[0].charter_target == "CR Q1 2026"
    assert specs[0].bcd_path == "api.VideoDecoder"
    # Absent fields default to None.
    assert specs[1].charter_target is None
    assert specs[1].bcd_path is None


def test_load_specs_reads_aliases_and_defaults_to_empty(tmp_path):
    p = tmp_path / "specs.yaml"
    p.write_text(
        "specs:\n"
        "  - {shortname: a, title: A, repo: w3c/a, aliases: [X, Y]}\n"
        "  - {shortname: b, title: B, repo: w3c/b}\n"
    )
    a, b = load_specs(p)
    assert a.aliases == ["X", "Y"] and b.aliases == []


def test_load_specs_reads_source_and_defaults_branch_to_main(tmp_path):
    p = tmp_path / "specs.yaml"
    p.write_text(
        "specs:\n"
        "  - {shortname: a, title: A, repo: w3c/a, source: index.bs}\n"
        "  - {shortname: b, title: B, repo: w3c/b, source: index.html, source_branch: gh-pages}\n"
        "  - {shortname: c, title: C, repo: w3c/c}\n"
    )
    a, b, c = load_specs(p)
    assert (a.source, a.source_branch) == ("index.bs", "main")
    assert (b.source, b.source_branch) == ("index.html", "gh-pages")
    assert c.source is None


def test_every_configured_spec_has_a_source():
    assert all(m.source for m in load_specs(REPO_CONFIG))
