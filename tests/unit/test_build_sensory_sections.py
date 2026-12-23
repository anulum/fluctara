# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reading and building the reference body sections
"""Build sections from a small real GLB file, and compare the published ones with the 3D body."""

import base64
import gzip
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scripts import atlas_sections, build_sensory_sections
from scripts.atlas_sections import MODELS, Outline, decode, encode, read_pack
from scripts.build_sensory_atlas import SITE
from scripts.build_sensory_sections import PARTS, Part, cut
from scripts.hubmap_models import DIGESTS, ReferenceBody

MESHES = SITE.parents[1] / "docs/site/js"
#: The corners of a cube with an edge of two units, and its twelve triangles.
CORNERS = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
CUBE = [
    *((0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1)),
    *((2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)),
]
BODY = Part("body", "Body", "#010203", (0,), (0,), on_body=False)
SKIN = Part("skin", "Skin", "#040506", (3,), (3,))


def _glb(path: Path, nodes: list[dict[str, Any]], indices: str = "<u2") -> str:
    """Write a GLB with one cube for every node that names mesh 0. Return its digest."""
    points = np.array(CORNERS, "<f4").tobytes()
    faces = np.array(CUBE, indices).tobytes()
    scene = {
        "nodes": nodes,
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"},
            {
                "bufferView": 1,
                "componentType": 5123 if indices == "<u2" else 5125,
                "count": 36,
                "type": "SCALAR",
            },
        ],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(points)},
            {"buffer": 0, "byteOffset": len(points), "byteLength": len(faces)},
        ],
    }
    text = json.dumps(scene).encode()
    text += b" " * (-len(text) % 4)
    binary = points + faces
    chunks = struct.pack("<I4s", len(text), b"JSON") + text
    chunks += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree() -> list[dict[str, Any]]:
    """Describe a moved and turned box below a moved group, beside a larger skin."""
    half = float(np.sqrt(0.5))
    return [
        {"name": "group", "children": [1, 2], "translation": [0.03, 0, 0], "scale": [2, 2, 2]},
        # 20 mm wide, 40 mm high and 60 mm deep before the quarter turn around the height.
        {
            "name": "box",
            "mesh": 0,
            "scale": [0.005, 0.01, 0.015],
            "rotation": [0, half, 0, half],
            "translation": [0.01, 0.02, 0],
        },
        {"name": "empty"},
        {"name": "skin", "mesh": 0, "scale": [0.2, 0.1, 0.1]},
    ]


