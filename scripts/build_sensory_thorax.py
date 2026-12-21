# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproduce the optional BodyParts3D atlas for both clients
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5", "fast-simplification==0.1.13"]
# ///
"""Build the atlas offline from the pinned PART-OF and IS-A files in the supplied directory.

Use the original filenames from the LSDB archive. Run via uv run --script.
The generated data is CC BY 4.0. Keep the archive outside both repositories.
"""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path

import fast_simplification
import numpy as np

SOURCE = "https://dbarchive.biosciencedbc.jp/data/bodyparts3d/LATEST/"
ARCHIVE = "partof_BP3D_4.0_obj_99.zip"
TABLE = "partof_element_parts.txt"
HASHES = {
    ARCHIVE: "1fba9424c85fafa28ccebf939fd4a6b36cce216f51ae5936f790b0419cccee11",
    TABLE: "3f5f6df1028eb122b30de77c711597b6bb8e5541658e5985859fd228adbf88ea",
}
ISA_ARCHIVE = "isa_BP3D_4.0_obj_99.zip"
ISA_TABLE = "isa_element_parts.txt"
ISA_HASHES = {
    ISA_ARCHIVE: "ac7d9ab0b3d75b4c75445f0f39e3782f309bbb321d2191f449773107ae504793",
    ISA_TABLE: "a3de74423f943b0d724ae8f59b3a817f87c423a544f8db98113b1980817cbeaf",
}
CREDIT = (
    "BodyParts3D, © The Database Center for Life Science "
    "licensed under CC Attribution 4.0 International"
)


def geometry(obj: bytes, keep: float) -> tuple[np.ndarray, np.ndarray]:
    """Simplify one element at a time so adjacent structures cannot be welded."""
    vertices = np.fromstring(b" ".join(re.findall(rb"^v (.+)$", obj, re.M)), sep=" ").reshape(-1, 3)
    faces = re.findall(rb"^f (.+)$", obj, re.M)
    if not faces or any(len(row.split()) != 3 for row in faces):
        raise ValueError("Expected triangular OBJ")
    triangles = (
        np.fromstring(re.sub(rb"/[^\s]+", b"", b" ".join(faces)), sep=" ", dtype=np.int32).reshape(
            -1, 3
        )
        - 1
    )
    if triangles.min() < 0 or triangles.max() >= len(vertices):
        raise ValueError("Invalid OBJ indices")
    target = max(32, round(keep * len(triangles)))
    if target < len(triangles):
        vertices, triangles = fast_simplification.simplify(vertices, triangles, target_count=target)
    if not len(triangles) or not np.isfinite(vertices).all():
        raise ValueError("Lost a source element")
    # Convert from millimetres to 1/16 mm signed units, centred on the thorax.
    positions = np.rint((vertices[:, [0, 2, 1]] - [0, 1226, -93]) * [16, -16, -16])
    if np.abs(positions).max() > 32767:
        raise ValueError("Coordinate overflow")
    return positions.astype("<i2"), triangles[:, [0, 2, 1]]


