#!/usr/bin/env python3
"""Prepare receptor files from the structures and hashes in allowlist.json."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import mean
from urllib.request import Request, urlopen


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_verified(url: str, destination: Path, expected_sha256: str) -> None:
    if destination.is_file() and sha256_file(destination) == expected_sha256:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    request = Request(url, headers={"User-Agent": "DockSeal-stage5/1.0"})
    with urlopen(request, timeout=180) as response, part.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    actual = sha256_file(part)
    if actual != expected_sha256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"RCSB coordinate SHA-256 mismatch: {actual} != {expected_sha256}")
    os.replace(part, destination)


def extract_pocket_and_receptor(source: Path, target: dict[str, object], receptor_path: Path) -> tuple[int, tuple[float, float, float]]:
    lines = source.read_text(encoding="ascii").splitlines()
    ligand_atoms: list[tuple[float, float, float]] = []
    protein_lines: list[str] = []
    ligand_code = str(target["ligand_code"])
    ligand_chain = str(target["ligand_auth_chain"])
    ligand_residue_number = int(target["ligand_residue_number"])
    protein_chain = str(target["protein_chain"])
    for line in lines:
        if line.startswith("HETATM"):
            residue_number = int(line[22:26])
            element = line[76:78].strip().upper()
            if (
                line[17:20].strip() == ligand_code
                and line[21].strip() == ligand_chain
                and residue_number == ligand_residue_number
                and line[16] in (" ", "A")
                and element not in ("H", "D")
            ):
                ligand_atoms.append(tuple(float(line[index : index + 8]) for index in (30, 38, 46)))
        if line.startswith("ATOM  ") and line[21].strip() == protein_chain:
            protein_lines.append(line)
    expected_atom_count = int(target["ligand_atom_count"])
    if len(ligand_atoms) != expected_atom_count:
        raise RuntimeError(f"Expected {expected_atom_count} co-crystal ligand heavy atoms, found {len(ligand_atoms)}")
    if not protein_lines:
        raise RuntimeError(f"No ATOM records found for auth protein chain {protein_chain}")
    center = tuple(mean(point[axis] for point in ligand_atoms) for axis in range(3))
    expected_center = tuple(float(value) for value in target["box_center"])
    if len(expected_center) != 3 or any(not math.isclose(left, right, abs_tol=1e-5) for left, right in zip(center, expected_center)):
        raise RuntimeError(f"Co-crystal ligand center {center} does not match allowlist {expected_center}")
    receptor_path.parent.mkdir(parents=True, exist_ok=True)
    receptor_path.write_text("\n".join(protein_lines) + "\nEND\n", encoding="ascii")
    return len(ligand_atoms), center


def prepare_meeko(receptor_pdb: Path, target: dict[str, object], output_dir: Path) -> tuple[Path, Path, str]:
    receptor_base = output_dir / "receptor"
    receptor_pdbqt = output_dir / "receptor.pdbqt"
    box_file = output_dir / "box.txt"
    center = tuple(float(value) for value in target["box_center"])
    size = tuple(float(value) for value in target["box_size"])
    if len(size) != 3 or any(value <= 0 for value in size):
        raise RuntimeError("Allowlist box_size must contain three positive values")
    cli = Path(sys.executable).with_name("mk_prepare_receptor.py")
    if not cli.is_file():
        located = shutil.which("mk_prepare_receptor.py")
        if located is None:
            raise RuntimeError("mk_prepare_receptor.py is not installed")
        cli = Path(located)
    command = [
        str(cli),
        "--read_pdb",
        str(receptor_pdb),
        "-o",
        str(receptor_base),
        "-p",
        str(receptor_pdbqt),
        "--allow_bad_res",
        "--default_altloc",
        "A",
        "--box_center",
        *map(str, center),
        "--box_size",
        *map(str, size),
        "-v",
        str(box_file),
    ]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    diagnostics = "\n".join(part.strip() for part in (completed.stdout, completed.stderr) if part.strip())
    return receptor_pdbqt, box_file, diagnostics


def prepare_target(target: dict[str, object], raw_dir: Path, output_dir: Path) -> dict[str, object]:
    pdb_id = str(target["pdb_id"])
    source = raw_dir / f"{pdb_id}.pdb"
    coordinate_sha256 = str(target["rcsb_coordinate_sha256"])
    download_verified(str(target["rcsb_coordinate_url"]), source, coordinate_sha256)
    target_dir = output_dir / str(target["target_id"])
    receptor_pdb = target_dir / "receptor_chainA.pdb"
    ligand_atom_count, center = extract_pocket_and_receptor(source, target, receptor_pdb)
    receptor_pdbqt, box_file, diagnostics = prepare_meeko(receptor_pdb, target, target_dir)
    receptor_pdb_sha256 = sha256_file(receptor_pdb)
    receptor_pdbqt_sha256 = sha256_file(receptor_pdbqt)
    expected_receptor_sha256 = str(target["receptor_pdb_sha256"])
    expected_receptor_pdbqt_sha256 = str(target["receptor_pdbqt_sha256"])
    if receptor_pdb_sha256 != expected_receptor_sha256:
        raise RuntimeError(f"Prepared receptor PDB SHA-256 mismatch for {target['target_id']}")
    if receptor_pdbqt_sha256 != expected_receptor_pdbqt_sha256:
        raise RuntimeError(f"Prepared receptor PDBQT SHA-256 mismatch for {target['target_id']}")
    manifest = {
        "target_id": target["target_id"],
        "pdb_id": pdb_id,
        "rcsb_coordinate_url": target["rcsb_coordinate_url"],
        "rcsb_coordinate_sha256": coordinate_sha256,
        "ligand_code": target["ligand_code"],
        "ligand_auth_chain": target["ligand_auth_chain"],
        "ligand_residue_number": target["ligand_residue_number"],
        "ligand_atom_count": ligand_atom_count,
        "co_crystal_center_angstrom": list(center),
        "box_size_angstrom": target["box_size"],
        "receptor_pdb_sha256": receptor_pdb_sha256,
        "receptor_pdbqt_sha256": receptor_pdbqt_sha256,
        "box_file_sha256": sha256_file(box_file),
        "meeko_diagnostics": diagnostics,
    }
    (target_dir / "structure_manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allowlist", type=Path, default=Path("allowlist.json"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/stage5_raw/structures"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/stage5_targets"))
    args = parser.parse_args()
    allowlist = json.loads(args.allowlist.read_text(encoding="utf-8"))
    targets = allowlist.get("targets")
    if not isinstance(targets, list):
        raise TypeError("allowlist targets must be a list")
    results = {str(target["target_id"]): prepare_target(target, args.raw_dir, args.data_dir) for target in targets}
    print(json.dumps(results, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
