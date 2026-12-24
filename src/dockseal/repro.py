"""Verify strict same-environment and bounded cross-architecture reproducibility."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from dockseal.generation import resolve_generation_dir
from dockseal.verification import RunVerificationError, sha256_file, verify_run_artifacts

SCORE_TOLERANCE = 0.01
MAX_SCORE_TOLERANCE = 0.05
MIN_SCORE_FRACTION = 0.99
MAX_TOP1_MEMBERS_CHANGED = 1
DETERMINISM_FIELDS = (
    "global_seed",
    "vina_seed",
    "vina_cpu_per_worker",
    "vina_exhaustiveness",
    "vina_num_modes",
    "score_rounding_decimals",
    "ef1_cutoff_rule",
    "ranking_tiebreaker",
)


class ReproducibilityError(ValueError):
    """Raised when run inputs or metadata are not comparable."""


def _jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines if line.strip()]
    except (OSError, json.JSONDecodeError) as error:
        raise RunVerificationError(f"Cannot read {path.name}: {error}") from error
    if any(not isinstance(row, dict) for row in rows):
        raise RunVerificationError(f"{path.name} must contain JSON objects")
    ids = [row.get("ligand_id") for row in rows]
    if any(not isinstance(ligand_id, str) or not ligand_id for ligand_id in ids):
        raise RunVerificationError(f"{path.name} requires non-empty ligand_id values")
    if len(ids) != len(set(ids)):
        raise RunVerificationError(f"{path.name} contains duplicate ligand identifiers")
    if any(type(row.get("active")) is not bool for row in rows):
        raise RunVerificationError(f"{path.name} requires boolean active labels")
    return rows


def _load_run(run_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]], Path]:
    manifest = verify_run_artifacts(run_dir)
    generation_dir = resolve_generation_dir(run_dir)
    rows = _jsonl(generation_dir / "ligand_result.jsonl")
    if len(rows) != manifest["counts"]["input_ligands"]:
        raise RunVerificationError("Input count does not match ligand_result.jsonl")
    return manifest, rows, generation_dir


def _platform_arch(environment: dict[str, Any]) -> str:
    explicit = environment.get("platform_arch")
    if isinstance(explicit, str) and explicit:
        return explicit
    platform = str(environment.get("platform", "")).lower()
    machine = str(environment.get("arch", "")).lower()
    normalized = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    return f"{platform}/{normalized}"


def _validate_comparable(ref: dict[str, Any], cand: dict[str, Any]) -> None:
    ref_gate = ref.get("security_gate", {})
    cand_gate = cand.get("security_gate", {})
    if ref_gate.get("target_id") != cand_gate.get("target_id"):
        raise ReproducibilityError("Run targets do not match")
    if ref.get("inputs") != cand.get("inputs"):
        raise ReproducibilityError("Input hashes differ between runs")
    ref_determinism = ref.get("determinism", {})
    cand_determinism = cand.get("determinism", {})
    if any(ref_determinism.get(key) != cand_determinism.get(key) for key in DETERMINISM_FIELDS):
        raise ReproducibilityError("Seed, threads, or deterministic ranking settings differ")
    if ref.get("counts", {}).get("input_ligands") != cand.get("counts", {}).get("input_ligands"):
        raise ReproducibilityError("Input ligand counts differ between runs")


def _environment_mode(ref: dict[str, Any], cand: dict[str, Any]) -> str:
    ref_env = ref.get("environment")
    cand_env = cand.get("environment")
    if not isinstance(ref_env, dict) or not isinstance(cand_env, dict):
        raise ReproducibilityError("Run manifests must record environment objects")
    ref_arch = _platform_arch(ref_env)
    cand_arch = _platform_arch(cand_env)
    if ref_arch == cand_arch:
        if ref_env != cand_env:
            raise ReproducibilityError("Same platform_arch runs must use identical environment metadata")
        return "same_environment"
    expected = {"linux/amd64", "linux/arm64"}
    if {ref_arch, cand_arch} != expected:
        raise ReproducibilityError(f"Unsupported cross-architecture pair: {ref_arch} vs {cand_arch}")
    ref_digest = ref_env.get("container_image_digest")
    cand_digest = cand_env.get("container_image_digest")
    if not isinstance(ref_digest, str) or not ref_digest.startswith("sha256:") or ref_digest != cand_digest:
        raise ReproducibilityError("Cross-architecture runs require the same pinned multi-architecture container digest")
    comparable_ref = {key: value for key, value in ref_env.items() if key not in ("arch", "platform_arch")}
    comparable_cand = {key: value for key, value in cand_env.items() if key not in ("arch", "platform_arch")}
    if comparable_ref != comparable_cand:
        raise ReproducibilityError("Cross-architecture environment metadata differs beyond architecture")
    return "cross_architecture"


def _score(row: dict[str, Any]) -> float:
    docking = row.get("docking")
    value = docking.get("best_affinity_kcal_mol") if isinstance(docking, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise RunVerificationError(f"Eligible ligand {row['ligand_id']} has no finite docking score")
    return float(value)


def _eligible(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    for row in rows:
        if not isinstance(row.get("record_status"), str):
            raise RunVerificationError(f"Ligand {row['ligand_id']} lacks record_status")
    return {str(row["ligand_id"]): row for row in rows if row.get("record_status") == "OK"}


def _ranked(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows.values(), key=lambda row: (round(_score(row), 2), str(row["ligand_id"])))


def _ef1(rows: dict[str, dict[str, Any]]) -> tuple[float, float]:
    ranked = _ranked(rows)
    n = len(ranked)
    active_count = sum(row["active"] is True for row in ranked)
    if not n or not active_count or active_count == n:
        raise RunVerificationError("EF1 requires eligible active and inactive records")
    cutoff = max(1, math.floor(0.01 * n))
    hits = sum(row["active"] is True for row in ranked[:cutoff])
    one_active_delta = n / (cutoff * active_count)
    return hits * one_active_delta, one_active_delta


def _top1(rows: dict[str, dict[str, Any]]) -> set[str]:
    ranked = _ranked(rows)
    cutoff = max(1, math.floor(0.01 * len(ranked)))
    return {str(row["ligand_id"]) for row in ranked[:cutoff]}


def _normalized_results(rows: list[dict[str, Any]]) -> str:
    normalized: list[dict[str, Any]] = []
    for source in rows:
        row = json.loads(json.dumps(source, sort_keys=True, allow_nan=False))
        docking = row.get("docking")
        if isinstance(docking, dict):
            docking.pop("runtime_sec", None)
        normalized.append(row)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _pose_hashes(run_dir: Path) -> dict[str, str]:
    pose_dir = run_dir / "poses"
    if not pose_dir.exists():
        return {}
    if not pose_dir.is_dir():
        raise RunVerificationError("poses must be a directory")
    return {
        path.relative_to(pose_dir).as_posix(): sha256_file(path)
        for path in sorted(pose_dir.rglob("*"))
        if path.is_file()
    }


def compare_runs(ref_dir: Path, cand_dir: Path) -> dict[str, Any]:
    """Compare two verified runs against the Stage 5 reproducibility contract."""
    ref_manifest, ref_rows, ref_generation = _load_run(ref_dir)
    cand_manifest, cand_rows, cand_generation = _load_run(cand_dir)
    _validate_comparable(ref_manifest, cand_manifest)
    mode = _environment_mode(ref_manifest, cand_manifest)
    ref_by_id = {str(row["ligand_id"]): row for row in ref_rows}
    cand_by_id = {str(row["ligand_id"]): row for row in cand_rows}
    if ref_by_id.keys() != cand_by_id.keys():
        raise ReproducibilityError("Ligand identifier sets differ between runs")
    for ligand_id, left in ref_by_id.items():
        right = cand_by_id[ligand_id]
        if left["active"] is not right["active"]:
            raise ReproducibilityError(f"Active label differs for ligand {ligand_id}")
        if left.get("record_status") != right.get("record_status"):
            raise ReproducibilityError(f"Record status differs for ligand {ligand_id}")
    ref_eligible = _eligible(ref_rows)
    cand_eligible = _eligible(cand_rows)
    if ref_eligible.keys() != cand_eligible.keys():
        raise ReproducibilityError("Ranking-eligible ligand sets differ between runs")
    if not ref_eligible:
        raise RunVerificationError("No ranking-eligible records are available")
    ref_scores = {ligand_id: _score(row) for ligand_id, row in ref_eligible.items()}
    cand_scores = {ligand_id: _score(row) for ligand_id, row in cand_eligible.items()}
    deltas = [abs(ref_scores[ligand_id] - cand_scores[ligand_id]) for ligand_id in ref_scores]
    max_delta = max(deltas)
    fraction_within = sum(delta <= SCORE_TOLERANCE for delta in deltas) / len(deltas)
    changed_top1 = len(_top1(ref_eligible).symmetric_difference(_top1(cand_eligible))) // 2
    ref_ef1, one_active_delta = _ef1(ref_eligible)
    cand_ef1, cand_one_active_delta = _ef1(cand_eligible)
    if not math.isclose(one_active_delta, cand_one_active_delta, rel_tol=0.0, abs_tol=1e-12):
        raise ReproducibilityError("EF1 populations differ between runs")
    ef1_delta = abs(ref_ef1 - cand_ef1)
    if mode == "same_environment":
        same_results = _normalized_results(ref_rows) == _normalized_results(cand_rows)
        same_errors = (ref_generation / "errors.jsonl").read_bytes() == (cand_generation / "errors.jsonl").read_bytes()
        same_report = (ref_generation / "benchmark_report.json").read_bytes() == (cand_generation / "benchmark_report.json").read_bytes()
        same_poses = _pose_hashes(ref_generation) == _pose_hashes(cand_generation)
        passed = same_results and same_errors and same_report and same_poses
        return {
            "passed": passed,
            "mode": mode,
            "comparison": {
                "normalized_results_byte_match": same_results,
                "errors_byte_match": same_errors,
                "benchmark_report_byte_match": same_report,
                "pose_file_hashes_match": same_poses,
            },
            "ligands_compared": len(ref_scores),
            "max_score_delta_kcal_mol": max_delta,
            "top1_members_changed": changed_top1,
            "ef1_delta": ef1_delta,
        }
    passed = (
        fraction_within >= MIN_SCORE_FRACTION
        and max_delta <= MAX_SCORE_TOLERANCE
        and changed_top1 <= MAX_TOP1_MEMBERS_CHANGED
        and ef1_delta <= one_active_delta + 1e-12
    )
    return {
        "passed": passed,
        "mode": mode,
        "thresholds": {
            "score_abs_delta_kcal_mol": SCORE_TOLERANCE,
            "score_fraction_required": MIN_SCORE_FRACTION,
            "max_score_delta_kcal_mol": MAX_SCORE_TOLERANCE,
            "top1_members_changed_max": MAX_TOP1_MEMBERS_CHANGED,
            "ef1_delta_max_one_active_equivalent": one_active_delta,
        },
        "observed": {
            "ligands_compared": len(ref_scores),
            "score_fraction_within_tolerance": fraction_within,
            "max_score_delta_kcal_mol": max_delta,
            "top1_members_changed": changed_top1,
            "ref_ef1": ref_ef1,
            "cand_ef1": cand_ef1,
            "ef1_delta": ef1_delta,
        },
    }
