"""Run the real account-page JavaScript against controlled connection failures."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_account_page_keeps_login_during_transient_failures():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is needed for the frontend session regression')
    app = Path(__file__).resolve().parents[1]
    result = subprocess.run([node, str(app / 'tools/check_account_session.cjs')],
                            cwd=app, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout
