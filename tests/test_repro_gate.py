from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from dockseal.cli import main
from dockseal.generation import create_generation_directory, publish_generation
from dockseal.manifest import MANIFEST_SIDECAR, build_manifest, canonical_manifest_bytes
from dockseal.repro import ReproducibilityError, compare_runs
from dockseal.verification import sha256_file

CONTAINER_DIGEST = "sha256:" + "a" * 64


def rows(count: int = 200, *, score_shift: float = 0.0, first_score: float | None = None) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    active_count = count // 10
    for index in range(count):
        active = index < active_count
        score = (-12.0 + index * 0.001) if active else (-9.0 + index * 0.001)
        if index == 0 and first_score is not None:
            score = first_score
        result.append(
            {
                "ligand_id": f"ligand-{index:04d}",
                "input_smiles": "CCO",
                "active": active,
                "record_status": "OK",
                "failure_reason": None,
                "docking": {"best_affinity_kcal_mol": score + score_shift, "runtime_sec": 1.0},
            }
        )
    return result


def make_run(
    path: Path,
    run_rows: list[dict[str, Any]],
    *,
    arch: str = "x86_64",
    container_digest: str = CONTAINER_DIGEST,
    pose_text: str = "stable pose",
    active_generation: bool = False,
) -> None:
    path.mkdir(parents=True, exist_ok=True)
    run_path = create_generation_directory(path) if active_generation else path
    environment = {
        "platform": "linux",
        "arch": arch,
        "platform_arch": "linux/amd64" if arch == "x86_64" else "linux/arm64",
        "container_image_digest": container_digest,
        "python_version": "3.11.16",
        "installed_versions": {"vina": "1.2.7", "rdkit": "2026.9.3"},
    }
    (run_path / "ligand_result.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in run_rows), encoding="utf-8"
    )
    (run_path / "errors.jsonl").write_text("", encoding="utf-8")
    (run_path / "benchmark_report.json").write_text('{"ef1":{"value":1.0}}\n', encoding="utf-8")
    pose_dir = run_path / "poses"
    pose_dir.mkdir(exist_ok=True)
    (pose_dir / "ligand_00001.sdf").write_text(pose_text, encoding="utf-8")
    (pose_dir / "ligand_00001.pdbqt").write_text("stable pdbqt", encoding="utf-8")
    manifest = build_manifest(
        run_id="test-run",
        target_id="TP53",
        allowlist_id="academic-safe-targets-v1",
        input_hashes={"ligands_sha256": "same-ligand-digest", "dataset_manifest_sha256": "same-source-digest"},
        environment=environment,
        determinism={"global_seed": 42, "vina_seed": 42, "vina_cpu_per_worker": 1, "vina_exhaustiveness": 8, "vina_num_modes": 9, "score_rounding_decimals": 2, "ef1_cutoff_rule": "floor"},
        counts={"input_ligands": len(run_rows), "prep_succeeded": len(run_rows), "prep_failed": 0, "dock_succeeded": len(run_rows), "dock_failed": 0},
    )
    manifest["artifact_sha256"] = {
        name: sha256_file(run_path / name)
        for name in ("ligand_result.jsonl", "errors.jsonl", "benchmark_report.json")
    }
    manifest_bytes = canonical_manifest_bytes(manifest)
    (run_path / "run_manifest.json").write_bytes(manifest_bytes)
    (run_path / MANIFEST_SIDECAR).write_bytes(hashlib.sha256(manifest_bytes).hexdigest().encode("ascii") + b"\n")
    if active_generation:
        (run_path / "stage6_execution.json").write_text("{}\n", encoding="utf-8")
        (run_path / "results.sqlite").write_bytes(b"test database")
        publish_generation(path, run_path)


def test_same_environment_ignores_wall_clock_runtime_only(tmp_path: Path) -> None:
    reference = rows()
    candidate = rows()
    candidate[0]["docking"]["runtime_sec"] = 9.0
    make_run(tmp_path / "ref", reference)
    make_run(tmp_path / "cand", candidate)

    result = compare_runs(tmp_path / "ref", tmp_path / "cand")

    assert result["passed"] is True
    assert result["mode"] == "same_environment"
    assert result["comparison"]["normalized_results_byte_match"] is True
    assert result["comparison"]["pose_file_hashes_match"] is True


def test_same_environment_fails_if_score_changes(tmp_path: Path) -> None:
    reference = rows()
    candidate = rows(score_shift=0.001)
    make_run(tmp_path / "ref", reference)
    make_run(tmp_path / "cand", candidate)

    result = compare_runs(tmp_path / "ref", tmp_path / "cand")

    assert result["passed"] is False
    assert result["comparison"]["normalized_results_byte_match"] is False


def test_cross_architecture_accepts_all_values_inside_thresholds(tmp_path: Path) -> None:
    make_run(tmp_path / "ref", rows(), arch="x86_64")
    make_run(tmp_path / "cand", rows(score_shift=0.005), arch="aarch64")

    result = compare_runs(tmp_path / "ref", tmp_path / "cand")

    assert result["passed"] is True
    assert result["mode"] == "cross_architecture"
    assert result["observed"]["score_fraction_within_tolerance"] == 1.0
    assert result["observed"]["top1_members_changed"] == 0


def test_cross_architecture_reports_failed_score_gate(tmp_path: Path) -> None:
    make_run(tmp_path / "ref", rows(), arch="x86_64")
    make_run(tmp_path / "cand", rows(first_score=-11.0), arch="aarch64")

    result = compare_runs(tmp_path / "ref", tmp_path / "cand")

    assert result["passed"] is False
    assert result["observed"]["max_score_delta_kcal_mol"] > 0.05


def test_cross_architecture_requires_pinned_container_digest(tmp_path: Path) -> None:
    make_run(tmp_path / "ref", rows(), arch="x86_64", container_digest="uncontainerized")
    make_run(tmp_path / "cand", rows(), arch="aarch64", container_digest="uncontainerized")

    with pytest.raises(ReproducibilityError, match="pinned multi-architecture container"):
        compare_runs(tmp_path / "ref", tmp_path / "cand")


def test_cli_verify_repro_returns_success_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_run(tmp_path / "ref", rows())
    make_run(tmp_path / "cand", rows())

    code = main(["verify-repro", "--ref", str(tmp_path / "ref"), "--cand", str(tmp_path / "cand")])

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["passed"] is True


def test_repro_reads_the_active_generation_not_root_artifact_aliases(tmp_path: Path) -> None:
    make_run(tmp_path / "ref", rows(), active_generation=True)
    make_run(tmp_path / "cand", rows(), active_generation=True)

    result = compare_runs(tmp_path / "ref", tmp_path / "cand")

    assert result["passed"] is True
    assert result["comparison"]["pose_file_hashes_match"] is True
