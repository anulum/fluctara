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
import runpy
import shutil
import struct
from pathlib import Path

import pytest

from fluctara import sensory_atlas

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
    # Embedded asset metadata, separate from this module’s licence.
    # REUSE-IgnoreStart
    assert source.startswith("// SPDX-License-Identifier: CC-BY-4.0")
    # REUSE-IgnoreEnd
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
    # Embedded asset metadata, separate from this module’s licence.
    # REUSE-IgnoreStart
    assert source.startswith("// SPDX-License-Identifier: CC-BY-4.0")
    # REUSE-IgnoreEnd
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


def test_limb_sources_and_derived_geometry() -> None:
    """Keep mirrored anatomy distinct and constrain changes to the original layers."""
    source = (ASSETS / "sensory-limbs-data.js").read_text()
    original = (ASSETS / "sensory-peripheral-data.js").read_text()
    assert len(source) < 550_000
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    assert [layer["group"] for layer in layers] == ["peripheral"] * 8 + ["mirror"] * 6 + [
        "legs"
    ] * 6
    assert len({layer["title"] for layer in layers}) == 20
    assert [layer["adjusted"] for layer in layers[:8]] == [0, 0, 0, 4, 0, 0, 0, 0]
    assert all("fma" not in layer for layer in layers[8:])
    _check_geometry(source, layers, ((-50, 50), (-50, 135), (-35, 35)))
    old = gzip.decompress(
        base64.b64decode(original.split("export const packed = '")[1].split("'")[0])
    )
    new = gzip.decompress(
        base64.b64decode(source.split("export const packed = '")[1].split("'")[0])
    )
    changes = [
        abs(a[0] - b[0])
        for a, b in zip(
            struct.iter_unpack("<h", old), struct.iter_unpack("<h", new[: len(old)]), strict=True
        )
        if a != b
    ]
    assert len(changes) == 4 and max(changes) <= 8


def test_z_anatomy_nerve_pack() -> None:
    """Preserve left BP3D geometry and require named atlas objects on both legs."""
    source = (ASSETS / "sensory-nerves-data.js").read_text()
    assert len(source) < 1_100_000
    assert "CC-BY-SA-4.0" in source and "Gauthier Kervyn" in source
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    assert [s["group"] for s in layers] == ["peripheral"] * 8 + ["arm"] * 6 + ["legs"] * 6
    assert len({s["title"] for s in layers}) == 20
    assert all("Z-Anatomy" in s["source"] for s in layers[8:])
    for name in [
        "Median nerve.r",
        "Ulnar nerve.r",
        "Sciatic nerve.r",
        "Sciatic nerve.l",
        "Tibial nerve.r",
        "Tibial nerve.l",
    ]:
        assert name in source
    raw = gzip.decompress(
        base64.b64decode(source.split("export const packed = '")[1].split("'")[0])
    )
    previous = (ASSETS / "sensory-limbs-data.js").read_text()
    prefix = gzip.decompress(
        base64.b64decode(previous.split("export const packed = '")[1].split("'")[0])
    )
    size = sum(6 * layer["vertices"] + 2 * layer["indices"] for layer in layers[:8])
    assert raw[:size] == prefix[:size]
    _check_geometry(source, layers, ((-50, 50), (-50, 135), (-35, 35)))


def test_an_installed_package_reads_the_reference_from_its_own_folder(tmp_path: Path) -> None:
    """An installed package holds ``atlas_data`` beside the module; the bytes are the same."""
    module = shutil.copy(str(sensory_atlas.__file__), tmp_path / "sensory_atlas.py")
    (tmp_path / "atlas_data").mkdir()
    shutil.copy(ASSETS / "sensory-thorax-data.js", tmp_path / "atlas_data")
    installed = runpy.run_path(str(module))
    assert installed["reference_pack"]("thorax") == sensory_atlas.reference_pack("thorax")
    with pytest.raises(installed["ReferencePackUnavailable"], match="head"):
        installed["reference_pack"]("head")
