from __future__ import annotations

import json
from pathlib import Path

import pytest

from dockseal.pipeline import _ligands
from dockseal.security import ConfigurationError


def test_ligand_json_array_labels_are_normalized(tmp_path: Path) -> None:
    path = tmp_path / "ligands.json"
    path.write_text(
        json.dumps(
            [
                {"ligand_id": "active-1", "smiles": "CCO", "label": "active"},
                {"ligand_id": "inactive-1", "smiles": "CC", "label": "inactive"},
            ]
        ),
        encoding="utf-8",
    )

    records = _ligands(path, 2)

    assert [record["active"] for record in records] == [True, False]
    assert records[0]["label"] == "active"


def test_ligand_json_rejects_conflicting_boolean_and_label(tmp_path: Path) -> None:
    path = tmp_path / "ligands.json"
    path.write_text(
        json.dumps([{"ligand_id": "x", "smiles": "CCO", "label": "active", "active": False}]),
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="conflicts"):
        _ligands(path, 1)


def test_ligand_json_rejects_unknown_label(tmp_path: Path) -> None:
    path = tmp_path / "ligands.json"
    path.write_text(
        json.dumps([{"ligand_id": "x", "smiles": "CCO", "label": "unknown"}]),
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="active.*inactive"):
        _ligands(path, 1)
