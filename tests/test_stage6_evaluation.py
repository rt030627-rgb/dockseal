from __future__ import annotations

import importlib.util
import hashlib
import json
from pathlib import Path

import pytest

from dockseal.generation import create_generation_directory, publish_generation
from dockseal.manifest import MANIFEST_SIDECAR, build_manifest, canonical_manifest_bytes
from dockseal.rerank import (
    LogisticReranker,
    RerankError,
    Standardization,
    completed_records,
    passes_rule_of_five,
    validate_split,
)
from dockseal.verification import sha256_file

_SCRIPT_SPEC = importlib.util.spec_from_file_location("stage6_evaluation", Path(__file__).parents[1] / "scripts" / "stage6_evaluation.py")
assert _SCRIPT_SPEC is not None and _SCRIPT_SPEC.loader is not None
_SCRIPT = importlib.util.module_from_spec(_SCRIPT_SPEC)
_SCRIPT_SPEC.loader.exec_module(_SCRIPT)
active_recall_loss = _SCRIPT.active_recall_loss
ef1 = _SCRIPT.ef1
run = _SCRIPT.run


def row(ligand_id: str, active: bool, *, mw: float = 500.0, logp: float = 5.0, hbd: int = 5, hba: int = 10, pose: bool = True, vina: float = -7.0) -> dict:
    return {
        "ligand_id": ligand_id,
        "active": active,
        "descriptors": {"molecular_weight": mw, "logp": logp, "hbd": hbd, "hba": hba, "heavy_atoms": 20},
        "docking": {
            "best_affinity_kcal_mol": vina,
            "ligand_efficiency_kcal_mol_ha": -0.35,
            "posebusters_passed": pose,
            "pocket_distance_to_center_A": 1.0,
        },
    }


def test_only_cross_target_splits_are_allowed() -> None:
    assert validate_split("TP53", "ESR_antago") == "TP53->ESR_antago"
    assert validate_split("ESR_antago", "TP53") == "ESR_antago->TP53"
    with pytest.raises(RerankError):
        validate_split("TP53", "TP53")
    with pytest.raises(RerankError):
        validate_split("other", "TP53")


def test_standardization_uses_training_rows_only() -> None:
    train = [row("a", True, vina=-8), row("b", False, vina=-6)]
    scaling = Standardization.fit(train)
    model = LogisticReranker.fit(train, steps=20)
    assert scaling.means[0] == pytest.approx(-7.0)
    assert model.standardization.means == scaling.means
    assert model.standardization.means[0] != pytest.approx(100.0)


def test_finite_features_are_required_for_docking_rows() -> None:
    assert len(completed_records([row("ok", True), {"ligand_id": "failed", "active": False}])) == 1
    invalid = row("bad", False)
    invalid["docking"]["best_affinity_kcal_mol"] = float("nan")
    with pytest.raises(RerankError):
        completed_records([invalid])


def test_rule_of_five_boundaries_are_inclusive() -> None:
    assert passes_rule_of_five(row("boundary", True))
    assert not passes_rule_of_five(row("mw", True, mw=500.01))
    assert not passes_rule_of_five(row("logp", True, logp=5.01))
    assert not passes_rule_of_five(row("hbd", True, hbd=6))
    assert not passes_rule_of_five(row("hba", True, hba=11))


def test_recall_loss_and_floor_one_percent_ef1() -> None:
    assert active_recall_loss(4, 3) == pytest.approx(0.25)
    assert active_recall_loss(0, 0) == 0.0
    records = [row(f"l{i}", i == 0, vina=-8 + i) for i in range(101)]
    assert ef1(records, records) == pytest.approx(101 / 1)


def _write_run(path: Path, target: str, rows: list[dict]) -> None:
    path.mkdir(exist_ok=True)
    output = path / "ligand_result.jsonl"
    output.write_text("\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8")
    (path / "errors.jsonl").write_text("", encoding="utf-8")
    (path / "benchmark_report.json").write_text("{}\n", encoding="utf-8")
    manifest = build_manifest(
        run_id=target,
        target_id=target,
        allowlist_id="test",
        counts={
            "input_ligands": len(rows),
            "prep_succeeded": len(rows),
            "prep_failed": 0,
            "dock_succeeded": len(rows),
            "dock_failed": 0,
        },
    )
    manifest["artifact_sha256"] = {
        name: sha256_file(path / name)
        for name in ("ligand_result.jsonl", "errors.jsonl", "benchmark_report.json")
    }
    raw = canonical_manifest_bytes(manifest)
    (path / "run_manifest.json").write_bytes(raw)
    (path / MANIFEST_SIDECAR).write_bytes(hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")


def test_artifacts_contain_split_population_table_and_sources(tmp_path: Path) -> None:
    tp53 = [row("a", True), row("b", False, pose=False)]
    esr = [row("c", True), row("d", False, mw=501)]
    _write_run(tmp_path / "tp53", "TP53", tp53)
    _write_run(tmp_path / "esr", "ESR_antago", esr)
    json_path, markdown_path = run(tmp_path / "tp53", tmp_path / "esr", tmp_path / "out")
    summary = json.loads(json_path.read_text(encoding="utf-8"))
    report = markdown_path.read_text(encoding="utf-8")
    assert summary["target_split"] == "TP53->ESR_antago"
    ablation = summary["evaluations"]["TP53->ESR_antago"]["ablation"]
    assert len(ablation) == 8
    assert {(
        item["posebusters_enabled"],
        item["rule_of_five_enabled"],
        item["reranker_enabled"],
    ) for item in ablation.values()} == {
        (posebusters, rule_of_five, reranker)
        for posebusters in (False, True)
        for rule_of_five in (False, True)
        for reranker in (False, True)
    }
    assert summary["source_population"]["TP53"]["completed_docking_records"] == 2
    assert "| 조합 | PoseBusters | Rule of Five | 재랭커 | EF1 | 활성 회수율 |" in report
    assert "## 결과 해석" in report
    assert "11259830" in report
    assert "PMC4910824" in report


def test_stage6_reader_resolves_active_generation(tmp_path: Path) -> None:
    run_root = tmp_path / "active-run"
    run_root.mkdir()
    generation = create_generation_directory(run_root)
    _write_run(generation, "TP53", [row("a", True), row("b", False)])
    (generation / "stage6_execution.json").write_text("{}\n", encoding="utf-8")
    (generation / "results.sqlite").write_bytes(b"test database")
    publish_generation(run_root, generation)

    info, records, population = _SCRIPT.load_stage5_run(run_root)

    assert info["target"] == "TP53"
    assert [item["ligand_id"] for item in records] == ["a", "b"]
    assert population["input_records"] == 2
