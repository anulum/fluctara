# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build the limb atlas from registered BodyParts3D meshes
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5"]
# ///
"""Rebuild with uv run --script scripts/build_sensory_limbs.py.

Reuse the published version-one meshes so installed clients retain their pinned
digest. Coordinates are in sixteenths of a millimetre. Mirror only the arm
and neck. The leg guides are illustrative centre lines in this specimen.
Branching reference https://www.ncbi.nlm.nih.gov/books/NBK539725/
"""

from __future__ import annotations

import base64
import gzip
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "docs/site/js"


def read(name: str) -> list[tuple[dict[str, Any], np.ndarray, np.ndarray]]:
    source = (ROOT / f"sensory-{name}-data.js").read_text()
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    data = gzip.decompress(
        base64.b64decode(source.split("export const packed = '")[1].split("'")[0])
    )
    result = []
    start = 0
    for layer in layers:
        n, m = layer["vertices"], layer["indices"]
        points = np.frombuffer(data, "<i2", 3 * n, start).reshape(-1, 3).copy()
        start += 6 * n
        faces = np.frombuffer(data, "<u2", m, start).reshape(-1, 3)
        start += 2 * m
        result.append((layer, points, faces))
    return result


class Envelope:
    """Exact projected triangle hits on the quantized skin, binned in 10 mm tiles."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray) -> None:
        triangles = vertices[faces].astype(np.int64)
        a, b, c = triangles.transpose(1, 0, 2)
        self.a, self.u, self.v = a, b - a, c - a
        self.tiles: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, (lo, hi) in enumerate(
            zip(triangles.min(1) // 160, triangles.max(1) // 160, strict=True)
        ):
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    self.tiles[x, y].append(i)

    def limits(self, x: int, y: int) -> tuple[int, int] | None:
        ids = self.tiles.get((x // 160, y // 160))
        if not ids:
            return None
        a, u, v = self.a[ids], self.u[ids], self.v[ids]
        det = u[:, 0] * v[:, 1] - v[:, 0] * u[:, 1]
        s = ((x - a[:, 0]) * v[:, 1] - (y - a[:, 1]) * v[:, 0]) * np.sign(det)
        t = ((y - a[:, 1]) * u[:, 0] - (x - a[:, 0]) * u[:, 1]) * np.sign(det)
        hit = (det != 0) & (s >= 0) & (t >= 0) & (s + t <= abs(det))
        if not hit.any():
            return None
        z = a[hit, 2] + (s * u[:, 2] + t * v[:, 2])[hit] / abs(det[hit])
        lo, hi = int(np.floor(z.min())) + 1, int(np.ceil(z.max())) - 1
        return (lo, hi) if hi >= lo else None

    def clearance(self, x: int, y: int, mirror: bool) -> tuple[int, int] | None:
        # Right and left hands differ. Leave a small rim on the mirrored
        # wrist and fingers so triangle edges do not graze the silhouette.
        bounds = self.limits(x, y)
        if not mirror or y < 320 * 16 or not bounds:
            return bounds
        lo, hi = bounds
        for dx, dy in ((10, 0), (-10, 0), (0, 10), (0, -10)):
            nearby = self.limits(x + dx, y + dy)
            if not nearby:
                return None
            lo = max(lo, nearby[0])
            hi = min(hi, nearby[1])
        return (lo + 10, hi - 10) if hi - lo >= 20 else None

    def fit(self, points: np.ndarray, limit: int, mirror: bool) -> int:
        count = 0
        for p in points:
            x, y, z = map(int, p)
            bounds = self.clearance(x, y, mirror)
            if bounds and bounds[0] <= z <= bounds[1]:
                continue
            # Search adjacent rays only at a silhouette. Never silently fit a
            # guide in the wrong compartment or move a source point over 0.5 mm.
            for delta in range(limit + 1):
                for dx, dy in ((delta, 0), (-delta, 0), (0, delta), (0, -delta)):
                    bounds = self.clearance(x + dx, y + dy, mirror)
                    if bounds:
                        depth = max(bounds[0], min(bounds[1], z))
                        if delta**2 + (depth - z) ** 2 <= limit**2:
                            p[:] = x + dx, y + dy, depth
                            break
                else:
                    continue
                break
            else:
                raise ValueError(f"Outside skin at {p / 16}")
            count += 1
        return count


def tube(path: list[tuple[int, int, int]]) -> tuple[np.ndarray, np.ndarray]:
    """Sweep a 1.6 mm display radius about the guide."""
    line = np.array(path, dtype=float)
    tangent = np.gradient(line, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1)[:, None]
    u = np.cross(tangent, [1, 0, 0])
    u /= np.linalg.norm(u, axis=1)[:, None]
    v = np.cross(tangent, u)
    rings = [line + 1.6 * (np.cos(t) * u + np.sin(t) * v) for t in np.arange(8) * np.pi / 4]
    points = np.rint(np.stack(rings, axis=1) * 16).astype("<i2").reshape(-1, 3)
    faces = []
    for i in range(len(points) - 8):
        j = i + 1 if i % 8 != 7 else i - 7
        faces.extend([(i, j, i + 8), (j, j + 8, i + 8)])
    return points, np.array(faces, dtype="<u2")


knee = (85, 786, -39)
GUIDES = [
    (
        "sciatic",
        "#f8d475",
        [(48, 365, -72), (92, 422, -87), (108, 489, -65), (98, 574, -45), (90, 681, -39), knee],
    ),
    (
        "tibial",
        "#67dcfa",
        [
            knee,
            (76, 850, -42),
            (73, 960, -49),
            (68, 1075, -41),
            (58, 1170, -36),
            (58, 1230, -34),
            (73, 1270, 0),
            (81, 1276, 81),
        ],
    ),
    (
        "common and deep fibular",
        "#ff92bd",
        [
            knee,
            (111, 826, -28),
            (118, 859, -7),
            (111, 891, 3),
            (95, 999, 1),
            (85, 1100, -5),
            (81, 1180, -4),
            (84, 1225, 17),
            (83, 1264, 56),
        ],
    ),
]


def build() -> None:
    envelope = Envelope(*read("body")[-1][1:])
    source = read("peripheral")
    layers = []
    raw = bytearray()

    def add(meta: dict[str, Any], points: np.ndarray, faces: np.ndarray, limit: int) -> None:
        corrected = envelope.fit(points, limit, meta["group"] == "mirror")
        layers.append(dict(meta, vertices=len(points), indices=faces.size, adjusted=corrected))
        raw.extend(points.tobytes())
        raw.extend(faces.tobytes())
        print(meta["title"], corrected)

    for layer, points, faces in source:
        add(layer, points, faces, 8)
    for layer, points, faces in source[:6]:
        reflected = points.copy()
        reflected[:, 0] *= -1
        add(
            dict(
                title=layer["title"].replace("Left", "Right") + " · mirrored",
                colour=layer["colour"],
                group="mirror",
                key="mirror-" + layer["fma"][0],
                source="Mirrored from " + layer["title"],
            ),
            reflected,
            faces[:, ::-1],
            64,
        )
    for side, sign in [("Left", 1), ("Right", -1)]:
        for title, colour, path in GUIDES:
            points, faces = tube([(sign * x, y, z) for x, y, z in path])
            add(
                dict(
                    title=f"{side} {title} · guide",
                    key=side + title,
                    colour=colour,
                    group="legs",
                    source="Illustrative leg guide",
                ),
                points,
                faces,
                0,
            )
    packed = base64.b64encode(gzip.compress(raw, compresslevel=9, mtime=0)).decode()
    header = (ROOT / "sensory-peripheral-data.js").read_text().split("// FLUCTARA")[0]
    (ROOT / "sensory-limbs-data.js").write_text(
        header + "// FLUCTARA · Simplified, skin-fitted, mirrored and schematic layers. "
        "Generated by scripts/build_sensory_limbs.py.\n"
        + f"export const layers = {json.dumps(layers, indent=2)};\n"
        + f"export const packed = '{packed}';\n"
    )


if __name__ == "__main__":
    build()
