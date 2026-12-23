from __future__ import annotations

from pathlib import Path

import pytest

from dockseal.environment import verify_locked_environment
from dockseal.manifest import EnvironmentMismatchError


def test_current_active_environment_is_locked() -> None:
    root = Path(__file__).resolve().parents[1]
    installed = verify_locked_environment(root)
    assert installed["vina"] == "1.2.7"
    assert installed["gemmi"] == "0.7.5"
    assert installed["scipy"] == "1.17.1"


def test_mismatched_locked_runtime_version_fails(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "test"\nversion = "0.0.1"\ndependencies = ["vina==1.2.7"]\n',
        encoding="utf-8",
    )
    (tmp_path / "uv.lock").write_text(
        'version = 1\n[[package]]\nname = "vina"\nversion = "1.2.6"\n', encoding="utf-8"
    )
    with pytest.raises(EnvironmentMismatchError, match="vina"):
        verify_locked_environment(tmp_path)
