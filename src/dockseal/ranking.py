"""Deterministic ligand ranking with an explicit rounded-score tie-breaker."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

SCORE_KEY = "best_affinity_kcal_mol"


def _score(record: Mapping[str, Any]) -> float:
    value: Any = record.get(SCORE_KEY)
    docking = record.get("docking")
    if value is None and isinstance(docking, Mapping):
        value = docking.get(SCORE_KEY)
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise TypeError(f"record must contain a numeric {SCORE_KEY}")
    score = float(value)
    if not math.isfinite(score):
        raise ValueError(f"{SCORE_KEY} must be finite")
    return score


def rank_ligands(
    records: Iterable[Mapping[str, Any]],
    score_rounding_decimals: int = 2,
) -> list[Mapping[str, Any]]:
    if (
        isinstance(score_rounding_decimals, bool)
        or not isinstance(score_rounding_decimals, int)
        or score_rounding_decimals < 0
    ):
        raise ValueError("score_rounding_decimals must be a non-negative integer")

    rows = list(records)
    seen_ids: set[str] = set()
    keyed_rows: list[tuple[float, str, Mapping[str, Any]]] = []
    for record in rows:
        ligand_id = record.get("ligand_id")
        if not isinstance(ligand_id, str) or not ligand_id:
            raise ValueError("every record must contain a non-empty ligand_id")
        if ligand_id in seen_ids:
            raise ValueError(f"ligand_id must be unique: {ligand_id}")
        seen_ids.add(ligand_id)
        keyed_rows.append((round(_score(record), score_rounding_decimals), ligand_id, record))

    keyed_rows.sort(key=lambda item: (item[0], item[1]))
    return [record for _, _, record in keyed_rows]
