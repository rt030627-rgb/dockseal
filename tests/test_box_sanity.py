from __future__ import annotations

import pytest

from dockseal.docking import BoxSanityError, count_heavy_atoms_within_radius, validate_box_sanity


def test_atoms_on_six_angstrom_boundary_are_counted() -> None:
    coords = [(0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (6.01, 0.0, 0.0)]
    assert count_heavy_atoms_within_radius(coords, (0.0, 0.0, 0.0)) == 2


def test_box_with_enough_local_atoms_passes() -> None:
    coords = [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)]
    assert validate_box_sanity(coords, (0.0, 0.0, 0.0), minimum_heavy_atoms=2) == 2


def test_box_without_enough_local_atoms_fails_closed() -> None:
    coords = [(20.0, 0.0, 0.0)]
    with pytest.raises(BoxSanityError):
        validate_box_sanity(coords, (0.0, 0.0, 0.0), minimum_heavy_atoms=1)


def test_invalid_threshold_is_rejected() -> None:
    with pytest.raises(ValueError):
        validate_box_sanity([], (0.0, 0.0, 0.0), minimum_heavy_atoms=0)
