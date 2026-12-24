from __future__ import annotations

import pytest

from dockseal.metrics import calculate_metrics


def rows() -> list[dict[str, object]]:
    return [
        {"ligand_id": "a", "best_affinity_kcal_mol": -9.004, "active": True, "molecular_weight": 300.0, "smiles": "CCO"},
        {"ligand_id": "b", "best_affinity_kcal_mol": -8.999, "active": False, "molecular_weight": 200.0, "smiles": "CC"},
        {"ligand_id": "c", "best_affinity_kcal_mol": -8.0, "active": True, "molecular_weight": 250.0, "smiles": "CCC"},
        {"ligand_id": "d", "best_affinity_kcal_mol": -7.0, "active": False, "molecular_weight": 400.0, "smiles": "CCCC"},
    ]


def test_known_metrics_and_floor_cutoffs() -> None:
    result = calculate_metrics(rows(), known_active_ligand_id="a")
    assert result["population"]["ranking"].startswith("score rounded")
    assert result["ef1"]["population"]["cutoff"] == 1
    assert result["ef1"]["value"] == 2.0
    assert result["ef5"]["population"]["cutoff"] == 1
    assert result["ef5"]["value"] == 2.0
    assert result["roc_auc"]["value"] == 0.625
    assert result["score_mw_pearson"]["value"] > 0
    assert result["score_mw_spearman"]["value"] > 0
    assert result["null_1_mw_ef1"]["population"]["selection"].startswith("descending molecular weight")
    assert result["null_2_morgan_tanimoto_ef1"]["population"]["reference_excluded"] is True
    assert result["null_2_morgan_tanimoto_ef1"]["population"]["evaluable_n"] == 3


def test_rounded_score_tie_is_deterministic() -> None:
    records = rows()
    records[0]["ligand_id"] = "z"
    records[1]["ligand_id"] = "a"
    result = calculate_metrics(records)
    assert result["ef1"]["population"]["hits"] == 0


def test_roc_auc_awards_half_credit_for_rounded_score_ties() -> None:
    records = [
        {"ligand_id": "active", "best_affinity_kcal_mol": -7.001, "active": True},
        {"ligand_id": "inactive", "best_affinity_kcal_mol": -7.004, "active": False},
    ]
    assert calculate_metrics(records)["roc_auc"]["value"] == 0.5


def test_null_1_descending_mw_is_positive_for_perfect_negative_score_mw_correlation() -> None:
    records = [
        {
            "ligand_id": f"ligand-{index:03d}",
            "best_affinity_kcal_mol": -float(index),
            "active": index == 99,
            "molecular_weight": 200.0 + index,
            "smiles": "C",
        }
        for index in range(100)
    ]
    result = calculate_metrics(records)
    assert result["score_mw_pearson"]["value"] == pytest.approx(-1.0)
    assert result["null_1_mw_ef1"]["value"] > 0.0


def test_undefined_metrics_are_null_with_reasons() -> None:
    result = calculate_metrics([
        {"ligand_id": "only", "best_affinity_kcal_mol": -7.0, "active": True},
    ])
    for name in ("roc_auc", "bedroc_alpha_20", "score_mw_pearson", "score_mw_spearman"):
        assert result[name]["value"] is None
        assert result[name]["reason"]
    assert result["null_2_morgan_tanimoto_ef1"]["value"] is None
    assert result["null_2_morgan_tanimoto_ef1"]["reason"]


def test_empty_population_uses_max_one_cutoff() -> None:
    result = calculate_metrics([])
    assert result["ef5"]["value"] is None
    assert result["ef5"]["population"]["cutoff"] == 1


def test_bedroc_extremes_match_rdkit() -> None:
    for labels, expected in (([True, True, False, False], 1.0), ([False, False, True, True], 0.0)):
        records = [
            {"ligand_id": str(index), "best_affinity_kcal_mol": float(index), "active": active}
            for index, active in enumerate(labels)
        ]
        assert abs(calculate_metrics(records)["bedroc_alpha_20"]["value"] - expected) < 1e-12
