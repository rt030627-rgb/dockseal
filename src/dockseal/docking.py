"""Geometry checks and an isolated Vina docking adapter."""

from __future__ import annotations

import math
import multiprocessing as mp
import queue
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from dockseal.exit_codes import FailureReason, ProcessExitCode

Point3D = Sequence[float]


class BoxSanityError(ValueError):
    """Raised when the proposed docking center lacks receptor heavy atoms."""

    exit_code = ProcessExitCode.CONFIG_INVALID


def count_heavy_atoms_within_radius(
    atom_coordinates: Iterable[Point3D],
    center: Point3D,
    radius: float = 6.0,
) -> int:
    if len(center) != 3 or any(not math.isfinite(value) for value in center):
        raise ValueError("center must contain three finite coordinates")
    if isinstance(radius, bool) or not math.isfinite(radius) or radius <= 0:
        raise ValueError("radius must be a positive finite number")

    radius_squared = radius * radius
    count = 0
    for coordinates in atom_coordinates:
        if len(coordinates) != 3 or any(not math.isfinite(value) for value in coordinates):
            raise ValueError("every atom coordinate must contain three finite values")
        distance_squared = sum((coordinates[index] - center[index]) ** 2 for index in range(3))
        if distance_squared <= radius_squared:
            count += 1
    return count


def validate_box_sanity(
    atom_coordinates: Iterable[Point3D],
    center: Point3D,
    minimum_heavy_atoms: int,
    radius: float = 6.0,
) -> int:
    if (
        isinstance(minimum_heavy_atoms, bool)
        or not isinstance(minimum_heavy_atoms, int)
        or minimum_heavy_atoms < 1
    ):
        raise ValueError("minimum_heavy_atoms must be a positive integer")
    count = count_heavy_atoms_within_radius(atom_coordinates, center, radius)
    if count < minimum_heavy_atoms:
        raise BoxSanityError(
            f"Only {count} receptor heavy atoms fall within {radius:g} A of the box center; "
            f"at least {minimum_heavy_atoms} are required"
        )
    return count


class DockingFailureReason(StrEnum):
    """Machine-readable failure categories for one docking attempt."""

    TIMEOUT = FailureReason.DOCKING_TIMEOUT.value
    EMPTY_OUTPUT = FailureReason.DOCKING_EMPTY_OUTPUT.value
    FAILED = "DOCKING_FAILED"


class DockingError(RuntimeError):
    """A docking attempt failed with an explicit, non-silent reason."""

    def __init__(self, reason: DockingFailureReason, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}")


@dataclass(frozen=True)
class DockingConfig:
    """Parameters passed to one deterministic Vina run."""

    receptor_pdbqt: Path
    center: tuple[float, float, float]
    box_size: tuple[float, float, float]
    cpu: int = 1
    seed: int = 0
    exhaustiveness: int = 8
    n_poses: int = 20
    timeout_seconds: float = 300.0

    def validate(self) -> None:
        if len(self.center) != 3 or any(not math.isfinite(x) for x in self.center):
            raise ValueError("center must contain three finite coordinates")
        if len(self.box_size) != 3 or any(not math.isfinite(x) or x <= 0 for x in self.box_size):
            raise ValueError("box_size must contain three positive finite values")
        if isinstance(self.cpu, bool) or not isinstance(self.cpu, int) or self.cpu < 1:
            raise ValueError("cpu must be a positive integer")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int) or self.seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if (
            isinstance(self.exhaustiveness, bool)
            or not isinstance(self.exhaustiveness, int)
            or isinstance(self.n_poses, bool)
            or not isinstance(self.n_poses, int)
            or self.exhaustiveness < 1
            or self.n_poses < 1
        ):
            raise ValueError("exhaustiveness and n_poses must be positive integers")
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        if not self.receptor_pdbqt.is_file():
            raise FileNotFoundError(f"receptor PDBQT does not exist: {self.receptor_pdbqt}")


@dataclass(frozen=True)
class DockingResult:
    """Raw result from Vina plus the protonated RDKit SDF representation."""

    energy: float
    vina_result_remark: str
    docked_pdbqt: str
    docked_sdf: str


