# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Distributed BodyParts3D geometry
"""Decode the actual browser payloads and validate the renderer's data contract."""

from __future__ import annotations

import base64
import gzip
import json
import struct
from pathlib import Path

import pytest

ASSETS = Path(__file__).resolve().parents[2] / "docs/site/js"


@pytest.mark.parametrize(
    ("region", "members", "budget"),
    [
        ("thorax", [7088, 7393, 3736, 49911, 7131, 9140, 13295, 7485, 7857], 700_000),
        ("head", [50801, 6964, 50863, 52570, 12514, 46565], 900_000),
        ("peripheral", [65364, 6442, 37068, 37321, 37071, 37074, 79667, 65387], 550_000),
        ("body", [50720, 50723, 5018, 7163], 1_900_000),
    ],
)
def test_distributed_atlas(region: str, members: list[int], budget: int) -> None:
    """Check licence, primary FMA keys, geometry bounds, index integrity and byte budgets."""
    path = ASSETS / f"sensory-{region}-data.js"
    assert path.stat().st_size <= budget
    source = path.read_text(encoding="utf-8")
    assert source.startswith("// SPDX-License-Identifier: CC-BY-4.0")
    assert "BodyParts3D, © The Database Center for Life Science" in source
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    assert [layer["fma"][0] for layer in layers] == [f"FMA{key}" for key in members]
    _check_geometry(source, layers, ((-50, 50), (-50, 135), (-35, 35)))


@pytest.mark.parametrize("variant", ["female", "male"])
def test_hra_pack(variant: str) -> None:
    """Verify distinct anatomical subtrees, author credit, topology and extents."""
    path = ASSETS / f"sensory-{variant}-data.js"
    assert path.stat().st_size < 2_000_000
    source = path.read_text(encoding="utf-8")
    assert source.startswith("// SPDX-License-Identifier: CC-BY-4.0")
    assert "Kristen Browne and Heidi Schlehlein" in source
    assert f"united-{variant}/v1.10" in source
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    common = {
        "skin",
        "lungs",
        "air",
        "heart",
        "vessels",
        "brain",
        "cord",
        "optic",
        "eyes",
        "pelvis",
        "spine",
        "kidneys",
        "bladder",
    }
    extra = {"uterus", "ovaries", "tubes"} if variant == "female" else {"prostate", "ducts"}
    assert {layer["key"] for layer in layers} == common | extra
    assert all(
        layer["source"].startswith(("VH_" + variant[0].upper() + "_", "Allen_")) for layer in layers
    )
    _check_geometry(source, layers, ((-55, 55), (-50, 145), (-22, 22)))


def _check_geometry(
    source: str, layers: list[dict[str, int]], bounds: tuple[tuple[int, int], ...]
) -> None:
    packed = source.split("export const packed = '")[1].split("'")[0]
    data = gzip.decompress(base64.b64decode(packed, validate=True))
    offset = 0
    for layer in layers:
        count = layer["vertices"]
        indices = layer["indices"]
        assert 3 <= count <= 65536
        assert indices > 0 and indices % 3 == 0
        positions = struct.unpack_from(f"<{3 * count}h", data, offset)
        offset += 6 * count
        for axis, (lower, upper) in enumerate(bounds):
            values = positions[axis::3]
            assert lower * 160 < min(values) < max(values) < upper * 160, layer["title"]
        faces = struct.unpack_from(f"<{indices}H", data, offset)
        assert max(faces) < count
        offset += 2 * indices
    assert offset == len(data)
