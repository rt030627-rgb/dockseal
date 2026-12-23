from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_source_tree_has_no_silent_exception_handlers() -> None:
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_no_silent_except.py"), str(ROOT / "src")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
