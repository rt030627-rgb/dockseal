"""Benchmark metrics computed from scored ligand records.

The public entry point is :func:`calculate_metrics`.  A record is a mapping
with a unique string ``ligand_id``, numeric ``best_affinity_kcal_mol`` (or
that key nested under ``docking``), boolean ``active`` (``is_active`` is also
accepted), and, for molecular-weight/fingerprint metrics, numeric
``molecular_weight`` and a SMILES string in ``smiles``.  Nested
``descriptors.molecular_weight`` and ``canonical_smiles`` are accepted too.

Scores are ranked ascending (more negative affinity is better), using
``round(score, 2)`` followed by ``ligand_id``. ROC-AUC uses the same rounded
score contract and awards half credit to ties. Every metric is represented by
an object containing ``value`` (a float or ``None``), ``reason`` (``None`` for
a defined metric), and ``population``. This makes insufficient or invalid
metric populations explicit rather than silently producing a number.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

_SCORE_KEY = "best_affinity_kcal_mol"
_ALPHA = 20.0


def _undefined(reason: str, population: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"value": None, "reason": reason, "population": dict(population or {})}


def _defined(value: float, population: Mapping[str, Any]) -> dict[str, Any]:
    return {"value": float(value), "reason": None, "population": dict(population)}


def _score(record: Mapping[str, Any]) -> float | None:
    value: Any = record.get(_SCORE_KEY)
    docking = record.get("docking")
    if value is None and isinstance(docking, Mapping):
        value = docking.get(_SCORE_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _active(record: Mapping[str, Any]) -> bool | None:
    value = record.get("active", record.get("is_active"))
    return value if isinstance(value, bool) else None


def _smiles(record: Mapping[str, Any]) -> str | None:
    value: Any = record.get("smiles", record.get("canonical_smiles"))
    if value is None and isinstance(record.get("structure"), Mapping):
        value = record["structure"].get("smiles")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _molecular_weight(record: Mapping[str, Any]) -> float | None:
    value: Any = record.get("molecular_weight", record.get("mw"))
    descriptors = record.get("descriptors")
    if value is None and isinstance(descriptors, Mapping):
        value = descriptors.get("molecular_weight", descriptors.get("mw"))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value > 0 else None


def _validate_and_rank(records: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    rows = list(records)
    if any(not isinstance(row, Mapping) for row in rows):
        raise TypeError("records must contain mappings")
    seen: set[str] = set()
    scored: list[tuple[float, str, Mapping[str, Any]]] = []
    for row in rows:
        ligand_id = row.get("ligand_id")
        if not isinstance(ligand_id, str) or not ligand_id:
            raise ValueError("every record must contain a non-empty ligand_id")
        if ligand_id in seen:
            raise ValueError(f"ligand_id must be unique: {ligand_id}")
        seen.add(ligand_id)
        score = _score(row)
        if score is not None:
            scored.append((round(score, 2), ligand_id, row))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [row for _, _, row in scored]


def _labelled(rows: Iterable[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], str | None]:
    rows = list(rows)
    if not rows:
        return [], "no scored records"
    if any(_active(row) is None for row in rows):
        return [], "active label is missing or not boolean"
    if not any(_active(row) for row in rows):
        return [], "no active records"
    if all(_active(row) for row in rows):
        return [], "no inactive records"
    return rows, None


def _ef_at_cutoff(rows: list[Mapping[str, Any]], cutoff: int) -> dict[str, Any]:
    rows, reason = _labelled(rows)
    if reason:
        return _undefined(reason, {"n": len(rows), "cutoff": cutoff})
    n = len(rows)
    active_n = sum(bool(_active(row)) for row in rows)
    hits = sum(bool(_active(row)) for row in rows[:cutoff])
    return _defined(hits * n / (cutoff * active_n), {"n": n, "actives": active_n, "cutoff": cutoff, "hits": hits})


def _ef1(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    return _ef_at_cutoff(rows, max(1, math.floor(0.01 * len(rows))))


def _ef5(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    return _ef_at_cutoff(rows, max(1, math.floor(0.05 * len(rows))))


def _roc_auc(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    rows, reason = _labelled(rows)
    if reason:
        return _undefined(reason, {"n": len(rows)})
    positives = [row for row in rows if _active(row)]
    negatives = [row for row in rows if not _active(row)]
    pairs = 0.0
    for positive in positives:
        p_score = round(_score(positive), 2)
        for negative in negatives:
            n_score = round(_score(negative), 2)
            pairs += 1.0 if p_score < n_score else 0.5 if p_score == n_score else 0.0
    return _defined(pairs / (len(positives) * len(negatives)), {"n": len(rows), "actives": len(positives), "inactives": len(negatives)})


def _bedroc(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    rows, reason = _labelled(rows)
    if reason:
        return _undefined(reason, {"n": len(rows), "alpha": _ALPHA})
    from rdkit.ML.Scoring.Scoring import CalcBEDROC

    n = len(rows)
    active_n = sum(bool(_active(row)) for row in rows)
    score = CalcBEDROC([[bool(_active(row))] for row in rows], 0, _ALPHA)
    return _defined(score, {"n": n, "actives": active_n, "alpha": _ALPHA})


def _correlation(rows: list[Mapping[str, Any]], *, spearman: bool) -> dict[str, Any]:
    pairs = [(float(_score(row)), _molecular_weight(row)) for row in rows]
    pairs = [(score, mw) for score, mw in pairs if mw is not None]
    population = {"n": len(pairs), "metric": "spearman" if spearman else "pearson"}
    if len(pairs) < 2:
        return _undefined("fewer than two records with molecular weight", population)
    x = [pair[0] for pair in pairs]
    y = [pair[1] for pair in pairs]
    if spearman:
        def ranks(values: list[float]) -> list[float]:
            ordered = sorted(enumerate(values), key=lambda item: item[1])
            result = [0.0] * len(values)
            index = 0
            while index < len(ordered):
                end = index + 1
                while end < len(ordered) and ordered[end][1] == ordered[index][1]:
                    end += 1
                rank = (index + 1 + end) / 2.0
                for position in range(index, end):
                    result[ordered[position][0]] = rank
                index = end
            return result
        x, y = ranks(x), ranks(y)
    x_mean, y_mean = sum(x) / len(x), sum(y) / len(y)
    numerator = sum((a - x_mean) * (b - y_mean) for a, b in zip(x, y))
    x_var = sum((a - x_mean) ** 2 for a in x)
    y_var = sum((b - y_mean) ** 2 for b in y)
    if x_var == 0.0 or y_var == 0.0:
        return _undefined("zero variance", population)
    return _defined(numerator / math.sqrt(x_var * y_var), population)


def _null_1_mw(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    eligible = [row for row in rows if _molecular_weight(row) is not None]
    eligible.sort(key=lambda row: (-_molecular_weight(row), str(row["ligand_id"])))
    result = _ef1(eligible)
    result["population"].update({"selection": "descending molecular weight, then ligand_id", "input_n": len(rows), "evaluable_n": len(eligible)})
    return result


def _null_2_fingerprint(rows: list[Mapping[str, Any]], known_active_ligand_id: str | None) -> dict[str, Any]:
    from rdkit import Chem, DataStructs
    from rdkit.Chem import AllChem

    active_rows = [row for row in rows if _active(row) is True and _smiles(row) is not None]
    if not active_rows:
        return _undefined("no active record with a valid SMILES for reference selection", {"input_n": len(rows), "selection": "known_active_ligand_id or lexicographically first eligible active"})
    if known_active_ligand_id is not None:
        reference = next((row for row in active_rows if row["ligand_id"] == known_active_ligand_id), None)
        if reference is None:
            return _undefined("known_active_ligand_id is not an eligible active", {"input_n": len(rows), "selection": known_active_ligand_id})
        selection = known_active_ligand_id
    else:
        reference = min(active_rows, key=lambda row: str(row["ligand_id"]))
        selection = str(reference["ligand_id"])
    reference_molecule = Chem.MolFromSmiles(_smiles(reference))
    if reference_molecule is None:
        return _undefined("reference SMILES is invalid", {"input_n": len(rows), "selection": selection})
    ref_fp = AllChem.GetMorganFingerprintAsBitVect(reference_molecule, 2, nBits=2048)
    scored: list[tuple[float, str, Mapping[str, Any]]] = []
    for row in rows:
        if row["ligand_id"] == reference["ligand_id"] or _smiles(row) is None:
            continue
        molecule = Chem.MolFromSmiles(_smiles(row))
        if molecule is None:
            continue
        fp = AllChem.GetMorganFingerprintAsBitVect(molecule, 2, nBits=2048)
        scored.append((float(DataStructs.TanimotoSimilarity(ref_fp, fp)), str(row["ligand_id"]), row))
    scored.sort(key=lambda item: (-round(item[0], 2), item[1]))
    evaluation = [row for _, _, row in scored]
    result = _ef1(evaluation)
    result["population"].update({"selection": selection, "reference_excluded": True, "input_n": len(rows), "evaluable_n": len(evaluation), "reference_ligand_id": str(reference["ligand_id"]), "ranking": "Morgan radius 2, 2048-bit Tanimoto descending, rounded similarity then ligand_id"})
    return result


def calculate_metrics(records: Iterable[Mapping[str, Any]], known_active_ligand_id: str | None = None) -> dict[str, Any]:
    """Calculate all Stage 3 metrics from actual scored records.

    ``known_active_ligand_id`` controls Null-2 reference selection.  If omitted,
    the lexicographically first eligible active is selected and reported.
    """
    rows = _validate_and_rank(records)
    return {
        "population": {"scored_n": len(rows), "ranking": "score rounded to 2 decimals ascending, then ligand_id"},
        "ef1": _ef1(rows),
        "ef5": _ef5(rows),
        "roc_auc": _roc_auc(rows),
        "bedroc_alpha_20": _bedroc(rows),
        "score_mw_pearson": _correlation(rows, spearman=False),
        "score_mw_spearman": _correlation(rows, spearman=True),
        "null_1_mw_ef1": _null_1_mw(rows),
        "null_2_morgan_tanimoto_ef1": _null_2_fingerprint(rows, known_active_ligand_id),
    }


compute_metrics = calculate_metrics
