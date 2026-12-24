#!/usr/bin/env python3
"""Prepare the official ESR_antago Stage 3 tiny fixture.

All generated data belongs under data/ (ignored by Git). The source is the
official LIT-PCBA full_data.tgz archive and the official RCSB 3ERT PDB file.
No docking scores are generated here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

from rdkit import Chem
from rdkit.Chem import AllChem

ARCHIVE_URL = "https://drugdesign.unistra.fr/LIT-PCBA/Files/full_data.tgz"
ARCHIVE_SHA256 = "93467a5b2a51d303ae7a5e84aa66aae7f371e0502adb006d24aa68905b2b9a7d"
PDB_URL = "https://files.rcsb.org/download/3ERT.pdb"
PDB_SHA256 = "9810b43b6956ef1d85d0e3760a1c24189d58f0ea956820927549b56e7f44b5f3"
N_ACTIVE = 25
N_INACTIVE = 25


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, destination: Path, expected: str) -> None:
    if destination.exists() and sha256(destination) == expected:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "DockSeal-stage3/1.0"})
    with urllib.request.urlopen(request, timeout=120) as source, destination.open("wb") as out:
        shutil.copyfileobj(source, out)
    actual = sha256(destination)
    if actual != expected:
        raise RuntimeError(f"SHA-256 mismatch for {destination}: {actual} != {expected}")


def extract_labels(archive: Path, raw: Path) -> tuple[Path, Path]:
    active = raw / "ESR1_ant" / "actives.smi"
    inactive = raw / "ESR1_ant" / "inactives.smi"
    if not active.exists() or not inactive.exists():
        with tarfile.open(archive, "r:gz") as tar:
            members = {"ESR1_ant/actives.smi", "ESR1_ant/inactives.smi"}
            tar.extractall(raw, members=[m for m in tar.getmembers() if m.name in members])
    if not active.exists() or not inactive.exists():
        raise RuntimeError("official archive lacks ESR1_ant label files")
    return active, inactive


def read_rows(path: Path, label: str, limit: int) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        fields = line.split()
        if len(fields) < 2:
            raise ValueError(f"malformed {path}:{line_number}")
        smiles, sid = fields[0], fields[1]
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            raise ValueError(f"invalid SMILES {path}:{line_number} SID={sid}")
        rows.append({"label": label, "smiles": smiles, "sid": sid})
        if len(rows) == limit:
            break
    return rows


def make_fixture(active: Path, inactive: Path, out: Path) -> tuple[Path, Path, list[dict[str, str]]]:
    rows = read_rows(active, "active", N_ACTIVE) + read_rows(inactive, "inactive", N_INACTIVE)
    out.mkdir(parents=True, exist_ok=True)
    sdf_path = out / "ligands.sdf"
    writer = Chem.SDWriter(str(sdf_path))
    for index, row in enumerate(rows, 1):
        mol = Chem.AddHs(Chem.MolFromSmiles(row["smiles"]))
        seed = 20261224 + index
        if AllChem.EmbedMolecule(mol, randomSeed=seed, useRandomCoords=False) != 0:
            raise RuntimeError(f"3D embedding failed for {row['sid']}")
        AllChem.UFFOptimizeMolecule(mol, maxIters=200)
        ligand_id = f"{row['label']}_{index if row['label'] == 'active' else index - N_ACTIVE:03d}_{row['sid']}"
        mol.SetProp("ligand_id", ligand_id)
        mol.SetProp("label", row["label"])
        mol.SetProp("source_sid", row["sid"])
        mol.SetProp("source_smiles", row["smiles"])
        writer.write(mol)
        row["ligand_id"] = ligand_id
    writer.close()
    (out / "ligands.json").write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return sdf_path, out / "ligands.json", rows


def receptor_from_pdb(source: Path, out: Path) -> tuple[Path, tuple[float, float, float], int]:
    oht: list[tuple[float, float, float]] = []
    protein_lines: list[str] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.startswith(("ATOM  ", "HETATM")) and line[12:16].strip() and line[17:20].strip() == "OHT":
            try:
                oht.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
            except ValueError as exc:
                raise RuntimeError("cannot parse OHT coordinates") from exc
        if line.startswith("ATOM  ") and line[21].strip() == "A":
            protein_lines.append(line)
    if not oht or not protein_lines:
        raise RuntimeError("3ERT must contain OHT and protein chain A")
    center = tuple(sum(point[i] for point in oht) / len(oht) for i in range(3))
    receptor_pdb = out / "receptor_chainA.pdb"
    receptor_pdb.write_text("\n".join(protein_lines) + "\nEND\n", encoding="utf-8")
    return receptor_pdb, center, len(oht)


def run_meeko(receptor_pdb: Path, center: tuple[float, float, float], out: Path) -> tuple[Path, Path]:
    base = out / "receptor"
    # Use the installed official Meeko CLI executable, not OpenBabel.
    cli = shutil.which("mk_prepare_receptor.py")
    if cli is None:
        cli = str(Path(sys.executable).with_name("mk_prepare_receptor.py"))
    subprocess.run([cli, "--read_pdb", str(receptor_pdb), "-o", str(base), "-p", str(out / "receptor.pdbqt"), "--allow_bad_res", "--default_altloc", "A", "--box_center", *map(str, center), "--box_size", "20", "20", "20", "-v", str(out / "box.txt")], check=True)
    ligand_dir = out / "ligands_pdbqt"
    ligand_dir.mkdir(exist_ok=True)
    lig_cli = shutil.which("mk_prepare_ligand.py") or str(Path(sys.executable).with_name("mk_prepare_ligand.py"))
    for mol_index, mol in enumerate(Chem.SDMolSupplier(str(out / "ligands.sdf"), removeHs=False), 1):
        if mol is None:
            raise RuntimeError(f"invalid fixture molecule at SDF record {mol_index}")
        tmp = out / f"_ligand_{mol_index:03d}.sdf"
        writer = Chem.SDWriter(str(tmp))
        writer.write(mol)
        writer.close()
        ligand_id = mol.GetProp("ligand_id")
        subprocess.run([lig_cli, "-i", str(tmp), "-o", str(ligand_dir / f"{ligand_id}.pdbqt"), "--charge_model", "gasteiger", "--add_index_map"], check=True, stdout=subprocess.DEVNULL)
        tmp.unlink()
    return out / "receptor.pdbqt", out / "box.txt"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=Path("data/stage3_tiny"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/stage3_raw"))
    args = parser.parse_args()
    raw = args.raw_dir
    out = args.data_dir
    raw.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    archive = raw / "full_data.tgz"
    pdb = raw / "3ERT.pdb"
    download(ARCHIVE_URL, archive, ARCHIVE_SHA256)
    download(PDB_URL, pdb, PDB_SHA256)
    active, inactive = extract_labels(archive, raw)
    sdf, ligand_json, rows = make_fixture(active, inactive, out)
    receptor_pdb, center, oht_atoms = receptor_from_pdb(pdb, out)
    receptor_pdbqt, box = run_meeko(receptor_pdb, center, out)
    manifest = {"source": {"lit_pcba_url": ARCHIVE_URL, "lit_pcba_archive_sha256": sha256(archive), "active_sha256": sha256(active), "inactive_sha256": sha256(inactive), "rcsb_url": PDB_URL, "rcsb_3ert_pdb_sha256": sha256(pdb)}, "target": {"dataset_label": "ESR_antago", "archive_target_dir": "ESR1_ant", "molecular_class": "human estrogen receptor alpha (ESR1) antagonist benchmark", "pdb_id": "3ERT", "protein_chain": "A", "ligand": "OHT / 4-hydroxytamoxifen", "oht_atom_count": oht_atoms, "co_crystal_center_angstrom": list(center), "resolution_angstrom": 1.90}, "fixture": {"count": len(rows), "active": N_ACTIVE, "inactive": N_INACTIVE, "sdf_sha256": sha256(sdf), "ligands_json_sha256": sha256(ligand_json), "receptor_pdb_sha256": sha256(receptor_pdb), "receptor_pdbqt_sha256": sha256(receptor_pdbqt), "box_file_sha256": sha256(box), "box_size_angstrom": [20.0, 20.0, 20.0], "no_scores_generated": True}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
