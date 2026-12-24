from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from dockseal.cli import build_parser, main
from dockseal.exit_codes import FailureReason, ProcessExitCode
from dockseal.exporter import FAILURE_LABELS_KO, ExportError, export_run, validate_failure_mapping


def _metric(value: float, n: int = 2) -> dict[str, object]:
    return {"value": value, "reason": None, "population": {"n": n}}


def _make_run(root: Path) -> Path:
    root.mkdir()
    manifest = {
        "created_at_utc": "2026-12-24T12:34:56Z",
        "run_id": "run-fixed-001",
        "target_id": "ESR_antago",
        "counts": {
            "input_ligands": 4,
            "prep_succeeded": 3,
            "prep_failed": 1,
            "dock_succeeded": 3,
            "dock_failed": 0,
            "posebusters_failed": 1,
        },
    }
    results = [
        {
            "ligand_id": "lig-b",
            "active": False,
            "record_status": "OK",
            "failure_reason": None,
            "descriptors": {"molecular_weight": 300.0, "logp": 2.2, "hbd": 1, "hba": 4, "heavy_atoms": 22},
            "docking": {
                "best_affinity_kcal_mol": -7.103,
                "ligand_efficiency_kcal_mol_ha": -0.322,
                "posebusters_passed": True,
            },
        },
        {
            "ligand_id": "lig-a",
            "active": True,
            "record_status": "OK",
            "failure_reason": None,
            "descriptors": {"molecular_weight": 250.0, "logp": 1.5, "hbd": 2, "hba": 3, "heavy_atoms": 18},
            "docking": {
                "best_affinity_kcal_mol": -7.104,
                "ligand_efficiency_kcal_mol_ha": -0.394,
                "posebusters_passed": True,
            },
        },
        {
            "ligand_id": "lig-flagged",
            "active": True,
            "record_status": "OK_FLAGGED",
            "failure_reason": "POSEBUSTERS_FAILED",
            "descriptors": {"molecular_weight": 400.0, "logp": 3.0, "hbd": 1, "hba": 6, "heavy_atoms": 28},
            "docking": {
                "best_affinity_kcal_mol": -9.0,
                "ligand_efficiency_kcal_mol_ha": -0.321,
                "posebusters_passed": False,
            },
        },
        {
            "ligand_id": "lig-failed",
            "active": False,
            "record_status": "FAILED",
            "failure_reason": "DOCKING_TIMEOUT",
            "descriptors": {},
            "docking": None,
        },
    ]
    errors = [
        {"ligand_id": "lig-flagged", "failure_reason": "POSEBUSTERS_FAILED", "message": "flagged"},
        {"ligand_id": "lig-failed", "failure_reason": "DOCKING_TIMEOUT", "message": "timeout"},
    ]
    benchmark = {
        "population": {"scored_n": 2},
        "exclusions": {"all_input": 4, "ranking_eligible": 2},
        "ef1": _metric(1.0),
        "ef5": _metric(1.0),
        "roc_auc": _metric(1.0),
        "bedroc_alpha_20": _metric(0.7),
        "score_mw_pearson": _metric(-0.5),
        "score_mw_spearman": _metric(-0.5),
        "null_1_mw_ef1": _metric(0.0),
        "null_2_morgan_tanimoto_ef1": _metric(0.0),
    }
    (root / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "ligand_result.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in results), encoding="utf-8"
    )
    (root / "errors.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in errors), encoding="utf-8"
    )
    (root / "benchmark_report.json").write_text(json.dumps(benchmark), encoding="utf-8")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _verify_ok(_run_dir: Path) -> int:
    return int(ProcessExitCode.OK)


def test_parser_accepts_export_csv_options(tmp_path: Path) -> None:
    args = build_parser().parse_args(
        ["export-csv", "--run-dir", str(tmp_path / "run"), "--out", str(tmp_path / "export"), "--no-bom"]
    )
    assert args.command == "export-csv"
    assert args.run_dir == tmp_path / "run"
    assert args.out == tmp_path / "export"
    assert args.no_bom is True


