"""Read-only, deterministic human-facing exports for verified DockSeal runs."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import shutil
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from dockseal.exit_codes import FailureReason, ProcessExitCode
from dockseal.generation import GenerationError, resolve_generation_dir
from dockseal.manifest import EnvironmentMismatchError

FAILURE_LABELS_KO: dict[FailureReason, str] = {
    FailureReason.LIGAND_SMILES_INVALID: "리간드 SMILES 형식 오류",
    FailureReason.LIGAND_PROTONATION_FAILED: "양성자화 실패",
    FailureReason.LIGAND_3D_EMBED_FAILED: "3D 구조 생성 실패",
    FailureReason.PDBQT_CONVERT_FAILED: "PDBQT 변환 실패",
    FailureReason.DOCKING_TIMEOUT: "도킹 시간 초과",
    FailureReason.DOCKING_EMPTY_OUTPUT: "도킹 결과 없음",
    FailureReason.POCKET_SANITY_FAILED: "포켓 안전성 검사 실패",
    FailureReason.POSEBUSTERS_FAILED: "PoseBusters 구조 검증 실패",
}

METRIC_LABELS_KO = {
    "ef1": "EF1",
    "ef5": "EF5",
    "roc_auc": "ROC-AUC",
    "bedroc_alpha_20": "BEDROC (alpha=20)",
    "score_mw_pearson": "Score-MW Pearson r",
    "score_mw_spearman": "Score-MW Spearman rho",
    "null_1_mw_ef1": "Null-1 (내림차순 분자량) EF1",
    "null_2_morgan_tanimoto_ef1": "Null-2 (Morgan 유사도) EF1",
}

RANKING_COLUMNS = (
    "rank",
    "eligibility_status",
    "ligand_id",
    "active_status",
    "record_status",
    "score_raw_kcal_mol",
    "score_rounded_2dp_kcal_mol",
    "molecular_weight_da",
    "logp",
    "hbd",
    "hba",
    "heavy_atoms",
    "ligand_efficiency_kcal_mol_ha",
    "posebusters_passed",
    "failure_reason",
    "failure_label_ko",
)

ERROR_COLUMNS = (
    "failure_reason",
    "failure_label_ko",
    "entry_count",
    "unique_ligand_count",
    "active_ligand_count",
    "share_of_input_pct",
)

METRIC_COLUMNS = ("metric_key", "metric_name_ko", "value", "reason", "population_json")


class ExportError(ValueError):
    """The verified run cannot be represented as a consistent export."""


def validate_failure_mapping() -> None:
    expected = {reason.value for reason in FailureReason}
    actual = {reason.value for reason in FAILURE_LABELS_KO}
    if actual != expected or len(FAILURE_LABELS_KO) != len(FailureReason):
        raise ExportError("FailureReason Korean labels must map one-to-one to all eight enum values")


def _json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ExportError(f"Cannot read {path.name}: {error}") from error
    if not isinstance(value, dict):
        raise ExportError(f"{path.name} must contain a JSON object")
    return value


def _json_lines(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        values = [json.loads(line) for line in lines if line.strip()]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ExportError(f"Cannot read {path.name}: {error}") from error
    if any(not isinstance(value, dict) for value in values):
        raise ExportError(f"{path.name} must contain JSON objects")
    return values


def _number(value: Any, *, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExportError(f"{field} must be numeric or null")
    result = float(value)
    if not math.isfinite(result):
        raise ExportError(f"{field} must be finite")
    return result


def _number_cell(value: Any, *, field: str) -> str:
    number = _number(value, field=field)
    return "" if number is None else format(number, ".17g")


def _score(row: Mapping[str, Any]) -> float | None:
    docking = row.get("docking")
    value = row.get("best_affinity_kcal_mol")
    if value is None and isinstance(docking, Mapping):
        value = docking.get("best_affinity_kcal_mol")
    return _number(value, field="best_affinity_kcal_mol")


def _eligible(row: Mapping[str, Any]) -> bool:
    if row.get("record_status") != "OK" or row.get("failure_reason") is not None:
        return False
    docking = row.get("docking")
    return not isinstance(docking, Mapping) or docking.get("posebusters_passed") is not False


def _failure_key(value: Any) -> FailureReason:
    if not isinstance(value, str):
        raise ExportError("Failure reason must be a string")
    try:
        return FailureReason(value)
    except ValueError as error:
        raise ExportError(f"Unknown FailureReason: {value}") from error


def _active_label(value: Any) -> str:
    if value is True:
        return "활성"
    if value is False:
        return "비활성"
    return "미상"


def _ranking_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    scored_eligible: list[tuple[float, str, dict[str, Any]]] = []
    excluded_scored: list[tuple[float, str, dict[str, Any]]] = []
    excluded_unscored: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        ligand_id = row.get("ligand_id")
        if not isinstance(ligand_id, str) or not ligand_id:
            raise ExportError("Every ligand result must have a non-empty ligand_id")
        reason = row.get("failure_reason")
        if reason is not None:
            _failure_key(reason)
        score = _score(row)
        if _eligible(row):
            if score is None:
                raise ExportError(f"Eligible ligand has no finite docking score: {ligand_id}")
            scored_eligible.append((round(score, 2), ligand_id, row))
        elif score is not None:
            excluded_scored.append((round(score, 2), ligand_id, row))
        else:
            excluded_unscored.append((ligand_id, row))

    scored_eligible.sort(key=lambda item: (item[0], item[1]))
    excluded_scored.sort(key=lambda item: (item[0], item[1]))
    excluded_unscored.sort(key=lambda item: item[0])
    output: list[list[str]] = []
    ordered = [(item[2], item[0], index + 1) for index, item in enumerate(scored_eligible)]
    ordered.extend((row, score, "") for score, _, row in excluded_scored)
    ordered.extend((row, None, "") for _, row in excluded_unscored)

    for row, sort_score, rank in ordered:
        docking = row.get("docking")
        if not isinstance(docking, Mapping):
            docking = {}
        descriptors = row.get("descriptors")
        if not isinstance(descriptors, Mapping):
            descriptors = {}
        raw_score = _score(row)
        rounded_score = round(raw_score, 2) if raw_score is not None else None
        reason = row.get("failure_reason")
        reason_key = _failure_key(reason) if reason is not None else None
        passed = docking.get("posebusters_passed")
        if passed is not None and not isinstance(passed, bool):
            raise ExportError("posebusters_passed must be boolean or null")
        output.append(
            [
                str(rank) if rank != "" else "",
                "eligible" if _eligible(row) else "excluded",
                str(row["ligand_id"]),
                _active_label(row.get("active")),
                str(row.get("record_status", "")),
                _number_cell(raw_score, field="best_affinity_kcal_mol"),
                f"{rounded_score:.2f}" if rounded_score is not None else "",
                _number_cell(descriptors.get("molecular_weight"), field="molecular_weight"),
                _number_cell(descriptors.get("logp"), field="logp"),
                _number_cell(descriptors.get("hbd"), field="hbd"),
                _number_cell(descriptors.get("hba"), field="hba"),
                _number_cell(descriptors.get("heavy_atoms"), field="heavy_atoms"),
                _number_cell(docking.get("ligand_efficiency_kcal_mol_ha"), field="ligand_efficiency_kcal_mol_ha"),
                "예" if passed is True else "아니요" if passed is False else "미기록",
                reason_key.value if reason_key is not None else "",
                FAILURE_LABELS_KO[reason_key] if reason_key is not None else "",
            ]
        )
    return output


def _error_rows(
    errors: list[dict[str, Any]],
    result_rows: list[dict[str, Any]],
    input_count: int,
) -> list[list[str]]:
    validate_failure_mapping()
    counts: Counter[FailureReason] = Counter()
    ligand_ids_by_reason: dict[FailureReason, set[str]] = defaultdict(set)
    row_by_id = {str(row["ligand_id"]): row for row in result_rows}
    for error in errors:
        reason = _failure_key(error.get("failure_reason"))
        counts[reason] += 1
        ligand_id = error.get("ligand_id")
        if isinstance(ligand_id, str) and ligand_id:
            if ligand_id not in row_by_id:
                raise ExportError(f"Error record references an unknown ligand_id: {ligand_id}")
            ligand_ids_by_reason[reason].add(ligand_id)

    output: list[list[str]] = []
    for reason in FailureReason:
        ligand_ids = ligand_ids_by_reason[reason]
        active_count = sum(row_by_id[ligand_id].get("active") is True for ligand_id in ligand_ids)
        share = 100.0 * len(ligand_ids) / input_count if input_count else 0.0
        output.append(
            [
                reason.value,
                FAILURE_LABELS_KO[reason],
                str(counts[reason]),
                str(len(ligand_ids)),
                str(active_count),
                f"{share:.4f}",
            ]
        )
    return output


def _metric_rows(metrics: Mapping[str, Any]) -> list[list[str]]:
    missing = sorted(set(METRIC_LABELS_KO) - set(metrics))
    if missing:
        raise ExportError(f"Benchmark metric set is missing required keys: {missing}")
    output: list[list[str]] = []
    for key, label in METRIC_LABELS_KO.items():
        metric = metrics[key]
        if not isinstance(metric, Mapping):
            raise ExportError(f"Metric {key} must be an object")
        value = _number(metric.get("value"), field=f"metric {key} value")
        reason = metric.get("reason")
        population = metric.get("population")
        if reason is not None and not isinstance(reason, str):
            raise ExportError(f"Metric {key} reason must be a string or null")
        if not isinstance(population, Mapping):
            raise ExportError(f"Metric {key} population must be an object")
        output.append(
            [
                key,
                label,
                _number_cell(value, field=f"metric {key} value"),
                reason or "",
                json.dumps(population, ensure_ascii=True, sort_keys=True, separators=(",", ":")),
            ]
        )
    return output


def _metric_text(metrics: Mapping[str, Any], key: str) -> str:
    metric = metrics[key]
    value = _number(metric.get("value"), field=f"metric {key} value")
    if value is None:
        reason = metric.get("reason")
        return f"정의되지 않음 ({reason or '사유 미기록'})"
    return f"{value:.6f}"


def _result_markdown(
    manifest: Mapping[str, Any],
    counts: Mapping[str, Any],
    metrics: Mapping[str, Any],
    rows: list[dict[str, Any]],
) -> bytes:
    created_at = manifest.get("created_at_utc")
    if not isinstance(created_at, str) or not created_at:
        raise ExportError("run_manifest.json must record created_at_utc for deterministic reporting")
    run_id = manifest.get("run_id")
    target_id = manifest.get("target_id")
    security_gate = manifest.get("security_gate")
    if target_id is None and isinstance(security_gate, Mapping):
        target_id = security_gate.get("target_id")
    if not isinstance(run_id, str) or not isinstance(target_id, str):
        raise ExportError("run_manifest.json must record run_id and target_id")

    input_count = counts.get("input_ligands")
    prep_succeeded = counts.get("prep_succeeded")
    prep_failed = counts.get("prep_failed")
    dock_succeeded = counts.get("dock_succeeded")
    dock_failed = counts.get("dock_failed")
    conservation_values = (input_count, prep_succeeded, prep_failed, dock_succeeded, dock_failed)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in conservation_values):
        raise ExportError("Manifest run counts must be non-negative integers")
    if input_count != prep_succeeded + prep_failed or prep_succeeded != dock_succeeded + dock_failed:
        raise ExportError("Manifest conservation equations do not balance")

    eligible_count = sum(_eligible(row) for row in rows)
    excluded_actives = sum(row.get("active") is True and not _eligible(row) for row in rows)
    recorded_scored = metrics["ef1"].get("population", {}).get("n")
    if recorded_scored is not None and recorded_scored != eligible_count:
        raise ExportError("Eligible ligand count does not match the EF1 metric population")

    posebusters_failed = counts.get("posebusters_failed", 0)
    if isinstance(posebusters_failed, bool) or not isinstance(posebusters_failed, int) or posebusters_failed < 0:
        raise ExportError("posebusters_failed must be a non-negative integer")

    lines = [
        "# DockSeal 실행 결과 요약",
        "",
        "> **판정 안내:** 계산 기반 벤치마크 요약입니다. 실험적 효능이나 신약 발견을 입증하지 않습니다.",
        "",
        "## 실행 정보",
        "",
        f"- 타겟: `{target_id}`",
        f"- 실행 ID: `{run_id}`",
        f"- 실행 기록 시각: `{created_at}` (run_manifest.json 기록)",
        "",
        "## 입력 및 보존식",
        "",
        f"- 입력 리간드: {input_count}",
        f"- 준비: {input_count} = 준비 성공 {prep_succeeded} + 준비 실패 {prep_failed}",
        f"- 도킹: 준비 성공 {prep_succeeded} = 도킹 성공 {dock_succeeded} + 도킹 실패 {dock_failed}",
        f"- PoseBusters 제외: {posebusters_failed}",
        f"- 순위 산정 대상: {eligible_count}; 제외된 활성 물질: {excluded_actives}",
        "",
        "## 벤치마크 지표",
        "",
        "| 지표 | 값 |",
        "| --- | ---: |",
        f"| EF1 | {_metric_text(metrics, 'ef1')} |",
        f"| EF5 | {_metric_text(metrics, 'ef5')} |",
        f"| ROC-AUC | {_metric_text(metrics, 'roc_auc')} |",
        f"| BEDROC (alpha=20) | {_metric_text(metrics, 'bedroc_alpha_20')} |",
        f"| Score-MW Pearson r | {_metric_text(metrics, 'score_mw_pearson')} |",
        f"| Null-1, 내림차순 분자량 EF1 | {_metric_text(metrics, 'null_1_mw_ef1')} |",
        f"| Null-2, Morgan 유사도 EF1 | {_metric_text(metrics, 'null_2_morgan_tanimoto_ef1')} |",
        "",
        "## 해석 시 주의",
        "",
        "- 제외된 활성 물질 수는 순위 대상에서 빠진 활성 라벨 행의 개수입니다. 제외 여부와 제외 사유는 `ranking_summary.csv` 및 `error_breakdown.csv`에서 확인할 수 있습니다.",
        "- Score-MW Pearson r은 도킹 점수와 분자량의 선형 연관성을 나타냅니다. 분자 크기에 따른 편향 가능성을 살펴보는 진단값이며, 인과관계나 실험 효능을 의미하지 않습니다.",
        "- Stage 6 리랭커가 모든 타겟에서 보편적으로 개선한다고 주장하지 않습니다. 리랭커 효과는 사전 정의된 비교 설계와 별도 검증 결과로 판단해야 합니다.",
        "- 이 계산 결과만으로 약효, 안전성, 임상적 유용성 또는 신약 발견을 주장할 수 없습니다. 실험적 검증이 별도로 필요합니다.",
        "",
    ]
    return ("\n".join(lines)).encode("utf-8")


def _output_path(run_root: Path, requested_out: Path | None) -> Path:
    candidate = requested_out if requested_out is not None else run_root.with_name(f"{run_root.name}_export")
    expanded = candidate.expanduser()
    lexical = Path(os.path.abspath(expanded))
    resolved = expanded.resolve(strict=False)
    for path in (lexical, resolved):
        try:
            path.relative_to(run_root)
        except ValueError:
            continue
        raise ExportError("Export output must be outside the run directory")
    return resolved


def _store_root(requested_run_dir: Path, generation_dir: Path) -> Path:
    resolved = requested_run_dir.expanduser().resolve(strict=True)
    if generation_dir.parent.name == ".dockseal_generations" and generation_dir.name.startswith("gen-"):
        return generation_dir.parent.parent
    return resolved


def export_run(
    run_dir: Path,
    out: Path | None,
    *,
    no_bom: bool,
    verify: Callable[[Path], int],
) -> int:
    """Verify first, then atomically publish deterministic exports outside the run."""
    try:
        generation_dir = resolve_generation_dir(run_dir)
    except (GenerationError, OSError) as error:
        raise ExportError(f"Cannot resolve run directory: {error}") from error

    try:
        verification_code = verify(generation_dir)
    except EnvironmentMismatchError as error:
        raise ExportError(f"Run verification failed: {error}") from error
    if verification_code != int(ProcessExitCode.OK):
        if verification_code == int(ProcessExitCode.CACHE_CORRUPT):
            return int(ProcessExitCode.CACHE_CORRUPT)
        return int(ProcessExitCode.CONFIG_INVALID)

    run_root = _store_root(run_dir, generation_dir)
    output_dir = _output_path(run_root, out)

    manifest = _json_object(generation_dir / "run_manifest.json")
    counts = manifest.get("counts")
    if not isinstance(counts, Mapping):
        raise ExportError("Manifest counts must be an object")
    result_rows = _json_lines(generation_dir / "ligand_result.jsonl")
    errors = _json_lines(generation_dir / "errors.jsonl")
    benchmark = _json_object(generation_dir / "benchmark_report.json")
    metrics = benchmark.get("metrics")
    if not isinstance(metrics, Mapping):
        metrics = benchmark

    ranking = _ranking_rows(result_rows)
    error_rows = _error_rows(errors, result_rows, int(counts.get("input_ligands", 0)))
    metric_rows = _metric_rows(metrics)
    report_bytes = _result_markdown(manifest, counts, metrics, result_rows)
    encoding = "utf-8" if no_bom else "utf-8-sig"
    export_files = {
        "ranking_summary.csv": _csv_bytes(RANKING_COLUMNS, ranking, encoding),
        "metrics_overview.csv": _csv_bytes(METRIC_COLUMNS, metric_rows, encoding),
        "error_breakdown.csv": _csv_bytes(ERROR_COLUMNS, error_rows, encoding),
        "RESULT.md": report_bytes,
    }

    if output_dir.exists() or output_dir.is_symlink():
        raise ExportError(f"Export output directory already exists: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.tmp-", dir=output_dir.parent))
    published = False
    try:
        for filename, content in export_files.items():
            (temporary_dir / filename).write_bytes(content)
        os.replace(temporary_dir, output_dir)
        published = True
    finally:
        if not published and temporary_dir.exists():
            shutil.rmtree(temporary_dir)

    print(f"Verified read-only export written to: {output_dir}")
    return int(ProcessExitCode.OK)


def _csv_bytes(header: tuple[str, ...], rows: list[list[str]], encoding: str) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode(encoding)
