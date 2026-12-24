"""Deterministic, source-target-trained reranking for Stage 6 evaluation."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

FEATURE_NAMES = (
    "vina_score",
    "ligand_efficiency",
    "molecular_weight",
    "logp",
    "heavy_atom_count",
    "posebusters_passed",
    "pocket_center_distance",
)
ALLOWED_TARGETS = frozenset(("TP53", "ESR_antago"))
ALLOWED_DIRECTIONS = frozenset(("TP53->ESR_antago", "ESR_antago->TP53"))
RO5_LIMITS = {"molecular_weight": 500.0, "hbd": 5, "hba": 10, "logp": 5.0}


class RerankError(ValueError):
    """Raised for invalid Stage 6 records or split configuration."""


def _finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RerankError(f"{name} must be numeric and finite")
    result = float(value)
    if not math.isfinite(result):
        raise RerankError(f"{name} must be numeric and finite")
    return result


def _value(row: Mapping[str, object], container: str, *names: str) -> object:
    nested = row.get(container)
    if not isinstance(nested, Mapping):
        raise RerankError(f"record is missing {container}")
    for name in names:
        if name in nested:
            return nested[name]
    raise RerankError(f"record is missing {container}.{names[0]}")


def feature_vector(row: Mapping[str, object]) -> tuple[float, ...]:
    """Return the exact seven model features from one completed docking record."""
    return (
        _finite(_value(row, "docking", "best_affinity_kcal_mol"), "vina_score"),
        _finite(_value(row, "docking", "ligand_efficiency_kcal_mol_ha"), "ligand_efficiency"),
        _finite(_value(row, "descriptors", "molecular_weight", "mw"), "molecular_weight"),
        _finite(_value(row, "descriptors", "logp"), "logp"),
        _finite(_value(row, "descriptors", "heavy_atoms", "heavy_atom_count"), "heavy_atom_count"),
        1.0 if _value(row, "docking", "posebusters_passed") is True else 0.0,
        _finite(_value(row, "docking", "pocket_distance_to_center_A", "pocket_center_distance"), "pocket_center_distance"),
    )


def completed_records(records: Iterable[Mapping[str, object]]) -> list[Mapping[str, object]]:
    """Keep all rows with complete finite docking features, including flagged poses."""
    result = []
    seen: set[str] = set()
    for row in records:
        if not isinstance(row, Mapping):
            raise RerankError("each record must be an object")
        ligand_id = row.get("ligand_id")
        if not isinstance(ligand_id, str) or not ligand_id or ligand_id in seen:
            raise RerankError("completed records require unique nonempty ligand_id values")
        seen.add(ligand_id)
        if not isinstance(row.get("active"), bool):
            raise RerankError("active labels must be boolean")
        try:
            feature_vector(row)
        except RerankError:
            if "docking" not in row:
                continue
            raise
        result.append(row)
    return result


def passes_posebusters(row: Mapping[str, object]) -> bool:
    return _value(row, "docking", "posebusters_passed") is True


def passes_rule_of_five(row: Mapping[str, object]) -> bool:
    descriptors = row.get("descriptors")
    if not isinstance(descriptors, Mapping):
        raise RerankError("record is missing descriptors")
    mw = _finite(descriptors.get("molecular_weight", descriptors.get("mw")), "molecular_weight")
    logp = _finite(descriptors.get("logp"), "logp")
    hbd = _finite(descriptors.get("hbd"), "hbd")
    hba = _finite(descriptors.get("hba"), "hba")
    return mw <= 500.0 and hbd <= 5.0 and hba <= 10.0 and logp <= 5.0


def validate_split(train_target: str, test_target: str) -> str:
    if train_target not in ALLOWED_TARGETS or test_target not in ALLOWED_TARGETS:
        raise RerankError("targets must be TP53 or ESR_antago")
    if train_target == test_target:
        raise RerankError("same-target splits are not allowed")
    direction = f"{train_target}->{test_target}"
    if direction not in ALLOWED_DIRECTIONS:
        raise RerankError("only the two cross-target directions are allowed")
    return direction


def _labels(rows: Sequence[Mapping[str, object]]) -> list[float]:
    labels = []
    for row in rows:
        value = row.get("active")
        if not isinstance(value, bool):
            raise RerankError("active labels must be boolean")
        labels.append(1.0 if value else 0.0)
    return labels


@dataclass(frozen=True)
class Standardization:
    means: tuple[float, ...]
    scales: tuple[float, ...]

    @classmethod
    def fit(cls, rows: Sequence[Mapping[str, object]]) -> Standardization:
        if not rows:
            raise RerankError("cannot standardize an empty training set")
        matrix = [feature_vector(row) for row in rows]
        means = tuple(sum(row[i] for row in matrix) / len(matrix) for i in range(len(FEATURE_NAMES)))
        scales = tuple(
            math.sqrt(sum((row[i] - means[i]) ** 2 for row in matrix) / len(matrix)) or 1.0
            for i in range(len(FEATURE_NAMES))
        )
        return cls(means, scales)

    def transform(self, row: Mapping[str, object]) -> tuple[float, ...]:
        values = feature_vector(row)
        return tuple((value - mean) / scale for value, mean, scale in zip(values, self.means, self.scales))


@dataclass(frozen=True)
class LogisticReranker:
    standardization: Standardization
    coefficients: tuple[float, ...]
    intercept: float

    @classmethod
    def fit(cls, rows: Sequence[Mapping[str, object]], *, steps: int = 2500, learning_rate: float = 0.05, l2: float = 0.01) -> LogisticReranker:
        if not rows:
            raise RerankError("cannot train on an empty source target")
        if steps < 1 or learning_rate <= 0 or l2 < 0:
            raise RerankError("invalid deterministic optimizer parameters")
        standardization = Standardization.fit(rows)
        matrix = [standardization.transform(row) for row in rows]
        labels = _labels(rows)
        weights = [0.0] * len(FEATURE_NAMES)
        intercept = 0.0
        n = float(len(rows))
        for _ in range(steps):
            probabilities = []
            for values in matrix:
                linear = intercept + sum(weight * value for weight, value in zip(weights, values))
                linear = max(-40.0, min(40.0, linear))
                probabilities.append(1.0 / (1.0 + math.exp(-linear)))
            grad_intercept = sum(probability - label for probability, label in zip(probabilities, labels)) / n
            gradients = [
                sum((probability - label) * values[index] for probability, label, values in zip(probabilities, labels, matrix)) / n + l2 * weights[index]
                for index in range(len(FEATURE_NAMES))
            ]
            intercept -= learning_rate * grad_intercept
            weights = [weight - learning_rate * gradient for weight, gradient in zip(weights, gradients)]
        return cls(standardization, tuple(weights), intercept)

    def predict_proba(self, row: Mapping[str, object]) -> float:
        values = self.standardization.transform(row)
        linear = self.intercept + sum(weight * value for weight, value in zip(self.coefficients, values))
        linear = max(-40.0, min(40.0, linear))
        return 1.0 / (1.0 + math.exp(-linear))

    def rank_key(self, row: Mapping[str, object]) -> tuple[float, str]:
        ligand_id = row.get("ligand_id")
        if not isinstance(ligand_id, str):
            raise RerankError("every record needs a ligand_id")
        return (-self.predict_proba(row), ligand_id)
