# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Register native Z-Anatomy limb curves to BodyParts3D
# /// script
# requires-python = ">=3.11,<3.12"
# dependencies = ["numpy==1.26.4", "bpy==4.3.0"]
# ///
"""Run via uv run --script scripts/build_sensory_nerves.py Z-Anatomy.zip.

Use the pre-2027 Z-Anatomy release, not a floating replacement. Only selected
peripheral curves are used. No modifications are made to the Blender project.
Source https://github.com/Z-Anatomy/Models-of-human-anatomy
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from build_sensory_limbs import ROOT, Envelope, read

DIGEST = "e029688545627bd0214b269e1063143abb580aad72b2c2445d6d8a9a0d9da736"
GROUPS = [
    (
        "Brachial plexus",
        [
            "Superior trunk of brachial plexus",
            "Middle trunk of brachial plexus",
            "Inferior trunk of brachial plexus",
            "Posterior cord of brachial plexus",
        ]
        + [
            d + " division of " + t + " trunk of brachial plexus"
            for d in ["Anterior", "Posterior"]
            for t in ["inferior", "middle", "superior"]
        ],
    ),
    (
        "Median",
        ["Median nerve", "Anterior interosseous nerve of forearm", "Palmar branch of median nerve"],
    ),
    (
        "Ulnar",
        [
            "Ulnar nerve",
            "Deep branch of ulnar nerve",
            "Dorsal branch of ulnar nerve",
            "Palmar branch of ulnar nerve",
            "Superficial branch of ulnar nerve",
        ],
    ),
    (
        "Radial",
        [
            "Radial nerve",
            "Superficial branch of radial nerve",
            "Deep branch of radial nerve",
            "Posterior interosseous nerve of forearm",
        ],
    ),
    ("Axillary", ["Axillary nerve"]),
    ("Musculocutaneous", ["Musculocutaneous nerve"]),
    ("Sciatic & femoral", ["Sciatic nerve", "Femoral nerve", "Obturator nerve", "Saphenous nerve"]),
    (
        "Tibial & plantar",
        ["Tibial nerve", "Medial plantar nerve", "Lateral plantar nerve", "Sural nerve"],
    ),
    ("Fibular", ["Common fibular nerve", "Superficial fibular nerve"]),
]

COLOURS = [
    "#ffec88",
    "#ffaf52",
    "#70ebff",
    "#ff93cc",
    "#a4ff9e",
    "#bdaaff",
    "#f8d475",
    "#67dcfa",
    "#ff92bd",
]
# Embedded asset metadata, separate from this module’s licence.
# REUSE-IgnoreStart
HEADER = """// SPDX-License-Identifier: CC-BY-SA-4.0
// Z-Anatomy - The libre 3D atlas of anatomy - CC-BY-SA 4.0
// Kousaku Okubo, Gauthier Kervyn, Marcin Zielinski and Lluis Vinent
// https://github.com/Z-Anatomy/Models-of-human-anatomy
// BodyParts3D, © The Database Center for Life Science licensed under \
CC Attribution 4.0 International
// https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html
// FLUCTARA selected, tessellated, registered, skin-fitted and coloured these structures.
// Paired Z-Anatomy curves are symmetric reference models. No patient anatomy inferred.
// https://creativecommons.org/licenses/by-sa/4.0/ · scripts/build_sensory_nerves.py
"""
# REUSE-IgnoreEnd


def extract(source: Path) -> dict[str, np.ndarray]:
    """Tessellate each named source object in its own world transform."""
    import bpy

    if hashlib.sha256(source.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected Z-Anatomy archive")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(source) as archive:
        path = archive.extract("Z-Anatomy/Startup.blend", tmp)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
        raw = {}
        for i, (_, names) in enumerate(GROUPS):
            for suffix in [".r"] if i < 6 else [".l", ".r"]:
                for name in names:
                    key = name + suffix
                    obj = bpy.data.objects[key]
                    mesh = obj.to_mesh()
                    mesh.transform(obj.matrix_world)
                    mesh.calc_loop_triangles()
                    v = np.empty(len(mesh.vertices) * 3, dtype="f")
                    f = np.empty(len(mesh.loop_triangles) * 3, dtype="i")
                    mesh.vertices.foreach_get("co", v)
                    mesh.loop_triangles.foreach_get("vertices", f)
                    raw[key] = v.reshape(-1, 3)[:, [0, 2, 1]] * [1000, -1000, -1000]
                    raw[key + "-f"] = f.reshape(-1, 3)
                    obj.to_mesh_clear()
        return raw


def build(raw: dict[str, np.ndarray]) -> None:
    """Keep the fitted left layers. Append actual source curves for other limbs."""
    envelope = Envelope(*read("body")[-1][1:])
    pieces = read("limbs")[:8]
    for i, (title, names) in enumerate(GROUPS):
        for suffix in [".r"] if i < 6 else [".l", ".r"]:
            side = "Right" if suffix == ".r" else "Left"
            vertices = []
            faces = []
            count = 0
            for name in names:
                key = name + suffix
                points = raw[key]
                # Approximate offsets in mm from corresponding humerus, ulna,
                # tibia and ankle landmarks on the two reference skeletons.
                if i < 6:
                    points = points + [7, 1284, 11]
                else:
                    t = np.clip((-points[:, 1] - 65) / 400, 0, 1)
                    sign = 1 if suffix == ".r" else -1
                    points = points + np.array([sign * (5 - 4 * t), 1307 - 19 * t, 20 - 10 * t]).T
                vertices.append(np.rint(points * 16).astype("<i2"))
                faces.append(raw[key + "-f"] + count)
                count += len(points)
            if count > 65535:
                raise ValueError("Index overflow")
            pts = np.vstack(vertices)
            tris = np.vstack(faces).astype("<u2")
            adjusted = envelope.fit(pts, 48, False)
            layer: dict[str, Any] = dict(
                title=side + " " + title.lower(),
                group="arm" if i < 6 else "legs",
                key=f"za-{i}{suffix}",
                colour=COLOURS[i],
                source="Z-Anatomy · " + ", ".join(n + suffix for n in names),
                vertices=count,
                indices=tris.size,
                adjusted=adjusted,
            )
            pieces.append((layer, pts, tris))
    data = b"".join(v.tobytes() + f.tobytes() for _, v, f in pieces)
    packed = base64.b64encode(gzip.compress(data, compresslevel=9, mtime=0)).decode()
    layers = json.dumps([p[0] for p in pieces], indent=2)
    (ROOT / "sensory-nerves-data.js").write_text(
        HEADER + f"export const layers = {layers};\nexport const packed = '{packed}';\n"
    )


if __name__ == "__main__":
    build(extract(Path(sys.argv[1])))
