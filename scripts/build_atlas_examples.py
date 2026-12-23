# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic examples of the atlas research tools
"""Make the examples of the atlas research tools with the exporters of these tools.

python scripts/build_atlas_examples.py            write the examples into the page sources
python scripts/build_atlas_examples.py --check    compare them without writing

An invented chest stands in for a scan: two ellipsoids on a coarse grid and a cloud of
landmarks that sinks, tilts and stretches between three phases. No person, image or
published measurement is behind the numbers. Run build_sensory_review.py,
sync_sensory_atlas.py and tools.public_atlas_site afterwards.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import tempfile
from collections.abc import Sequence
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING or __package__:
    from scripts.build_sensory_atlas import digest, replace_one
    from scripts.compare_sensory_masks import compare
    from scripts.register_sensory_scan import (
        MotionGrid,
        deform_surfaces,
        fit_motion_field,
        motion_landmarks,
    )
    from scripts.validate_sensory_motion import boundary, compare_phase, validation_report
else:
    from build_sensory_atlas import digest, replace_one
    from compare_sensory_masks import compare
    from register_sensory_scan import (
        MotionGrid,
        deform_surfaces,
        fit_motion_field,
        motion_landmarks,
    )
    from validate_sensory_motion import boundary, compare_phase, validation_report

HERE = Path(__file__).resolve().parent
START = "// Synthetic example, made by scripts/build_atlas_examples.py\nconst sample="
END = ";\n// End synthetic example"
PIN = re.compile(r"script-src 'sha256-[A-Za-z0-9+/=]{44}'")

#: Centre and radii in mm along the axes to the left, to the head and to the front.
ORGANS = {
    "Heart": ((25.0, 30.0, 15.0), (42.0, 42.0, 38.0)),
    "Liver": ((-40.0, -55.0, 5.0), (68.0, 38.0, 54.0)),
}
LABELS = {name: number for number, name in enumerate(ORGANS, 1)}
#: How far each phase has moved, from none to all of the invented breath.
PHASES = {"00": 0.0, "30": 0.5, "60": 1.0}
HELD_OUT = list(range(4, 49, 4))
CHEST = np.array([[-120.0, -120.0, -100.0], [120.0, 120.0, 100.0]])


def breath(points: np.ndarray, amount: float) -> np.ndarray:
    """Return where points of a phase came from: sinking, a tilt and a local stretch.

    Parameters
    ----------
    points : numpy.ndarray
        Positions in mm, shape ``(n, 3)``: to the left, to the head, to the front.
    amount : float
        Share of the whole breath, from 0 to 1.

    Returns
    -------
    numpy.ndarray
        Positions in the reference phase, in mm.
    """
    near = np.exp(-np.sum((points - ORGANS["Liver"][0]) ** 2, axis=1) / (2 * 70.0**2))
    sink = np.outer(0.55 + 0.45 * near, [2.0, -14.0, 5.0])
    tilt = 0.04 * points[:, [0, 2, 1]] * [0.0, -1.0, 1.0]
    return np.asarray(points - amount * (sink + tilt))


def landmarks() -> dict[str, Any]:
    """Follow 48 points through the phases, each read with an error of up to 0.6 mm."""
    grid = np.array(list(product((-70, -22, 26, 74), (-75, -28, 19, 66), (-48, 2, 52))), float)
    index = np.arange(grid.size).reshape(grid.shape)
    start = grid + 9 * np.sin(12.9898 * index)
    phases = {}
    for number, (phase, amount) in enumerate(PHASES.items()):
        moved = start
        for _ in range(60):  # The map is a contraction, so this converges to its inverse.
            moved = start + moved - breath(moved, amount)
        read = moved + 0.6 * np.sin(78.233 * (index + 1) + 7 * number)
        phases[phase] = np.round(read, 3).tolist()
    return {"unit": "mm", "frame": "common-xyz", "reference": "00", "phases": phases}


def chest(spacing: float) -> tuple[np.ndarray, np.ndarray, tuple[int, int, int]]:
    """Lay a label grid over the invented chest.

    Parameters
    ----------
    spacing : float
        Edge of a voxel in mm.

    Returns
    -------
    affine : numpy.ndarray
        Map from voxel indices to scanner axes in mm.
    centres : numpy.ndarray
        Voxel centres in mm along the axes of the skin: left, head, front.
    shape : tuple of int
        Number of voxels along each axis.
    """
    size = (CHEST[1] - CHEST[0])[[0, 2, 1]]
    shape = tuple(int(n) for n in size // spacing)
    affine = np.diag([spacing, spacing, spacing, 1.0])
    affine[:3, 3] = spacing / 2 - size / 2
    centres = np.indices(shape).reshape(3, -1).T @ affine[:3, :3] + affine[:3, 3]
    return affine, centres[:, [0, 2, 1]] * [-1, 1, 1], (shape[0], shape[1], shape[2])


def ellipsoid(points: np.ndarray, name: str, grow: float = 0.0) -> np.ndarray:
    """Mark the points inside one invented organ, with its radii enlarged by ``grow`` mm."""
    centre, radii = ORGANS[name]
    return np.asarray(np.sum(((points - centre) / (np.array(radii) + grow)) ** 2, axis=1) <= 1)


def motion_examples() -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the report of the organ interior and the comparison with the phase masks."""
    affine, points, shape = chest(4.0)
    # Two triangles per side of the chest; the exporter needs a skin to move along.
    corners = np.array(list(product(*CHEST.T)))
    sides = [(1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4)]
    skin = np.array([face for a, b, c, d in sides for face in ((a, b, c), (a, c, d))])
    frame = affine[:3, :].T[:, [0, 2, 1]] * [-1, 1, 1]
    masks = {LABELS[name]: ellipsoid(points, name).reshape(shape) for name in ORGANS}
    grid = MotionGrid(frame[:3], frame[3], LABELS, masks.__getitem__)
    label = LABELS["Liver"]
    reference = boundary(masks[label], affine, 10.0)
    phases = {}
    with tempfile.TemporaryDirectory() as folder:
        series = Path(folder) / "series.json"
        series.write_text(json.dumps(landmarks()), encoding="utf-8")
        interior = deform_surfaces({"Region": (corners, skin)}, series, "60", HELD_OUT, 5.0, grid)
        for phase, amount in list(PHASES.items())[1:]:
            fit, check, _ = motion_landmarks(series, phase, HELD_OUT)
            seen = ellipsoid(breath(points, amount), "Liver").reshape(shape)
            phases[phase] = compare_phase(
                reference, boundary(seen, affine, 10.0), fit_motion_field(fit), check
            )
    return interior, validation_report("00", label, 10.0, HELD_OUT, reference, phases)


