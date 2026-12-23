"""Descriptor policy for DockSeal ligand prioritization.

Descriptors are calculated from a canonical neutral molecule. Protonated
structures used for docking are deliberately handled by :mod:`dockseal.prep`.
"""

from __future__ import annotations

from dataclasses import dataclass

from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, Lipinski
from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams
from rdkit.Chem.MolStandardize import rdMolStandardize
from rdkit.Contrib.SA_Score import sascorer

MolInput = str | Chem.Mol


@dataclass(frozen=True)
class DescriptorResult:
    """Policy descriptors calculated from a canonical neutral molecule."""

    canonical_smiles: str
    molecular_weight: float
    logp: float
    hbd: int
    hba: int
    heavy_atoms: int
    pains: bool
    brenk: bool
    sa_score: float

    @property
    def mw(self) -> float:
        return self.molecular_weight

    @property
    def heavy_atom_count(self) -> int:
        return self.heavy_atoms

    @property
    def sa(self) -> float:
        return self.sa_score


class DescriptorError(ValueError):
    """Raised when a molecule cannot be parsed or scored."""


def _as_mol(value: MolInput) -> Chem.Mol:
    if isinstance(value, Chem.Mol):
        mol = Chem.Mol(value)
    elif isinstance(value, str) and value.strip():
        mol = Chem.MolFromSmiles(value)
    else:
        mol = None
    if mol is None or mol.GetNumAtoms() == 0:
        raise DescriptorError("invalid SMILES or empty molecule")
    return mol


def canonical_neutral_molecule(value: MolInput) -> Chem.Mol:
    """Parse and uncharge a molecule, returning a sanitized RDKit molecule."""

    mol = _as_mol(value)
    try:
        mol = rdMolStandardize.Uncharger().uncharge(mol)
        Chem.SanitizeMol(mol)
    except Exception as exc:
        raise DescriptorError(f"molecule normalization failed: {exc}") from exc
    return mol


def canonical_neutral_smiles(value: MolInput) -> str:
    """Return RDKit's deterministic canonical SMILES after neutralization."""

    return Chem.MolToSmiles(canonical_neutral_molecule(value), canonical=True)


def _catalogs() -> tuple[FilterCatalog, FilterCatalog]:
    pains_params = FilterCatalogParams()
    pains_params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS)
    brenk_params = FilterCatalogParams()
    brenk_params.AddCatalog(FilterCatalogParams.FilterCatalogs.BRENK)
    return FilterCatalog(pains_params), FilterCatalog(brenk_params)


_PAINS_CATALOG, _BRENK_CATALOG = _catalogs()


def calculate_descriptors(value: MolInput, *, normalize_neutral: bool = True) -> DescriptorResult:
    """Calculate the descriptor policy for a SMILES string or RDKit molecule.

    By default charges are neutralized before scoring. Set ``normalize_neutral``
    to ``False`` when inspecting a protonation state before normalization, for
    example a carboxylate whose HBD count is zero.
    """

    mol = canonical_neutral_molecule(value) if normalize_neutral else _as_mol(value)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    try:
        return DescriptorResult(
            canonical_smiles=Chem.MolToSmiles(mol, canonical=True),
            molecular_weight=float(Descriptors.MolWt(mol)),
            logp=float(Crippen.MolLogP(mol)),
            hbd=int(Lipinski.NumHDonors(mol)),
            hba=int(Lipinski.NumHAcceptors(mol)),
            heavy_atoms=int(Lipinski.HeavyAtomCount(mol)),
            pains=bool(_PAINS_CATALOG.HasMatch(mol)),
            brenk=bool(_BRENK_CATALOG.HasMatch(mol)),
            sa_score=float(sascorer.calculateScore(mol)),
        )
    except Exception as exc:
        raise DescriptorError(f"descriptor calculation failed: {exc}") from exc


def descriptor_policy(value: MolInput) -> DescriptorResult:
    """Compatibility entry point for the canonical-neutral descriptor policy."""

    return calculate_descriptors(value, normalize_neutral=True)


__all__ = [
    "DescriptorError",
    "DescriptorResult",
    "calculate_descriptors",
    "canonical_neutral_molecule",
    "canonical_neutral_smiles",
    "descriptor_policy",
]
