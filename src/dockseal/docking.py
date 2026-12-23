"""Geometry checks used before a docking run."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from dockseal.exit_codes import ProcessExitCode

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
