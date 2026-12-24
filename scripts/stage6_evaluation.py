"""Stage 6 cross-target evaluation of deterministic ligand reranking."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from dockseal.rerank import (
    ALLOWED_TARGETS,
    LogisticReranker,
    RerankError,
    completed_records,
    passes_posebusters,
    passes_rule_of_five,
    validate_split,
)
from dockseal.generation import GenerationError, resolve_generation_dir
from dockseal.verification import RunVerificationError, verify_run_artifacts

LITERATURE = (
    ("Lipinski et al. 1997", "https://pubmed.ncbi.nlm.nih.gov/11259830/"),
    ("Benet et al. 2016", "https://pmc.ncbi.nlm.nih.gov/articles/PMC4910824/"),
)

ABLATION_SCENARIOS = (
    ("baseline", False, False, False),
    ("posebusters_only", True, False, False),
    ("rule_of_five_only", False, True, False),
    ("reranker_only", False, False, True),
    ("posebusters_and_rule_of_five", True, True, False),
    ("posebusters_and_reranker", True, False, True),
    ("rule_of_five_and_reranker", False, True, True),
    ("all_three_enabled", True, True, True),
)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise RerankError(f"{path}:{line_number} must contain JSON objects")
        rows.append(value)
    return rows


def load_stage5_run(run_dir: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Read and verify the complete Stage 5 JSONL and run manifest."""
    root = Path(run_dir)
    try:
        manifest = verify_run_artifacts(root)
        generation_dir = resolve_generation_dir(root)
    except (GenerationError, RunVerificationError) as error:
        raise RerankError(f"source run verification failed: {error}") from error
    target = manifest.get("security_gate", {}).get("target_id")
    if target not in ALLOWED_TARGETS:
        raise RerankError("run manifest target_id must be TP53 or ESR_antago")
    rows = _read_jsonl(generation_dir / "ligand_result.jsonl")
    counts = manifest.get("counts", {})
    if isinstance(counts, dict) and isinstance(counts.get("input_ligands"), int) and len(rows) != counts["input_ligands"]:
        raise RerankError("ligand_result.jsonl count does not match run manifest")
    completed = completed_records(rows)
    population = {
        "input_records": len(rows),
        "completed_docking_records": len(completed),
        "failed_or_incomplete_records": len(rows) - len(completed),
        "completed_active": sum(row["active"] is True for row in completed),
        "completed_inactive": sum(row["active"] is False for row in completed),
    }
    return {"target": target, "manifest": manifest}, completed, population


def ef1(records: list[dict[str, Any]], ranked: list[dict[str, Any]] | None = None) -> float:
    """Compute enrichment at the top floor(1%) with a one-record minimum."""
    if not records:
        return 0.0
    ordered = ranked if ranked is not None else records
    cutoff = max(1, math.floor(len(ordered) * 0.01))
    top = ordered[:cutoff]
    top_active = sum(row["active"] is True for row in top)
    total_active = sum(row["active"] is True for row in records)
    if total_active == 0:
        return 0.0
    return (top_active / cutoff) / (total_active / len(records))


def active_recall_loss(baseline_active: int, retained_active: int) -> float:
    """Return 1 minus retained active count divided by completed baseline active count."""
    if baseline_active < 0 or retained_active < 0 or retained_active > baseline_active:
        raise RerankError("active counts must satisfy 0 <= retained <= baseline")
    if baseline_active == 0:
        return 0.0
    return 1.0 - retained_active / baseline_active


