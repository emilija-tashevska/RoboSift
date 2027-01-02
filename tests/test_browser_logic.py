"""Run the JavaScript tests for the browser code with the rest of the suite."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
@pytest.mark.parametrize("name", ["filters", "player", "reviews", "collections", "sensors"])
def test_browser_logic(name):
    script = Path(__file__).with_name(f"{name}.test.js")
    result = subprocess.run(["node", "--test", str(script)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