_VINA_REMARK = re.compile(
    r"^REMARK VINA RESULT:\s*"
    r"(?P<energy>[-+]?\d+(?:\.\d+)?(?:[Ee][-+]?\d+)?)\s+.*$",
    re.MULTILINE,
)


def _convert_pdbqt_to_sdf(pdbqt: str) -> str:
    from meeko import PDBQTMolecule, RDKitMolCreate
    from rdkit import Chem

    parsed = PDBQTMolecule(pdbqt, poses_to_read=1)
    molecules = RDKitMolCreate.from_pdbqt_mol(parsed)
    if not molecules or molecules[0] is None:
        raise DockingError(DockingFailureReason.EMPTY_OUTPUT, "Meeko produced no RDKit molecule")
    return Chem.MolToMolBlock(molecules[0]) + "$$$$\n"


def _dock_in_child(config: DockingConfig, ligand_pdbqt: str, result_queue: Any) -> None:
    try:
        from vina import Vina

        vina = Vina(cpu=config.cpu, seed=config.seed, verbosity=0)
        vina.set_receptor(str(config.receptor_pdbqt))
        vina.set_ligand_from_string(ligand_pdbqt)
        vina.compute_vina_maps(center=list(config.center), box_size=list(config.box_size))
        vina.dock(exhaustiveness=config.exhaustiveness, n_poses=config.n_poses)
        # Vina.energies() rounds to three decimals; the backend retains raw energy.
        energies = vina._vina.get_poses_energies(1, 3.0)
        if len(energies) == 0 or not math.isfinite(float(energies[0][0])):
            raise DockingError(DockingFailureReason.EMPTY_OUTPUT, "Vina returned no finite energy")
        pose_data = vina.poses(n_poses=1)
        if isinstance(pose_data, bytes):
            pose_data = pose_data.decode("utf-8")
        if not isinstance(pose_data, str) or not pose_data.strip():
            raise DockingError(DockingFailureReason.EMPTY_OUTPUT, "Vina returned empty pose output")
        match = _VINA_REMARK.search(pose_data)
        if match is None:
            raise DockingError(
                DockingFailureReason.EMPTY_OUTPUT,
                "Vina output lacks a RESULT remark",
            )
        energy = float(energies[0][0])
        sdf = _convert_pdbqt_to_sdf(pose_data)
        result_queue.put(("ok", energy, match.group(0), pose_data, sdf))
    except DockingError as exc:
        result_queue.put(("error", exc.reason.value, exc.detail))
    except Exception as exc:  # noqa: BLE001 - report child-process failures to the caller
        result_queue.put(
            ("error", DockingFailureReason.FAILED.value, f"{type(exc).__name__}: {exc}")
        )


def dock_ligand(ligand_pdbqt: str, config: DockingConfig) -> DockingResult:
    """Dock one prepared ligand in a killable child process.

    The ligand must already be a protonated Meeko-generated PDBQT. The returned
    SDF is reconstructed from the docked PDBQT by Meeko and retains explicit Hs.
    """
    config.validate()
    if not isinstance(ligand_pdbqt, str) or not ligand_pdbqt.strip():
        raise ValueError("ligand_pdbqt must be a non-empty string")
    context = mp.get_context("spawn")
    result_queue = context.Queue()
    process = context.Process(target=_dock_in_child, args=(config, ligand_pdbqt, result_queue))
    process.start()
    try:
        # Consume before join: a large pose can fill the pipe and block child exit.
        message = result_queue.get(timeout=config.timeout_seconds)
    except queue.Empty as exc:
        alive = process.is_alive()
        if alive:
            process.terminate()
        process.join(5)
        result_queue.close()
        raise DockingError(
            DockingFailureReason.TIMEOUT if alive else DockingFailureReason.FAILED,
            f"Vina timed out or exited without a result; child exit code {process.exitcode}",
        ) from exc
    process.join(5)
    if process.is_alive():
        process.terminate()
        process.join(5)
        result_queue.close()
        raise DockingError(DockingFailureReason.FAILED, "Vina child did not exit after its result")
    result_queue.close()
    if message[0] == "error":
        raise DockingError(DockingFailureReason(message[1]), message[2])
    _, energy, remark, pdbqt, sdf = message
    return DockingResult(
        energy=energy,
        vina_result_remark=remark,
        docked_pdbqt=pdbqt,
        docked_sdf=sdf,
    )
