"""Deterministic ligand preparation for DockSeal docking."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from dimorphite_dl import protonate_smiles
from meeko import MoleculePreparation, PDBQTWriterLegacy
from rdkit import Chem
from rdkit.Chem import AllChem

from dockseal.descriptors import (
    DescriptorError,
    DescriptorResult,
    calculate_descriptors,
    canonical_neutral_smiles,
)
from dockseal.exit_codes import FailureReason


class PreparationError(RuntimeError):
    """A fail-closed preparation error carrying a ligand failure reason."""

    def __init__(self, reason: FailureReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class PreparedLigand:
    """All deterministic artifacts produced for one ligand."""

    ligand_id: str
    global_seed: int
    derived_seed: int
    rdkit_seed: int
    canonical_neutral_smiles: str
    protonated_ph74_smiles: str
    descriptors: DescriptorResult
    pdbqt: str


def derive_ligand_seed(global_seed: int, ligand_id: str) -> int:
    """Derive the specified unsigned 32-bit seed from ``global_seed`` and ID."""

    if isinstance(global_seed, bool) or not isinstance(global_seed, int):
        raise TypeError("global_seed must be an integer")
    if not isinstance(ligand_id, str) or not ligand_id:
        raise ValueError("ligand_id must be a non-empty string")
    return int(hashlib.sha256(f"{global_seed}:{ligand_id}".encode()).hexdigest()[:8], 16)


def rdkit_seed(seed: int) -> int:
    """Map the 32-bit derived seed to RDKit's signed 31-bit seed range.

    The hash-derived value is retained in ``derived_seed``. RDKit's ETKDG
    implementation accepts a signed 32-bit integer, so this deterministic
    modulo mapping avoids overflow while preserving reproducibility.
    """

    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    return seed % 2_147_483_647


def _protonated_smiles(smiles: str) -> str:
    try:
        states = protonate_smiles(
            smiles,
            ph_min=7.4,
            ph_max=7.4,
            precision=0.1,
            max_variants=128,
            validate_output=True,
        )
    except Exception as exc:
        raise PreparationError(
            FailureReason.LIGAND_PROTONATION_FAILED,
            f"Dimorphite-DL failed at pH 7.4: {exc}",
        ) from exc
    valid = sorted({state for state in states if isinstance(state, str) and state})
    if not valid:
        raise PreparationError(
            FailureReason.LIGAND_PROTONATION_FAILED,
            "Dimorphite-DL returned no protonation state",
        )
    return valid[0]


def _embed(protonated_smiles: str, seed: int) -> Chem.Mol:
    mol = Chem.MolFromSmiles(protonated_smiles)
    if mol is None:
        raise PreparationError(FailureReason.LIGAND_SMILES_INVALID, "protonated SMILES is invalid")
    mol = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    params.clearConfs = True
    params.useRandomCoords = False
    try:
        status = AllChem.EmbedMolecule(mol, params)
    except Exception as exc:
        raise PreparationError(
            FailureReason.LIGAND_3D_EMBED_FAILED,
            f"ETKDGv3 embedding failed: {exc}",
        ) from exc
    if status != 0:
        raise PreparationError(
            FailureReason.LIGAND_3D_EMBED_FAILED,
            f"ETKDGv3 embedding returned status {status}",
        )
    try:
        AllChem.UFFOptimizeMolecule(mol, confId=0)
    except Exception as exc:
        raise PreparationError(
            FailureReason.LIGAND_3D_EMBED_FAILED,
            f"3D optimization failed: {exc}",
        ) from exc
    return mol


def _to_pdbqt(mol: Chem.Mol) -> str:
    try:
        setups = MoleculePreparation()(mol)
        if not setups:
            raise ValueError("Meeko produced no molecule setup")
        result = PDBQTWriterLegacy.write_string(setups[0])
        if not isinstance(result, tuple) or len(result) not in (2, 3):
            raise ValueError("unexpected Meeko writer result")
        pdbqt = result[0]
        success = result[1]
        message = result[2] if len(result) == 3 else ""
        if not isinstance(success, bool):
            raise TypeError("unexpected Meeko writer status")
    except Exception as exc:
        raise PreparationError(
            FailureReason.PDBQT_CONVERT_FAILED,
            f"Meeko PDBQT conversion failed: {exc}",
        ) from exc
    if not success:
        raise PreparationError(FailureReason.PDBQT_CONVERT_FAILED, str(message) or "Meeko writer failed")
    if not isinstance(pdbqt, str) or "ATOM" not in pdbqt:
        raise PreparationError(
            FailureReason.PDBQT_CONVERT_FAILED,
            "Meeko returned empty or non-structural PDBQT",
        )
    return pdbqt


def prepare_ligand(ligand_id: str, smiles: str, global_seed: int) -> PreparedLigand:
    """Prepare one ligand deterministically for docking.

    Descriptor values come from the canonical neutral structure. The PDBQT
    comes from the Dimorphite-DL pH 7.4 state with deterministic ETKDGv3 3D
    embedding. No synthetic coordinates or scores are generated.
    """

    if not isinstance(ligand_id, str) or not ligand_id:
        raise ValueError("ligand_id must be a non-empty string")
    if not isinstance(smiles, str) or not smiles.strip():
        raise PreparationError(FailureReason.LIGAND_SMILES_INVALID, "SMILES must be non-empty")
    derived = derive_ligand_seed(global_seed, ligand_id)
    rd_seed = rdkit_seed(derived)
    try:
        neutral = canonical_neutral_smiles(smiles)
        descriptors = calculate_descriptors(smiles, normalize_neutral=True)
    except DescriptorError as exc:
        raise PreparationError(FailureReason.LIGAND_SMILES_INVALID, str(exc)) from exc
    protonated = _protonated_smiles(neutral)
    mol = _embed(protonated, rd_seed)
    return PreparedLigand(
        ligand_id=ligand_id,
        global_seed=global_seed,
        derived_seed=derived,
        rdkit_seed=rd_seed,
        canonical_neutral_smiles=neutral,
        protonated_ph74_smiles=protonated,
        descriptors=descriptors,
        pdbqt=_to_pdbqt(mol),
    )


__all__ = ["PreparationError", "PreparedLigand", "derive_ligand_seed", "prepare_ligand", "rdkit_seed"]
