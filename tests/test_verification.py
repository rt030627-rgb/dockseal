from __future__ import annotations

import json
from pathlib import Path

import pytest

from dockseal.manifest import build_manifest
from dockseal.verification import RunVerificationError, sha256_file, verify_run_artifacts


def make_run(path: Path) -> None:
    (path / "ligand_result.jsonl").write_text('{"ligand_id":"A"}\n', encoding="utf-8")
    (path / "errors.jsonl").write_text("", encoding="utf-8")
    (path / "benchmark_report.json").write_text("{}\n", encoding="utf-8")
    manifest = build_manifest(
        run_id="test",
        target_id="test",
        allowlist_id="test",
        counts={
            "input_ligands": 1,
            "prep_succeeded": 1,
            "prep_failed": 0,
            "dock_succeeded": 1,
            "dock_failed": 0,
        },
    )
    manifest["artifact_sha256"] = {
        name: sha256_file(path / name)
        for name in ("ligand_result.jsonl", "errors.jsonl", "benchmark_report.json")
    }
    (path / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_accepts_complete_consistent_run(tmp_path: Path) -> None:
    make_run(tmp_path)
    assert verify_run_artifacts(tmp_path)["counts"]["dock_succeeded"] == 1


def test_verify_rejects_tampered_output(tmp_path: Path) -> None:
    make_run(tmp_path)
    (tmp_path / "ligand_result.jsonl").write_text('{"ligand_id":"B"}\n', encoding="utf-8")
    with pytest.raises(RunVerificationError, match="hash mismatch"):
        verify_run_artifacts(tmp_path)


def test_verify_rejects_unbalanced_counts(tmp_path: Path) -> None:
    make_run(tmp_path)
    path = tmp_path / "run_manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["counts"]["dock_failed"] = 2
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(RunVerificationError, match="counts do not balance"):
        verify_run_artifacts(tmp_path)


def test_verify_checks_declared_stage6_execution_artifact(tmp_path: Path) -> None:
    make_run(tmp_path)
    execution_path = tmp_path / "stage6_execution.json"
    execution_path.write_text('{"cache_hits": 10}\n', encoding="utf-8")
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifact_sha256"]["stage6_execution.json"] = sha256_file(execution_path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    verify_run_artifacts(tmp_path)

    execution_path.write_text('{"cache_hits": 9}\n', encoding="utf-8")
    with pytest.raises(RunVerificationError, match="hash mismatch"):
        verify_run_artifacts(tmp_path)


def test_verify_rejects_unsafe_declared_artifact_path(tmp_path: Path) -> None:
    make_run(tmp_path)
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifact_sha256"]["../outside.json"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(RunVerificationError, match="safe run-directory filenames"):
        verify_run_artifacts(tmp_path)
