#!/usr/bin/env python3
"""Download and prepare the complete official LIT-PCBA AVE benchmark inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tarfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

from rdkit import Chem

ARCHIVE_URL = "https://drugdesign.unistra.fr/LIT-PCBA/Files/AVE_unbiased.tgz"
DATASET_URL = "https://drugdesign.unistra.fr/LIT-PCBA/"
ARCHIVE_SHA256 = "031703fec8f155a02a7ea0ffc851c0a6e4d57c489756faf9883e8e63a6918ac1"
TARGETS = {
    "TP53": {"archive_dir": "TP53", "active": 64, "inactive": 3345},
    "ESR_antago": {"archive_dir": "ESR1_ant", "active": 88, "inactive": 3820},
}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_archive(destination: Path) -> None:
    if destination.is_file() and sha256_file(destination) == ARCHIVE_SHA256:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + ".part")
    request = Request(ARCHIVE_URL, headers={"User-Agent": "DockSeal-stage5/1.0"})
    with urlopen(request, timeout=180) as response, part.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    actual = sha256_file(part)
    if actual != ARCHIVE_SHA256:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"AVE archive SHA-256 mismatch: {actual} != {ARCHIVE_SHA256}")
    os.replace(part, destination)


def safe_members(archive: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    members: dict[str, tarfile.TarInfo] = {}
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise RuntimeError(f"Unsafe archive member path: {member.name}")
        if not (member.isfile() or member.isdir()):
            raise RuntimeError(f"Unsupported archive member type: {member.name}")
        if member.name in members:
            raise RuntimeError(f"Duplicate archive member path: {member.name}")
        members[member.name] = member
    return members


def load_smi_rows(
    data: bytes,
    *,
    target_id: str,
    label: str,
    split: str,
    member_name: str,
) -> tuple[list[dict[str, object]], set[str]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError(f"Source file is not UTF-8: {member_name}") from error
    rows: list[dict[str, object]] = []
    canonical_smiles: set[str] = set()
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 2:
            raise RuntimeError(f"Expected SMILES and SID in {member_name}:{line_number}")
        smiles, sid = fields
        molecule = Chem.MolFromSmiles(smiles)
        if molecule is None:
            raise RuntimeError(f"Invalid SMILES in {member_name}:{line_number} SID={sid}")
        canonical = Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True)
        if canonical in canonical_smiles:
            raise RuntimeError(f"Duplicate canonical structure in {target_id}/{label}: {sid}")
        canonical_smiles.add(canonical)
        rows.append(
            {
                "ligand_id": f"{target_id}_{label}_{split}_{sid}",
                "label": label,
                "active": label == "active",
                "smiles": smiles,
                "source_sid": sid,
                "source_split": split,
            }
        )
    return rows, canonical_smiles


def prepare_target(
    archive: tarfile.TarFile,
    members: dict[str, tarfile.TarInfo],
    target_id: str,
    spec: dict[str, object],
    data_dir: Path,
    raw_dir: Path,
) -> dict[str, object]:
    archive_target = str(spec["archive_dir"])
    output_dir = data_dir / target_id
    raw_target_dir = raw_dir / "AVE_unbiased" / archive_target
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_target_dir.mkdir(parents=True, exist_ok=True)
    manifest_files: dict[str, dict[str, object]] = {}
    ligand_rows: list[dict[str, object]] = []
    canonical_by_label: dict[str, set[str]] = {"active": set(), "inactive": set()}
    for label in ("active", "inactive"):
        for split in ("T", "V"):
            member_name = f"{archive_target}/{label}_{split}.smi"
            member = members.get(member_name)
            if member is None or not member.isfile():
                raise RuntimeError(f"Official AVE archive lacks {member_name}")
            source = archive.extractfile(member)
            if source is None:
                raise RuntimeError(f"Cannot read archive member {member_name}")
            data = source.read()
            raw_path = raw_target_dir / f"{label}_{split}.smi"
            raw_path.write_bytes(data)
            rows, canonical = load_smi_rows(
                data,
                target_id=target_id,
                label=label,
                split=split,
                member_name=member_name,
            )
            overlap = canonical_by_label[label].intersection(canonical)
            if overlap:
                raise RuntimeError(f"Canonical structures overlap between T/V for {target_id}/{label}")
            canonical_by_label[label].update(canonical)
            ligand_rows.extend(rows)
            manifest_files[member_name] = {
                "rows": len(rows),
                "sha256": sha256_bytes(data),
                "raw_path": raw_path.as_posix(),
            }
    for label in ("active", "inactive"):
        observed = sum(1 for row in ligand_rows if row["label"] == label)
        expected = int(spec[label])
        if observed != expected:
            raise RuntimeError(f"{target_id} {label} count mismatch: {observed} != {expected}")
    ligand_ids = [str(row["ligand_id"]) for row in ligand_rows]
    if len(ligand_ids) != len(set(ligand_ids)):
        raise RuntimeError(f"Duplicate ligand identifiers in {target_id}")
    output_path = output_dir / "ligands.jsonl"
    with output_path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in ligand_rows:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    active_canonical = canonical_by_label["active"]
    inactive_canonical = canonical_by_label["inactive"]
    manifest: dict[str, object] = {
        "dataset": "LIT-PCBA",
        "target_id": target_id,
        "archive_target_dir": archive_target,
        "source_page_url": DATASET_URL,
        "source_archive_url": ARCHIVE_URL,
        "source_archive_sha256": ARCHIVE_SHA256,
        "combination_rule": "Concatenate the official T and V splits for each label without sampling or filtering.",
        "split_files": manifest_files,
        "expected_counts": {
            "active": int(spec["active"]),
            "inactive": int(spec["inactive"]),
            "total": int(spec["active"]) + int(spec["inactive"]),
        },
        "observed_counts": {
            "active": int(spec["active"]),
            "inactive": int(spec["inactive"]),
            "total": len(ligand_rows),
        },
        "canonical_cross_label_overlap_count": len(active_canonical.intersection(inactive_canonical)),
        "ligand_jsonl_path": output_path.as_posix(),
        "ligand_jsonl_sha256": sha256_file(output_path),
    }
    manifest_path = output_dir / "source_manifest.json"
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    manifest["source_manifest_sha256"] = sha256_file(manifest_path)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path("data/stage5_raw/AVE_unbiased.tgz"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/stage5"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/stage5_raw"))
    args = parser.parse_args()
    download_archive(args.archive)
    if sha256_file(args.archive) != ARCHIVE_SHA256:
        raise RuntimeError("Local AVE archive does not match the pinned SHA-256")
    results: dict[str, object] = {}
    with tarfile.open(args.archive, "r:gz") as archive:
        members = safe_members(archive)
        for target_id, spec in TARGETS.items():
            results[target_id] = prepare_target(archive, members, target_id, spec, args.data_dir, args.raw_dir)
    print(json.dumps(results, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