def build(directory: Path, output: Path, *, whole_body: bool = False) -> None:
    """Generate same-origin ES modules for sites with connect-src none."""
    for name, digest in (HASHES | (ISA_HASHES if whole_body else {})).items():
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unrecognised source {name}")
    groups: dict[str, set[str]] = defaultdict(set)
    with (directory / TABLE).open(encoding="utf-8") as stream:
        for code, name, part in csv.reader(stream, delimiter="\t"):
            groups[code].add(part)
            if re.fullmatch(r"(left|right) \w+ (rib|costal cartilage)", name):
                groups["ribs"].add(code)
    layers = [
        ("Heart", "#f5695c", ["FMA7088"], 0.21),
        ("Airways", "#72e4da", ["FMA7393"], 0.18),
        (
            "Arteries",
            "#ff967c",
            ["FMA3736", "FMA3768", "FMA3784", "FMA8612", "FMA50872", "FMA50873"],
            0.18,
        ),
        (
            "Veins",
            "#688cff",
            ["FMA49911", "FMA49913", "FMA49914", "FMA49916", "FMA4720", "FMA10951"],
            0.19,
        ),
        ("Esophagus", "#ffc66f", ["FMA7131"], 0.55),
        ("Spine", "#b4bed1", ["FMA9140"], 0.12),
        ("Diaphragm", "#69d4b0", ["FMA13295"], 0.06),
        ("Sternum", "#f6ebce", ["FMA7485"], 0.12),
        ("Ribs and cartilage", "#f4e3ca", sorted(groups["ribs"]), 0.085),
    ]
    used: set[str] = set()
    thorax = encode(directory / ARCHIVE, groups, layers, used, "Thoracic")
    if len(used) != 438:
        raise ValueError("Unexpected thorax element count")
    output.write_text(thorax, encoding="utf-8")
    if not whole_body:
        return

    # IS-A and PART-OF share element IDs, but membership of an FMA group can differ.
    # Keep the PART-OF brain/eye/skull definitions and only take distinct ISA groups.
    extra: dict[str, set[str]] = defaultdict(set)
    with (directory / ISA_TABLE).open(encoding="utf-8") as stream:
        for code, _, part in csv.reader(stream, delimiter="\t"):
            extra[code].add(part)
    for code in ("FMA50801", "FMA12514", "FMA12515", "FMA59102", "FMA59103", "FMA46565"):
        extra[code] = groups[code]
    head = [
        ("Brain regions", "#b59aff", ["FMA50801"], 0.10),
        ("Ciliary ganglia and short ciliary nerves", "#fbff67", ["FMA6964", "FMA7041"], 0.9),
        ("Optic pathways", "#f3ae38", ["FMA50863", "FMA62046", "FMA5913"], 0.5),
        ("Cranial nerve branches", "#ffdb72", ["FMA52570", "FMA5865"], 0.5),
        (
            "Eyes and lacrimal glands",
            "#71dcd8",
            ["FMA12514", "FMA12515", "FMA59102", "FMA59103"],
            0.17,
        ),
        ("Skull region", "#f1e0cb", ["FMA46565"], 0.075),
    ]
    body = [
        ("Additional arteries", "#ff816b", ["FMA50720"], 0.105),
        ("Additional veins", "#5d93f5", ["FMA50723"], 0.11),
        ("Additional bones", "#ddd5c8", ["FMA5018"], 0.065),
        ("Skin", "#63d5e9", ["FMA7163"], 0.19),
    ]
    for key, items, expected in [("head", head, 142), ("body", body, 814)]:
        count = len(used)
        module = encode(directory / ISA_ARCHIVE, extra, items, used, key.title())
        if len(used) - count != expected:
            raise ValueError(f"Unexpected {key} element count: {len(used) - count}")
        output.with_name(f"sensory-{key}-data.js").write_text(module, encoding="utf-8")


def encode(
    archive_path: Path,
    groups: dict[str, set[str]],
    layers: list[tuple[str, str, list[str], float]],
    used: set[str],
    region: str,
) -> str:
    """Emit an independent pack while assigning each element to exactly one layer."""
    data = bytearray()
    metadata = []
    with zipfile.ZipFile(archive_path) as archive:
        files = {Path(n).stem: n for n in archive.namelist() if n.endswith(".obj")}
        for title, colour, codes, keep in layers:
            elements = sorted(set.union(*(groups[c] for c in codes)) - used)
            used.update(elements)
            vertices = bytearray()
            indices = bytearray()
            for element in elements:
                positions, triangles = geometry(archive.read(files[element]), keep)
                offset = len(vertices) // 6
                if offset + len(positions) > 65535:
                    raise ValueError("Layer exceeds 16-bit index capacity")
                vertices.extend(positions.tobytes())
                indices.extend((triangles + offset).astype("<u2").tobytes())
            metadata.append(
                dict(
                    title=title,
                    colour=colour,
                    fma=codes,
                    vertices=len(vertices) // 6,
                    indices=len(indices) // 2,
                )
            )
            data.extend(vertices)
            data.extend(indices)
    packed = base64.b64encode(gzip.compress(data, compresslevel=9, mtime=0)).decode("ascii")
    return (
        # Embedded asset metadata, separate from this module’s licence.
        # REUSE-IgnoreStart
        f"// SPDX-License-Identifier: CC-BY-4.0\n// {CREDIT}\n"
        # REUSE-IgnoreEnd
        f"// {SOURCE}README_e.html · https://creativecommons.org/licenses/by/4.0/\n"
        f"// FLUCTARA · {region} selection, regrouped, simplified, quantized and coloured.\n"
        "// Generated by scripts/build_sensory_thorax.py in FLUCTARA.\n"
        "/** Anatomical memberships and sizes. */\n"
        f"export const layers = {json.dumps(metadata, indent=2)};\n"
        "/** Gzip-compressed positions and triangle indices. */\n"
        f"export const packed = '{packed}';\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--whole-body", action="store_true", help="Also emit compatible head and body modules"
    )
    args = parser.parse_args()
    build(args.source, args.output, whole_body=args.whole_body)
