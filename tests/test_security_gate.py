from __future__ import annotations

import json
from pathlib import Path

import pytest

from dockseal.cli import main
from dockseal.security import ConfigurationError, SecurityDeniedError, authorize_target


def test_unlisted_target_is_denied() -> None:
    allowlist = {"allowlist_id": "academic-safe-targets-v1", "targets": []}
    with pytest.raises(SecurityDeniedError):
        authorize_target("UNLISTED_TARGET", allowlist)


def test_restricted_keyword_is_denied_even_if_listed() -> None:
    allowlist = {
        "allowlist_id": "academic-safe-targets-v1",
        "targets": [{"target_id": "toxin_target"}],
    }
    with pytest.raises(SecurityDeniedError):
        authorize_target("toxin_target", allowlist)


def test_registered_safe_benchmark_is_allowed() -> None:
    allowlist = {
        "allowlist_id": "academic-safe-targets-v1",
        "targets": [{"target_id": "SAFE_BENCHMARK"}],
    }
    result = authorize_target("safe_benchmark", allowlist)
    assert result["target_id"] == "SAFE_BENCHMARK"


def test_cli_returns_security_denied_for_unlisted_target(tmp_path: Path) -> None:
    config = tmp_path / "unlisted.yaml"
    config.write_text("target_id: UNLISTED_TARGET\n", encoding="utf-8")
    assert main(["run", "--config", str(config)]) == 10


def test_cli_rejects_arbitrary_pdb_path_flag() -> None:
    with pytest.raises(SystemExit) as error:
        main(["run", "--config", "config.yaml", "--pdb", "/tmp/structure.pdb"])
    assert error.value.code == 11


def test_malformed_allowlist_is_configuration_error(tmp_path: Path) -> None:
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(json.dumps({"targets": "not-an-array"}), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        authorize_target("SAFE_BENCHMARK", allowlist)
