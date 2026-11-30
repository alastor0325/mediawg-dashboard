"""Runs the pages' browser-side search logic tests (tests/unit/js/*.test.js,
for static/minutes-search.js and static/spectext-search.js) under Node's
built-in test runner. Skipped where Node isn't installed."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS_TESTS = sorted((Path(__file__).parent / "js").glob("*.test.js"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("test_file", JS_TESTS, ids=lambda p: p.name)
def test_js(test_file):
    result = subprocess.run(
        ["node", "--test", str(test_file)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