def test_export_is_external_read_only_and_byte_reproducible(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path / "run")
    before = _snapshot(run_dir)
    first = tmp_path / "export-one"
    second = tmp_path / "export-two"

    assert export_run(run_dir, first, no_bom=False, verify=_verify_ok) == int(ProcessExitCode.OK)
    assert export_run(run_dir, second, no_bom=False, verify=_verify_ok) == int(ProcessExitCode.OK)

    first_bytes = {path.name: path.read_bytes() for path in first.iterdir()}
    second_bytes = {path.name: path.read_bytes() for path in second.iterdir()}
    assert first_bytes == second_bytes
    assert set(first_bytes) == {"ranking_summary.csv", "metrics_overview.csv", "error_breakdown.csv", "RESULT.md"}
    assert all(first_bytes[name].startswith(b"\xef\xbb\xbf") for name in (
        "ranking_summary.csv", "metrics_overview.csv", "error_breakdown.csv"
    ))
    assert _snapshot(run_dir) == before

    ranking = list(csv.DictReader(first_bytes["ranking_summary.csv"].decode("utf-8-sig").splitlines()))
    eligible = [row for row in ranking if row["eligibility_status"] == "eligible"]
    assert [row["ligand_id"] for row in eligible] == ["lig-a", "lig-b"]
    assert [row["rank"] for row in eligible] == ["1", "2"]
    assert ranking[2]["ligand_id"] == "lig-flagged"
    assert ranking[2]["rank"] == ""

    result_text = first_bytes["RESULT.md"].decode("utf-8")
    assert "2026-12-24T12:34:56Z" in result_text
    assert "입력 리간드: 4" in result_text
    assert "Null-1, 내림차순 분자량 EF1" in result_text
    assert "제외된 활성 물질: 1" in result_text
    assert "효능" in result_text and "신약 발견" in result_text


def test_no_bom_uses_plain_utf8(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path / "run")
    output = tmp_path / "plain-export"
    assert export_run(run_dir, output, no_bom=True, verify=_verify_ok) == int(ProcessExitCode.OK)
    assert not (output / "ranking_summary.csv").read_bytes().startswith(b"\xef\xbb\xbf")


def test_output_inside_run_is_rejected_after_verify_without_writes(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path / "run")
    before = _snapshot(run_dir)
    calls: list[Path] = []

    def verify(path: Path) -> int:
        calls.append(path)
        return int(ProcessExitCode.OK)

    with pytest.raises(ExportError, match="outside the run directory"):
        export_run(run_dir, run_dir / "export", no_bom=False, verify=verify)

    assert calls == [run_dir]
    assert _snapshot(run_dir) == before


def test_failed_verification_stops_before_export_or_reading(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    output = tmp_path / "export"
    result = export_run(run_dir, output, no_bom=False, verify=lambda _path: int(ProcessExitCode.CONFIG_INVALID))
    assert result == int(ProcessExitCode.CONFIG_INVALID)
    assert not output.exists()


def test_non_export_verify_exit_code_is_remapped_to_config_invalid(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    result = export_run(run_dir, tmp_path / "export", no_bom=False, verify=lambda _path: 12)
    assert result == int(ProcessExitCode.CONFIG_INVALID)


def test_symlinked_output_cannot_cross_the_run_directory_boundary(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path / "run")
    inside_alias = run_dir / "outside-alias"
    inside_alias.symlink_to(tmp_path / "external-target", target_is_directory=True)
    outside_alias = tmp_path / "inside-alias"
    outside_alias.symlink_to(run_dir / "internal-target", target_is_directory=True)

    for output in (inside_alias / "export", outside_alias / "export"):
        with pytest.raises(ExportError, match="outside the run directory"):
            export_run(run_dir, output, no_bom=False, verify=_verify_ok)


def test_failure_reason_mapping_covers_all_eight_enum_values_one_to_one() -> None:
    validate_failure_mapping()
    assert set(FAILURE_LABELS_KO) == set(FailureReason)
    assert len(FAILURE_LABELS_KO) == 8


def test_error_breakdown_contains_all_failure_reasons(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path / "run")
    output = tmp_path / "export"
    assert export_run(run_dir, output, no_bom=False, verify=_verify_ok) == int(ProcessExitCode.OK)
    records = list(csv.DictReader((output / "error_breakdown.csv").read_text(encoding="utf-8-sig").splitlines()))
    assert [record["failure_reason"] for record in records] == [reason.value for reason in FailureReason]
    assert len(records) == 8
    assert next(record for record in records if record["failure_reason"] == "POSEBUSTERS_FAILED")["active_ligand_count"] == "1"


def test_cli_routes_export_through_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = _make_run(tmp_path / "run")
    monkeypatch.setattr("dockseal.cli.verify_run_directory", _verify_ok)
    output = tmp_path / "cli-export"
    result = main(["export-csv", "--run-dir", str(run_dir), "--out", str(output)])
    assert result == int(ProcessExitCode.OK)
    assert (output / "RESULT.md").is_file()
