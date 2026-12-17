"""Run the real navigation controller through deterministic event/timer cases."""
from pathlib import Path
import shutil
import subprocess
import pytest


def test_question_follow():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for the frontend navigation regression')
    app = Path(__file__).resolve().parents[1]
    result = subprocess.run([node, str(app / 'tools/check_question_follow.cjs')], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
