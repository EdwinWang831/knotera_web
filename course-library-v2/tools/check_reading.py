"""Deterministic release gate: reproduce historical reading failures without model keys."""
import subprocess
import sys
from pathlib import Path

APP=Path(__file__).resolve().parents[1]
CASES=['book_harness','harness_regression','harness_retrieval','harness_review',
       'readable_selection','unreadable_selection','ask_stream','failed_and_completed_tasks',
       'cancel_running_task','question_trash','translation','discovery_materials','layout','qwen_answer_json_contract']
SUITES = [
    "test_beta_isolation.py", "test_beta_gateway.py", "test_accounts.py",
    "test_account_session.py", "test_knots.py", "test_demo.py",
    "test_question_follow.py", "test_ink.py", "test_link_engine.py",
    "test_link_index_store.py", "test_routing.py",
]

if __name__ == "__main__":
    subprocess.run(["node", "tools/knotera/ink-geometry-check.mjs"], cwd=APP, check=True)
    pytest = [sys.executable, "-m", "pytest", "-q"]
    subprocess.run([*pytest, "tests/test_classroom.py", "-k", " or ".join(CASES)], cwd=APP, check=True)
    subprocess.run([*pytest, *(f"tests/{name}" for name in SUITES)], cwd=APP, check=True)
