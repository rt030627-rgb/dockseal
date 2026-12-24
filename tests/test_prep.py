"""Tests for deterministic ligand preparation."""

import hashlib

from dockseal.exit_codes import FailureReason
from dockseal.prep import derive_ligand_seed, prepare_ligand, rdkit_seed

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def test_seed_matches_runbook_and_handles_large_unsigned_value():
    expected = int(hashlib.sha256(b"987654321:aspirin").hexdigest()[:8], 16)
    assert derive_ligand_seed(987654321, "aspirin") == expected
    assert 0 <= rdkit_seed(expected) < 2_147_483_647


def test_preparation_is_reproducible_and_produces_actual_pdbqt():
    first = prepare_ligand("aspirin", ASPIRIN, 42)
    second = prepare_ligand("aspirin", ASPIRIN, 42)
    assert first.derived_seed == second.derived_seed
    assert first.protonated_ph74_smiles == second.protonated_ph74_smiles
    assert first.pdbqt == second.pdbqt
    assert "REMARK" in first.pdbqt
    assert "ATOM" in first.pdbqt
    assert "TORSDOF" in first.pdbqt


def test_invalid_smiles_reports_ligand_failure_reason():
    from dockseal.prep import PreparationError

    try:
        prepare_ligand("bad", "not a smiles", 1)
    except PreparationError as exc:
        assert exc.reason is FailureReason.LIGAND_SMILES_INVALID
    else:
        raise AssertionError("invalid SMILES unexpectedly prepared")
