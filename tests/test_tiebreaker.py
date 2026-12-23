from __future__ import annotations

from dockseal.ranking import rank_ligands


def test_rounded_score_tie_uses_ligand_id_and_preserves_raw_score() -> None:
    records = [
        {"ligand_id": "ligand-b", "best_affinity_kcal_mol": -6.4230000},
        {"ligand_id": "ligand-a", "best_affinity_kcal_mol": -6.4230001},
    ]
    ranked = rank_ligands(records, score_rounding_decimals=2)
    assert [record["ligand_id"] for record in ranked] == ["ligand-a", "ligand-b"]
    assert ranked[0]["best_affinity_kcal_mol"] == -6.4230001
    assert ranked[1]["best_affinity_kcal_mol"] == -6.4230000


def test_nested_docking_score_is_supported() -> None:
    records = [
        {"ligand_id": "ligand-b", "docking": {"best_affinity_kcal_mol": -7.0}},
        {"ligand_id": "ligand-a", "docking": {"best_affinity_kcal_mol": -6.0}},
    ]
    assert [record["ligand_id"] for record in rank_ligands(records)] == ["ligand-b", "ligand-a"]