def _vina_order(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(records, key=lambda row: (float(row["docking"]["best_affinity_kcal_mol"]), row["ligand_id"]))


def _strategy(name: str, records: list[dict[str, Any]], model: LogisticReranker | None) -> dict[str, Any]:
    scenario = next((item for item in ABLATION_SCENARIOS if item[0] == name), None)
    if scenario is None:
        raise RerankError(f"unknown ablation strategy: {name}")
    _, posebusters_enabled, rule_of_five_enabled, reranker_enabled = scenario
    if reranker_enabled and model is None:
        raise RerankError("reranker ablation requires a source-target model")
    retained = [
        row
        for row in records
        if (not posebusters_enabled or passes_posebusters(row))
        and (not rule_of_five_enabled or passes_rule_of_five(row))
    ]
    ranked = sorted(retained, key=model.rank_key) if reranker_enabled and model is not None else _vina_order(retained)
    baseline_active = sum(row["active"] is True for row in records)
    retained_active = sum(row["active"] is True for row in retained)
    return {
        "posebusters_enabled": posebusters_enabled,
        "rule_of_five_enabled": rule_of_five_enabled,
        "reranker_enabled": reranker_enabled,
        "records_retained": len(retained),
        "active_retained": retained_active,
        "ef1": ef1(retained, ranked),
        "active_recall": retained_active / baseline_active if baseline_active else 0.0,
        "active_recall_loss": active_recall_loss(baseline_active, retained_active),
    }


def evaluate_direction(train_target: str, test_target: str, train_rows: list[dict[str, Any]], test_rows: list[dict[str, Any]]) -> dict[str, Any]:
    direction = validate_split(train_target, test_target)
    model = LogisticReranker.fit(train_rows)
    return {
        "target_split": direction,
        "train_target": train_target,
        "test_target": test_target,
        "population": {
            "train_completed_docking": len(train_rows),
            "test_completed_docking": len(test_rows),
            "train_completed_active": sum(row["active"] is True for row in train_rows),
            "test_completed_active": sum(row["active"] is True for row in test_rows),
        },
        "model": {
            "type": "logistic_regression",
            "optimizer": "deterministic_fixed_step_gradient_descent",
            "steps": 2500,
            "learning_rate": 0.05,
            "l2": 0.01,
            "standardization_fit_on": train_target,
        },
        "ablation": {name: _strategy(name, test_rows, model) for name, _, _, _ in ABLATION_SCENARIOS},
        "filter_note": "Rule of Five 및 PoseBusters는 평가용 휴리스틱이며 도킹 효능 주장으로 해석하지 않습니다.",
    }


def _markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Stage 6 표적 분리 평가",
        "",
        "표적 분할: `TP53->ESR_antago` 및 `ESR_antago->TP53`",
        "",
        "모집단은 7개 피처가 모두 유효한 완료 도킹 레코드로 구성합니다. 전처리 또는 도킹 실패는 완료 도킹 기준 활성물질 수의 분모에서 제외합니다.",
        "피처 표준화와 모델 적합은 학습 표적에서만 수행하며, 평가 표적 라벨은 지표 계산에만 사용합니다.",
        "",
    ]
    for direction, evaluation in summary["evaluations"].items():
        lines.extend([
            f"## 표적 분할: `{direction}`",
            "",
            "| 조합 | PoseBusters | Rule of Five | 재랭커 | EF1 | 활성 회수율 | 활성 회수율 손실 | 유지 레코드 수 |",
            "| --- | --- | --- | --- | ---: | ---: | ---: | ---: |",
        ])
        for name, result in evaluation["ablation"].items():
            posebusters = "on" if result["posebusters_enabled"] else "off"
            rule_of_five = "on" if result["rule_of_five_enabled"] else "off"
            reranker = "on" if result["reranker_enabled"] else "off"
            lines.append(f"| {name} | {posebusters} | {rule_of_five} | {reranker} | {result['ef1']:.6f} | {result['active_recall']:.6f} | {result['active_recall_loss']:.6f} | {result['records_retained']} |")
        lines.append("")
    forward = summary["evaluations"]["TP53->ESR_antago"]["ablation"]
    reverse = summary["evaluations"]["ESR_antago->TP53"]["ablation"]
    lines.extend([
        "",
        "## 결과 해석",
        "",
        f"표적 분리 재랭커 단독 EF1은 TP53 학습 후 ESR_antago 평가에서 {forward['reranker_only']['ef1']:.6f}였고, 해당 baseline은 {forward['baseline']['ef1']:.6f}였습니다. ESR_antago 학습 후 TP53 평가에서는 재랭커와 baseline이 각각 {reverse['reranker_only']['ef1']:.6f}, {reverse['baseline']['ef1']:.6f}였습니다.",
        "이 두 방향의 결과만으로 재랭커가 일반적으로 성능을 높인다고 결론 내리지 않습니다.",
        "",
        summary["filter_note"],
        "활성 회수율 손실은 1 - (필터 후 유지된 활성 수 / 완료 도킹 기준 모집단의 활성 수)로 계산합니다.",
        "",
        "## 참고 문헌",
        "",
    ])
    lines.extend(f"- [{title}]({url})" for title, url in LITERATURE)
    lines.extend(["", "Rule of Five 필터는 평가 휴리스틱으로만 보고하며, 도킹 효능의 주장으로 해석하지 않습니다.", ""])
    return "\n".join(lines)


def run(tp53_run: str | Path, esr_run: str | Path, out: str | Path) -> tuple[Path, Path]:
    tp53_info, tp53_rows, tp53_population = load_stage5_run(tp53_run)
    esr_info, esr_rows, esr_population = load_stage5_run(esr_run)
    if tp53_info["target"] != "TP53" or esr_info["target"] != "ESR_antago":
        raise RerankError("--tp53-run must contain TP53 and --esr-run must contain ESR_antago")
    forward = evaluate_direction("TP53", "ESR_antago", tp53_rows, esr_rows)
    reverse = evaluate_direction("ESR_antago", "TP53", esr_rows, tp53_rows)
    summary = {
        "target_split": forward["target_split"],
        "target_splits": [forward["target_split"], reverse["target_split"]],
        "ablation": forward["ablation"],
        "population": forward["population"],
        "evaluations": {forward["target_split"]: forward, reverse["target_split"]: reverse},
        "filter_note": forward["filter_note"],
        "evaluation_protocol": {
            "cross_target_directions_only": True,
            "same_target_random_split": False,
            "standardization_fit_on_training_target_only": True,
            "active_recall_loss_denominator": "필터 적용 전 완료 도킹 및 유효 피처를 갖춘 활성물질 수",
        },
    }
    summary["source_runs"] = {"TP53": str(tp53_run), "ESR_antago": str(esr_run)}
    summary["source_population"] = {"TP53": tp53_population, "ESR_antago": esr_population}
    destination = Path(out)
    if destination.suffix.lower() == ".json":
        json_path, markdown_path = destination, destination.with_suffix(".md")
    else:
        destination.mkdir(parents=True, exist_ok=True)
        json_path, markdown_path = destination / "stage6_summary.json", destination / "stage6_report.md"
    json_path.write_text(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    markdown_path.write_text(_markdown(summary), encoding="utf-8")
    return json_path, markdown_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tp53-run", required=True, type=Path)
    parser.add_argument("--esr-run", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    json_path, markdown_path = run(args.tp53_run, args.esr_run, args.out)
    print(json.dumps({"summary_json": str(json_path), "report_markdown": str(markdown_path)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
