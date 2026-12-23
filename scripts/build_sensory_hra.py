# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproduce the optional Human Reference atlas for both clients
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5", "fast-simplification==0.1.13"]
# ///
"""Rebuild both Human Reference Atlas packs from the exact United v1.10 GLBs.

Download the two URLs printed by --help into SOURCE as female.glb and male.glb.
This decoder deliberately only supports the two pinned scene layouts.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path
from typing import TYPE_CHECKING

import fast_simplification
import numpy as np

if TYPE_CHECKING or __package__:
    from scripts.hubmap_models import DIGESTS, ORIGINS, URL, ReferenceBody
else:
    from hubmap_models import DIGESTS, ORIGINS, URL, ReferenceBody

DOIS = {"female": "HBM637.DWBM.744", "male": "HBM833.WZWN.425"}
# Stable layer key, label, colour, triangle budget, source subtree in each pinned scene.
GROUPS = [
    ("heart", "Heart", "#f5695c", 12000, 715, 677),
    ("air", "Trachea and bronchi", "#67ebdb", 9000, 937, 897),
    ("vessels", "Cardiac vessels and great vessels", "#ef8878", 15000, 841, 770),
    ("brain", "Brain regions", "#ba9aff", 33000, 85, 39),
    ("cord", "Spinal cord", "#ffda71", 5000, 373, 8),
    ("optic", "Ocular nerves", "#ffcf6a", 2500, 78, 327),
    ("eyes", "Eyes", "#83e1e8", 7000, 27, 334),
    ("kidneys", "Kidneys", "#e1758c", 7000, 605, 607),
    ("bladder", "Urinary bladder", "#e3ad73", 3000, 706, 664),
    ("spine", "Vertebral column", "#e2d9c8", 14000, 1016, 1052),
    ("pelvis", "Pelvic bones", "#e2d9c8", 9000, 1006, 967),
    ("uterus", "Uterus and cervix", "#eb91b6", 4500, 477, None),
    ("ovaries", "Ovaries", "#ffc775", 1500, 474, None),
    ("tubes", "Uterine tubes", "#ed9ebe", 2000, 439, None),
    ("prostate", "Prostate", "#eb91b6", 3500, None, 433),
    ("ducts", "Seminal vesicle and ducts", "#ffc775", 3000, None, 427),
    ("lungs", "Lungs", "#5ac4cc", 17500, 891, 851),
    ("skin", "Skin", "#63d5e9", 62000, 6, 6),
]


def reduce_mesh(
    points: np.ndarray, faces: np.ndarray, budget: int
) -> tuple[np.ndarray, np.ndarray]:
    """Weld shared seams within a single source element before simplification."""
    points, inverse = np.unique(points, axis=0, return_inverse=True)
    faces = inverse.reshape(-1)[faces].astype(np.int32)
    if len(faces) > budget:
        points, faces = fast_simplification.simplify(points, faces, target_count=budget)
    if (
        not len(faces)
        or not np.isfinite(points).all()
        or faces.min() < 0
        or faces.max() >= len(points)
    ):
        raise ValueError("Invalid mesh after decimation")
    return points, faces


def build(source: Path, output: Path, sex: str) -> None:
    """Map source world coordinates to centimetres relative to the chest."""
    body = ReferenceBody(source / f"{sex}.glb", DIGESTS[sex], ORIGINS[sex])
    female = sex == "female"
    packed = bytearray()
    layers = []
    for key, title, colour, target, f, m in GROUPS:
        root = f if female else m
        if root is None:
            continue
        surfaces = [body.surface(node) for node in body.members(root)]
        total = sum(faces.size for _points, faces in surfaces)
        vertices = bytearray()
        indices = bytearray()
        for points, faces in surfaces:
            points, faces = reduce_mesh(points, faces, max(32, round(target * faces.size / total)))
            offset = len(vertices) // 6
            quantized = np.rint(points * 160)
            if np.abs(quantized).max() > 32767 or len(points) + offset > 65535:
                raise ValueError(f"Coordinate or index overflow in {key}")
            vertices.extend(quantized.astype("<i2").tobytes())
            indices.extend((faces[:, [0, 2, 1]] + offset).astype("<u2").tobytes())
        layers.append(
            dict(
                key=key,
                title=title,
                colour=colour,
                source=body.name(root),
                vertices=len(vertices) // 6,
                indices=len(indices) // 2,
            )
        )
        packed.extend(vertices)
        packed.extend(indices)
    data = base64.b64encode(gzip.compress(packed, compresslevel=9, mtime=0)).decode("ascii")
    url = URL.format(sex=sex, initial=sex[0])
    (output / f"sensory-{sex}-data.js").write_text(
        # Embedded asset metadata, separate from this module’s licence.
        # REUSE-IgnoreStart
        "// SPDX-License-Identifier: CC-BY-4.0\n"
        # REUSE-IgnoreEnd
        "// Kristen Browne and Heidi Schlehlein (2026). "
        f"3D Reference Organ Set for {sex.title()}, v1.10. HuBMAP.\n"
        f"// https://doi.org/10.48539/{DOIS[sex]} · https://creativecommons.org/licenses/by/4.0/\n"
        f"// {url}\n"
        "// FLUCTARA · selected, simplified, reoriented, quantized and coloured "
        "by scripts/build_sensory_hra.py.\n"
        "/** HRA layer membership and sizes. */\n"
        f"export const layers = {json.dumps(layers, indent=2)};\n"
        "/** Gzip-compressed positions and triangle indices. */\n"
        f"export const packed = '{data}';\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, epilog=" ".join(URL.format(sex=s, initial=s[0]) for s in DIGESTS)
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for variant in DIGESTS:
        build(args.source, args.output, variant)
