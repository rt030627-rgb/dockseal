from __future__ import annotations

import types
from pathlib import Path

import pytest

from dockseal.docking import (
    _VINA_REMARK,
    DockingConfig,
    DockingError,
    DockingFailureReason,
    _convert_pdbqt_to_sdf,
    dock_ligand,
)
from dockseal.posebusters_gate import REQUIRED_DOCK_CHECKS, run_posebusters


def test_vina_remark_preserves_unrounded_energy() -> None:
    output = "REMARK VINA RESULT: -7.123456 0.000 0.000\n"
    match = _VINA_REMARK.search(output)
    assert match is not None
    assert float(match.group("energy")) == -7.123456
    assert match.group(0) == output.rstrip("\n")


def test_config_rejects_nonpositive_box_and_missing_receptor(tmp_path: Path) -> None:
    config = DockingConfig(tmp_path / "missing.pdbqt", (0.0, 0.0, 0.0), (0.0, 10.0, 10.0))
    with pytest.raises(ValueError, match="box_size"):
        config.validate()
    config = DockingConfig(tmp_path / "missing.pdbqt", (0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    with pytest.raises(FileNotFoundError):
        config.validate()


def test_empty_ligand_is_rejected(tmp_path: Path) -> None:
    receptor = tmp_path / "receptor.pdbqt"
    receptor.write_text("RECEPTOR\n")
    config = DockingConfig(receptor, (0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    with pytest.raises(ValueError, match="non-empty"):
        dock_ligand("  ", config)


def test_meeko_empty_conversion_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    class EmptyPDBQT:
        def __init__(self, text: str, poses_to_read: int) -> None:
            pass

    class EmptyCreator:
        @classmethod
        def from_pdbqt_mol(cls, parsed: object) -> list[object]:
            return []

    monkeypatch.setitem(__import__("sys").modules, "meeko", types.SimpleNamespace(
        PDBQTMolecule=EmptyPDBQT, RDKitMolCreate=EmptyCreator
    ))
    with pytest.raises(DockingError) as raised:
        _convert_pdbqt_to_sdf("REMARK VINA RESULT: -1.0 0 0\n")
    assert raised.value.reason is DockingFailureReason.EMPTY_OUTPUT


def test_posebusters_reports_each_boolean_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdf = tmp_path / "pose.sdf"
    pdb = tmp_path / "receptor.pdb"
    sdf.write_text("pose")
    pdb.write_text("ATOM\n")

    class FakeTable:
        index = (0,)

        class _Rows:
            def __getitem__(self, index: int) -> object:
                values = {name: True for name in REQUIRED_DOCK_CHECKS}
                values["internal_energy"] = False
                values["mol_true_loaded"] = False
                values["minimum_distance_to_waters"] = False
                values["text"] = "ignored"
                return values

        iloc = _Rows()

    class FakeBuster:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["config"] == "dock"

        def bust(self, *args: object, **kwargs: object) -> FakeTable:
            assert kwargs["full_report"] is True
            return FakeTable()

    monkeypatch.setitem(
        __import__("sys").modules,
        "posebusters",
        types.SimpleNamespace(PoseBusters=FakeBuster),
    )
    report = run_posebusters(sdf, pdb)
    assert report.passed is False
    assert report.checks["internal_energy"] is False
    assert report.checks["mol_true_loaded"] is False
    assert report.checks["minimum_distance_to_waters"] is False
    assert report.error is None


def test_posebusters_ignores_optional_false_flags_but_requires_dock_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdf = tmp_path / "pose.sdf"
    pdb = tmp_path / "receptor.pdb"
    sdf.write_text("pose")
    pdb.write_text("ATOM\n")

    class FakeTable:
        index = (0,)

        class _Rows:
            def __getitem__(self, index: int) -> object:
                return {**{name: True for name in REQUIRED_DOCK_CHECKS}, "mol_true_loaded": False}

        iloc = _Rows()

    class FakeBuster:
        def __init__(self, **kwargs: object) -> None:
            pass

        def bust(self, *args: object, **kwargs: object) -> FakeTable:
            return FakeTable()

    monkeypatch.setitem(
        __import__("sys").modules,
        "posebusters",
        types.SimpleNamespace(PoseBusters=FakeBuster),
    )
    report = run_posebusters(sdf, pdb)
    assert report.passed is True
    assert report.error is None


def test_posebusters_missing_required_check_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdf = tmp_path / "pose.sdf"
    pdb = tmp_path / "receptor.pdb"
    sdf.write_text("pose")
    pdb.write_text("ATOM\n")

    class FakeTable:
        index = (0,)

        class _Rows:
            def __getitem__(self, index: int) -> object:
                values = {name: True for name in REQUIRED_DOCK_CHECKS}
                values.pop("minimum_distance_to_protein")
                return values

        iloc = _Rows()

    class FakeBuster:
        def __init__(self, **kwargs: object) -> None:
            pass

        def bust(self, *args: object, **kwargs: object) -> FakeTable:
            return FakeTable()

    monkeypatch.setitem(
        __import__("sys").modules,
        "posebusters",
        types.SimpleNamespace(PoseBusters=FakeBuster),
    )
    report = run_posebusters(sdf, pdb)
    assert report.passed is None
    assert report.error is not None
    assert "minimum_distance_to_protein" in report.error


def test_posebusters_errors_are_not_reported_as_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdf = tmp_path / "pose.sdf"
    pdb = tmp_path / "receptor.pdb"
    sdf.write_text("pose")
    pdb.write_text("ATOM\n")

    class BrokenBuster:
        def __init__(self, **kwargs: object) -> None:
            pass

        def bust(self, *args: object, **kwargs: object) -> object:
            raise RuntimeError("bad receptor")

    monkeypatch.setitem(
        __import__("sys").modules,
        "posebusters",
        types.SimpleNamespace(PoseBusters=BrokenBuster),
    )
    report = run_posebusters(sdf, pdb)
    assert report.passed is None
    assert report.error == "RuntimeError: bad receptor"
