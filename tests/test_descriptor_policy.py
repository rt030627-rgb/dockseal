"""Tests for the canonical-neutral descriptor policy."""

from dockseal.descriptors import calculate_descriptors, canonical_neutral_smiles

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def test_neutral_aspirin_has_one_hbd():
    result = calculate_descriptors(ASPIRIN)
    assert result.hbd == 1
    assert result.hba == 3
    assert result.heavy_atoms == 13


def test_carboxylate_has_zero_hbd_before_neutralization():
    result = calculate_descriptors("CC(=O)Oc1ccccc1C(=O)[O-]", normalize_neutral=False)
    assert result.hbd == 0


def test_neutralization_is_canonical_and_deterministic():
    assert canonical_neutral_smiles("O=C([O-])c1ccccc1OC(C)=O") == canonical_neutral_smiles(ASPIRIN)