def surface_example() -> dict[str, Any]:
    """Compare each organ with a proposal that is too large and lacks one corner."""
    affine, points, shape = chest(6.0)
    organs = {}
    for name in ORGANS:
        centre, radii = ORGANS[name]
        corner = (points - centre) / np.array(radii) @ [0.6, 0.0, 0.8] > 0.75
        proposal = ellipsoid(points, name, 4.0) & ~corner
        surfaces: dict[str, str] = {}
        metrics = compare(
            ellipsoid(points, name).reshape(shape),
            proposal.reshape(shape),
            affine,
            surfaces=surfaces,
        )
        organs[name] = {"metrics": metrics, **surfaces}
    return {"basis": affine[:3, :3].tolist(), "organs": organs}


def examples() -> dict[str, dict[str, Any]]:
    """Return every example with the page source that carries it."""
    interior, validation = motion_examples()
    return {
        "atlas/interior.html": interior,
        "atlas/validation.html": validation,
        "sensory_review.html": surface_example(),
    }


def agrees(found: Any, made: Any) -> bool:
    """Compare two reports; processors may differ in the last digits of a number."""
    if isinstance(found, dict) and isinstance(made, dict):
        return found.keys() == made.keys() and all(agrees(found[k], made[k]) for k in made)
    if isinstance(found, list) and isinstance(made, list):
        return len(found) == len(made) and all(map(agrees, found, made, strict=True))
    if isinstance(found, float) and isinstance(made, float):
        return math.isclose(found, made, rel_tol=1e-9, abs_tol=1e-9)
    return bool(found == made)


def place(page: str, sample: dict[str, Any]) -> str:
    """Write an example between its two markers and pin the changed script."""
    old = page.split(START)[1].split(END)[0]
    script = page.split("<script>")[1].split("</script>")[0]
    text = json.dumps(sample, allow_nan=False, separators=(",", ":"))
    changed = replace_one(script, START + old + END, START + text + END)
    page = replace_one(page, script, changed)
    # The template of the review page gets its hash from build_sensory_review.py.
    return PIN.sub(f"script-src '{digest(changed)}'", page)


def main(arguments: Sequence[str] | None = None) -> None:
    """Refresh or check the examples in the page sources."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, default=HERE, help="Folder of the page sources")
    parser.add_argument("--check", action="store_true", help="Report stale examples only")
    args = parser.parse_args(arguments)
    for name, sample in examples().items():
        path = args.pages / name
        page = path.read_text(encoding="utf-8")
        if page.count(START) != 1 or page.count(END) != 1:
            raise ValueError(f"Expected one example in {path}")
        if agrees(json.loads(page.split(START)[1].split(END)[0]), sample):
            continue
        if args.check:
            parser.error(f"Stale example in {path}")
        path.write_text(place(page, sample), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
