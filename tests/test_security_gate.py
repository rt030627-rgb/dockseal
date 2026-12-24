from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dockseal.cli import main
from dockseal.security import (
    ALLOWLIST_SCHEMA_VERSION,
    ConfigurationError,
    SecurityDeniedError,
    authorize_target,
    load_allowlist,
    pack_sha256,
)


def _test_entry(target_id: str = "SAFE_BENCHMARK") -> dict[str, Any]:
    entry: dict[str, Any] = {
        "target_id": target_id,
        "pdb_id": "1ABC",
        "chain": "A",
        "protein_chain": "A",
        "box_center": [1.0, 2.0, 3.0],
        "box_size": [20.0, 20.0, 20.0],
        "receptor_sha256": "a" * 64,
        "receptor_pdb_sha256": "b" * 64,
        "receptor_pdbqt_sha256": "a" * 64,
        "dataset_sha256": "c" * 64,
        "dataset_manifest_sha256s": [],
        "description": "Synthetic public benchmark fixture",
    }
    entry["pack_sha256"] = pack_sha256(entry)
    return entry


def _test_allowlist(*targets: dict[str, Any]) -> dict[str, Any]:
    return {
        "allowlist_id": "academic-safe-targets-test-v1",
        "schema_version": ALLOWLIST_SCHEMA_VERSION,
        "targets": list(targets),
    }


def test_unlisted_target_is_denied() -> None:
    with pytest.raises(SecurityDeniedError):
        authorize_target("UNLISTED_TARGET", _test_allowlist())


def test_restricted_keyword_is_denied_even_if_listed() -> None:
    with pytest.raises(SecurityDeniedError):
        authorize_target("toxin_target", _test_allowlist(_test_entry("toxin_target")))


def test_registered_safe_benchmark_is_allowed() -> None:
    result = authorize_target("safe_benchmark", _test_allowlist(_test_entry()))
    assert result["target_id"] == "SAFE_BENCHMARK"
    assert result["allowlist_id"] == "academic-safe-targets-test-v1"
    assert result["pack_sha256"] == pack_sha256(result)


def test_pack_pin_rejects_mutated_pocket_or_receptor() -> None:
    entry = _test_entry()
    entry["box_center"] = [9.0, 2.0, 3.0]
    with pytest.raises(ConfigurationError, match="pack_sha256 mismatch"):
        authorize_target("SAFE_BENCHMARK", _test_allowlist(entry))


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


def test_default_allowlist_comes_from_package_not_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "allowlist.json").write_text('{"allowlist_id":"attacker","targets":[]}', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    data = load_allowlist()
    assert {entry["target_id"] for entry in data["targets"]} == {"TP53", "ESR_antago"}
    assert authorize_target("TP53")["pdb_id"] == "6GGC"


def test_missing_explicit_allowlist_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(SecurityDeniedError, match="missing"):
        authorize_target("TP53", tmp_path / "missing.json")
