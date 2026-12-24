from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from dockseal.manifest import build_manifest, canonical_manifest_bytes
from dockseal.verification import RunVerificationError, sha256_file, verify_run_artifacts


def write_manifest(path: Path, manifest: dict[str, object]) -> None:
    raw = canonical_manifest_bytes(manifest)
    (path / "run_manifest.json").write_bytes(raw)
    (path / "run_manifest.sha256").write_bytes(hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")


def make_run(path: Path, *, legacy: bool = False) -> None:
    path.mkdir(parents=True, exist_ok=True)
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
    if legacy:
        manifest["determinism"].pop("manifest_self_digest")
        (path / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    else:
        write_manifest(path, manifest)


def test_verify_accepts_complete_consistent_run(tmp_path: Path) -> None:
    make_run(tmp_path)
    assert verify_run_artifacts(tmp_path)["counts"]["dock_succeeded"] == 1


def test_verify_rejects_tampered_output(tmp_path: Path) -> None:
    make_run(tmp_path)
    (tmp_path / "ligand_result.jsonl").write_text('{"ligand_id":"B"}\n', encoding="utf-8")
    with pytest.raises(RunVerificationError, match="Artifact hash mismatch"):
        verify_run_artifacts(tmp_path)


def test_manifest_self_digest_is_checked_before_artifact_hashes(tmp_path: Path) -> None:
    make_run(tmp_path)
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["counts"]["input_ligands"] = 2
    write_manifest(tmp_path, manifest)
    (tmp_path / "ligand_result.jsonl").write_text("tampered\n", encoding="utf-8")
    sidecar_path = tmp_path / "run_manifest.sha256"
    sidecar_path.write_text("0" * 64 + "\n", encoding="ascii")
    with pytest.raises(RunVerificationError, match="Manifest self-digest mismatch"):
        verify_run_artifacts(tmp_path)


def test_legacy_without_sidecar_warns_and_remains_read_only(tmp_path: Path) -> None:
    make_run(tmp_path, legacy=True)
    before = (tmp_path / "run_manifest.json").read_bytes()
    with pytest.warns(RuntimeWarning, match="legacy run without manifest self-digest"):
        assert verify_run_artifacts(tmp_path)["run_id"] == "test"
    assert (tmp_path / "run_manifest.json").read_bytes() == before
    assert not (tmp_path / "run_manifest.sha256").exists()


def test_h0_manifest_requires_self_digest_sidecar(tmp_path: Path) -> None:
    make_run(tmp_path)
    (tmp_path / "run_manifest.sha256").unlink()
    with pytest.raises(RunVerificationError, match="H0 manifest is missing its self-digest"):
        verify_run_artifacts(tmp_path)


def test_self_digest_requires_canonical_manifest_bytes(tmp_path: Path) -> None:
    make_run(tmp_path)
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    manifest_path.write_bytes(raw)
    (tmp_path / "run_manifest.sha256").write_bytes(hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")
    with pytest.raises(RunVerificationError, match="not canonical"):
        verify_run_artifacts(tmp_path)


def test_verify_rejects_unbalanced_counts(tmp_path: Path) -> None:
    make_run(tmp_path)
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["counts"]["dock_failed"] = 2
    write_manifest(tmp_path, manifest)
    with pytest.raises(RunVerificationError, match="counts do not balance"):
        verify_run_artifacts(tmp_path)


def test_verify_checks_declared_stage6_execution_artifact(tmp_path: Path) -> None:
    make_run(tmp_path)
    execution_path = tmp_path / "stage6_execution.json"
    execution_path.write_text('{"cache_hits":10}\n', encoding="utf-8")
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifact_sha256"]["stage6_execution.json"] = sha256_file(execution_path)
    write_manifest(tmp_path, manifest)
    verify_run_artifacts(tmp_path)

    execution_path.write_text('{"cache_hits":9}\n', encoding="utf-8")
    with pytest.raises(RunVerificationError, match="Artifact hash mismatch"):
        verify_run_artifacts(tmp_path)


def test_verify_rejects_unsafe_declared_artifact_path(tmp_path: Path) -> None:
    make_run(tmp_path)
    manifest_path = tmp_path / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["artifact_sha256"]["../outside.json"] = "0" * 64
    write_manifest(tmp_path, manifest)
    with pytest.raises(RunVerificationError, match="safe run-directory filenames"):
        verify_run_artifacts(tmp_path)