def test_a_model_gives_sections_in_whole_millimetres(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the builder on two small bodies and find every box where its scene puts it."""
    source = tmp_path / "source"
    source.mkdir()
    digests = {
        "female": _glb(source / "female.glb", _tree()),
        "male": _glb(source / "male.glb", _tree(), "<u4"),
    }
    output = tmp_path / "pack.json"
    build_sensory_sections.main([str(source), "--output", str(output)], digests, (BODY, SKIN))
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    assert capsys.readouterr().out == f"{digest} {output}\n"
    pack = read_pack(output, digest)
    assert (pack["first"], pack["step"]) == (10, 10)
    # The frame starts five centimetres in front of the female origin.
    for model, back in (("female", -50), ("male", 0)):
        assert pack[model]["sections"] == 19
        assert pack[model]["atlasOnly"] == ["body"]
        box, skin = decode(pack[model])
        # The skin starts 100 mm above the origin, and the box spans 60 to 20 mm above it.
        assert [i for i, section in enumerate(box) if section] == [4, 5, 6, 7]
        for section in box[4:8]:
            [(closed, points)] = section
            assert closed
            assert sorted(points) == [
                (20, back - 10),
                (20, back + 10),
                (80, back - 10),
                (80, back + 10),
            ]
        for section in skin:
            [(closed, points)] = section
            assert closed
            assert {x for x, _y in points} == {-200, 200}
            assert {y for _x, y in points} == {back - 100, back + 100}
    with pytest.raises(ValueError, match="Unexpected reference model female.glb"):
        build_sensory_sections.main([str(source), "--output", str(output)])
    # The group lies above the first plane, 10 mm below the top of the skin.
    high = [
        {"name": "group", "mesh": 0, "scale": [0.01, 0.004, 0.01], "translation": [0, 0.095, 0]},
        *_tree()[1:],
    ]
    digests["female"] = _glb(source / "female.glb", high)
    with pytest.raises(ValueError, match="No section shows body"):
        build_sensory_sections.main([str(source)], digests, (BODY, SKIN))


def test_a_reader_names_the_nodes_of_a_verified_model(tmp_path: Path) -> None:
    """The tree lists only nodes with a mesh, and a changed file is refused."""
    path = tmp_path / "model.glb"
    digest = _glb(path, _tree())
    body = ReferenceBody(path, digest, (0, 0, 0))
    assert (body.members(0), body.members(2), body.members(3)) == ([1], [], [3])
    assert body.name(1) == "box"
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(ValueError, match=r"Unexpected reference model model\.glb"):
        ReferenceBody(path, digest, (0, 0, 0))


def _wall(corners: list[tuple[float, float]], loop: bool) -> tuple[Any, Any]:
    """Raise a wall of two units on a line of X and Z, in centimetres."""
    count = len(corners)
    points = [(x, height, z) for height in (-1, 1) for x, z in corners]
    faces = []
    for one in range(count if loop else count - 1):
        other = (one + 1) % count
        faces += [(one, other, other + count), (one, other + count, one + count)]
    return np.array(points, float), np.array(faces)


def test_a_plane_joins_crossings_to_outlines() -> None:
    """An open wall stays open, a loop closes, and points on a straight line disappear."""
    [bent] = cut(*_wall([(0, 0), (1, 0), (2, 0), (2, 3)], loop=False), 0)
    assert not bent.closed
    assert sorted(bent.points) == [(0, 0), (20, -30), (20, 0)]
    [ring] = cut(*_wall([(0, 0), (2, 0), (2, 1), (0, 1)], loop=True), 0)
    assert ring.closed
    assert set(ring.points) == {(0, 0), (20, 0), (20, -10), (0, -10)}
    # A bulge of 0.9 mm goes, a bulge of 1.1 mm stays.
    for bulge, kept in ((0.09, 2), (0.11, 3)):
        line = [(0, 0), (1, bulge), (2, 0), (2.5, 0.3), (3, 0)]
        [outline] = cut(*_wall(line, loop=False), 0)
        assert len([x for x, _y in outline.points if x <= 20]) == kept


def test_a_plane_keeps_a_flat_ring_and_drops_a_speck() -> None:
    """A ring without an area becomes a line. A ring below one millimetre leaves nothing."""
    [flat] = cut(*_wall([(0, 0), (2, 0), (2, 0.03), (0, 0.03)], loop=True), 0)
    assert not flat.closed
    assert {y for _x, y in flat.points} == {0}
    speck = _wall([(0, 0), (0.02, 0), (0.02, 0.02), (0, 0.02)], loop=True)
    assert cut(*speck, 0) == []


def test_a_plane_crosses_rings_that_touch() -> None:
    """Two rings with one common edge and a triangle without area give both rings."""
    points, faces = _wall([(0, 0), (1, -1), (2, 0), (1, 1)], loop=True)
    # The second ring starts at the first corner of the first ring.
    more, second = _wall([(0, 0), (-1, 1), (-2, 0), (-1, -1)], loop=True)
    joined = np.where(second % 4 == 0, second, second + 8)
    joined = np.concatenate([faces, joined, [[0, 0, 4]]])
    outlines = cut(np.concatenate([points, more]), joined, 0)
    places = {point for outline in outlines for point in outline.points}
    assert places == {(0, 0), (10, 10), (20, 0), (10, -10), (-10, -10), (-20, 0), (-10, 10)}


def test_a_pack_returns_the_outlines_that_it_received() -> None:
    """Signs, large steps, empty sections and open lines survive. A longer stream does not."""
    layers = [
        [[], [Outline(True, [(-3, 4), (500, -400), (7, 0)]), Outline(False, [(0, 0), (-1, -1)])]],
        [[Outline(False, [(9, 9), (9, 10)])], []],
    ]
    reference = {"layers": [["a"], ["b"]], "sections": 2, "packed": encode(layers)}
    assert decode(reference) == layers
    with pytest.raises(ValueError, match="Trailing section data"):
        decode(reference | {"sections": 1})


def test_only_the_reviewed_pack_is_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The published pack carries its recorded digest. An edited or older one is refused."""
    atlas_sections.main()
    assert capsys.readouterr().out.count(" structures, ") == 2
    changed = tmp_path / "pack.json"
    changed.write_text(atlas_sections.PACK.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match=r"Unreviewed section pack pack\.json"):
        read_pack(changed)
    changed.write_text('{"version":2}', encoding="utf-8")
    with pytest.raises(ValueError, match="Unknown section format"):
        read_pack(changed, hashlib.sha256(changed.read_bytes()).hexdigest())


def test_the_pack_names_every_part_of_the_builder() -> None:
    """The parts, their order and colours come from the builder, with no part left out."""
    pack = read_pack()
    assert set(DIGESTS) == set(MODELS)
    for model in MODELS:
        parts = [part for part in PARTS if getattr(part, model)]
        assert pack[model]["layers"] == [[p.key, p.title, p.colour] for p in parts]
        assert pack[model]["atlasOnly"] == [p.key for p in parts if not p.on_body]
        assert pack[model]["layers"][-1][0] == "skin"


def _mesh(model: str) -> dict[str, tuple[Any, Any]]:
    """Read the layers of the 3D body in centimetres."""
    text = (MESHES / f"sensory-{model}-data.js").read_text(encoding="utf-8")
    layers = json.loads(text.split("export const layers = ")[1].split(";")[0])
    raw = gzip.decompress(base64.b64decode(text.split("export const packed = '")[1].split("'")[0]))
    result, offset = {}, 0
    for layer in layers:
        points = np.frombuffer(raw, "<i2", 3 * layer["vertices"], offset).reshape(-1, 3) / 160
        offset += 6 * layer["vertices"]
        faces = np.frombuffer(raw, "<u2", layer["indices"], offset).reshape(-1, 3)
        offset += 2 * layer["indices"]
        result[layer["key"]] = (points, faces.astype(np.int64))
    return result


@pytest.mark.parametrize("model", MODELS)
def test_the_sections_and_the_3d_body_show_the_same_structures(model: str) -> None:
    """Each shared key lies at the same place in both, and the pack lists every other key."""
    pack = read_pack()
    meshes = _mesh(model)
    sections = dict(
        zip([layer[0] for layer in pack[model]["layers"]], decode(pack[model]), strict=True)
    )
    assert set(sections) - set(pack[model]["atlasOnly"]) == set(meshes)
    top = meshes["skin"][0][:, 1].min() * 10
    for key, (points, _faces) in meshes.items():
        own = points * [10, 10, -10]
        found = [
            (x, top + pack["first"] + i * pack["step"], y)
            for i, section in enumerate(sections[key])
            for outline in section
            for x, y in outline.points
        ]
        low, high = np.min(found, axis=0), np.max(found, axis=0)
        # Reducing the 3D body for display moved its surface by up to six millimetres. A
        # structure also ends at most one step beyond its outermost sections.
        assert (own.min(0) - low < 6).all(), key
        assert (high - own.max(0) < 6).all(), key
        assert (low - own.min(0) < [16, 11, 16]).all(), key
        assert (own.max(0) - high < [16, 11, 16]).all(), key
