"""Fail-closed PoseBusters validation for docked ligand poses."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Core checks emitted by PoseBusters 0.6.5's ``dock`` profile. The profile's
# full report also includes status flags for absent reference ligands and
# optional cofactors; those remain visible in ``checks`` but are not pose gates.
REQUIRED_DOCK_CHECKS = frozenset(
    {
        "mol_pred_loaded",
        "mol_cond_loaded",
        "sanitization",
        "inchi_convertible",
        "all_atoms_connected",
        "no_radicals",
        "bond_lengths",
        "bond_angles",
        "internal_steric_clash",
        "aromatic_ring_flatness",
        "non-aromatic_ring_non-flatness",
        "double_bond_flatness",
        "internal_energy",
        "protein-ligand_maximum_distance",
        "minimum_distance_to_protein",
        "volume_overlap_with_protein",
    }
)


@dataclass(frozen=True)
class PoseBustersReport:
    """Structured, non-fabricated PoseBusters output."""

    passed: bool | None
    checks: dict[str, bool | None]
    error: str | None = None
    raw_table: Any = None


def _check_value(value: Any) -> bool | None:
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    return value if isinstance(value, bool) else None


def run_posebusters(
    docked_sdf: str | Path,
    receptor_pdb: str | Path,
    *,
    config: str | dict[str, Any] = "dock",
    max_workers: int | None = 0,
) -> PoseBustersReport:
    """Run PoseBusters using the docked ligand SDF and receptor PDB.

    PoseBusters 0.6.5 exposes ``PoseBusters.bust``; newer wrappers may expose
    ``bust_table``. This function uses the installed class API and returns every
    boolean result column. Exceptions are represented as errors, never as fake
    passes.
    """
    sdf_path = Path(docked_sdf)
    receptor_path = Path(receptor_pdb)
    if not sdf_path.is_file():
        raise FileNotFoundError(f"docked SDF does not exist: {sdf_path}")
    if not receptor_path.is_file():
        raise FileNotFoundError(f"receptor PDB does not exist: {receptor_path}")

    try:
        from posebusters import PoseBusters

        buster = PoseBusters(config=config, max_workers=max_workers)
        table = buster.bust(sdf_path, mol_cond=receptor_path, full_report=True)
        if table is None or len(table.index) == 0:
            return PoseBustersReport(
                passed=None,
                checks={},
                error="PoseBusters returned an empty result table",
                raw_table=table,
            )
        row = table.iloc[0]
        checks: dict[str, bool | None] = {}
        for name, value in row.items():
            checked = _check_value(value)
            if checked is not None:
                checks[str(name)] = checked
        if not checks:
            return PoseBustersReport(
                passed=None,
                checks={},
                error="PoseBusters result contained no boolean checks",
                raw_table=table,
            )
        missing = sorted(REQUIRED_DOCK_CHECKS - checks.keys())
        undefined = sorted(name for name in REQUIRED_DOCK_CHECKS if checks.get(name) is None)
        if missing or undefined:
            details = []
            if missing:
                details.append(f"missing required checks: {', '.join(missing)}")
            if undefined:
                details.append(f"undefined required checks: {', '.join(undefined)}")
            return PoseBustersReport(
                passed=None,
                checks=checks,
                error="PoseBusters did not provide a complete dock-profile result (" + "; ".join(details) + ")",
                raw_table=table,
            )
        return PoseBustersReport(
            passed=all(checks[name] is True for name in REQUIRED_DOCK_CHECKS),
            checks=checks,
            raw_table=table,
        )
    except Exception as exc:  # noqa: BLE001 - expose the error as a failed check to the caller
        return PoseBustersReport(
            passed=None,
            checks={},
            error=f"{type(exc).__name__}: {exc}",
        )
