# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline rigid registration for same-subject OBJ surfaces
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<3"]
# ///
"""Register segmented organs to one person's skin, in millimetres.

Supply triangulated OBJ files with positive vertex indices. Both frames use
X anatomical left, Y superior and Z anterior. Use --aligned only for a common
physical frame. Otherwise --pairs takes JSON arrays "fit" and "check" of
[source_xyz, target_xyz] pairs and --tolerance-mm sets the maximum error
on every correspondence. Use distinct landmarks measured on both scans.
The rigid transform cannot compensate for changes in posture or breathing.
This is a visualization tool. Never use the output to direct treatment.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

ORGANS = (
    "Heart",
    "Liver",
    "LeftKidney",
    "RightKidney",
    "Spleen",
    "LeftLung",
    "RightLung",
    "Brain",
    "Bladder",
    "Spine",
)


def rigid(fit: np.ndarray, check: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Fit a proper rotation without rescaling. Require independent validation."""
    if not 0 < tolerance < float("inf"):
        raise ValueError("Provide a finite positive tolerance in mm")
    for rows, n in ((fit, 4), (check, 1)):
        if (
            rows.ndim != 3
            or rows.shape[1:] != (2, 3)
            or len(rows) < n
            or not np.isfinite(rows).all()
        ):
            raise ValueError("Need four 3D fit pairs and at least one check pair")
    all_pairs = np.concatenate([fit, check])
    for frame in (0, 1):
        if len(np.unique(all_pairs[:, frame], axis=0)) != len(all_pairs):
            raise ValueError("Repeated landmark")
    src, dst = fit[:, 0], fit[:, 1]
    a, b = src.mean(0), dst.mean(0)
    u, s, vh = np.linalg.svd((src - a).T @ (dst - b))
    rotation = u @ vh
    if s[-1] <= s[0] * 1e-6 or np.linalg.det(rotation) < 0:
        raise ValueError("Ambiguous or mirrored registration")
    translation = b - a @ rotation
    for label, rows in (("fit", fit), ("check", check)):
        residual = np.linalg.norm(rows[:, 0] @ rotation + translation - rows[:, 1], axis=1)
        if residual.max() > tolerance:
            raise ValueError(f"{label} exceeds tolerance")
        print(f"{label} maximum error {residual.max():.4f} mm")
    return rotation, translation


def mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read only vertices and triangular faces, ignoring external resources."""
    points = []
    faces = []
    with path.open() as stream:
        for line in stream:
            parts = line.partition("#")[0].split()
            if not parts:
                continue
            if parts[0] == "v":
                points.append([float(x) for x in parts[1:4]])
            elif parts[0] == "f":
                faces.append([int(x.split("/")[0]) for x in parts[1:]])
    v = np.asarray(points)
    f = np.asarray(faces)
    if (
        not points
        or not faces
        or v.shape[1] != 3
        or f.shape[1] != 3
        or f.min() < 1
        or f.max() > len(v)
        or not np.isfinite(v).all()
    ):
        raise ValueError("Invalid triangular OBJ")
    return v, f


def main() -> None:
    """Write one local, millimetre-scale scan without patient identifiers."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skin", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--organ", action="append", required=True, metavar="Name=file.obj", help=", ".join(ORGANS)
    )
    parser.add_argument("--regional", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--aligned", action="store_true")
    mode.add_argument("--pairs", type=Path)
    parser.add_argument("--tolerance-mm", type=float, default=0)
    args = parser.parse_args()
    rotation, translation = np.eye(3), np.zeros(3)
    if args.pairs:
        data = json.loads(args.pairs.read_text())
        rotation, translation = rigid(
            np.array(data["fit"], float), np.array(data["check"], float), args.tolerance_mm
        )
    surface, tri = mesh(args.skin)
    parts = {"Region" if args.regional else "Skin": (surface, tri)}
    for item in args.organ:
        name, _, path = item.partition("=")
        if name not in ORGANS or name in parts:
            parser.error("Unknown or repeated organ")
        points, faces = mesh(Path(path))
        aligned = points @ rotation + translation
        if np.any(aligned < surface.min(0)) or np.any(aligned > surface.max(0)):
            parser.error(f"{name} outside the skin bounds")
        parts[name] = (aligned, faces)
    offset = 0
    lines = []
    if sum(len(f) for _, f in parts.values()) > 500000:
        parser.error("Too many triangles")
    for name, (v, f) in parts.items():
        lines.append("o FLUCTARA-" + name)
        lines.extend("v {:.5f} {:.5f} {:.5f}".format(*p) for p in v)
        lines.extend("f {} {} {}".format(*t) for t in f + offset)
        offset += len(v)
    output = "\n".join(lines) + "\n"
    if offset > 250000 or len(output) > 24 * 1024 * 1024:
        parser.error("Scan exceeds viewer limits")
    with args.output.open("x", encoding="ascii", newline="\n") as out:
        out.write(output)


if __name__ == "__main__":
    main()
