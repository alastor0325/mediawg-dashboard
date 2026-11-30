"""Runs the Minutes page's search logic tests (static/minutes-search.js) under
Node's built-in test runner. Skipped where Node isn't installed."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS_TESTS = Path(__file__).parent / "js" / "minutes_search.test.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_minutes_search_js():
    result = subprocess.run(
        ["node", "--test", str(JS_TESTS)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
