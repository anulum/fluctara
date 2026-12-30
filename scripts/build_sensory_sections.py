# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cut the HuBMAP reference bodies into transverse sections
"""Write the section pack of the atlas from the pinned HuBMAP models.

Run python -m scripts.build_sensory_sections SOURCE with the folder that holds both files
which hubmap_models.py describes. Compare the new pack with the old one, then record the
printed digest in atlas_sections.py.

Every plane crosses the triangles of a structure in short segments. Segments that share a
mesh edge join to one outline. An outline keeps its outermost points on all four sides
and every point that lies more than one millimetre from the simplified line. Then it is
rounded to whole millimetres. An outline that rounds to one point is left out.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scripts.atlas_sections import MODELS, PACK, VERSION, Outline, encode
from scripts.hubmap_models import DIGESTS, ORIGINS, Faces, Points, ReferenceBody

FIRST, STEP = 10, 10
TOLERANCE = 1.0
#: The last height in tenths of a millimetre that a #hra1 address may name.
ENDS = {"female": 16664, "male": 18314}


class Part(NamedTuple):
    """One structure of the atlas and its scene nodes in both models."""

    key: str
    title: str
    colour: str
    female: tuple[int, ...]
    male: tuple[int, ...]
    #: False for a structure that the 3D body of the Sensory page does not show.
    on_body: bool = True


#: From the structure that is drawn last, on top, to the skin.
PARTS = (
    Part("heart", "Heart", "#f5695c", (715,), (677,)),
    Part("air", "Trachea and bronchi", "#67ebdb", (937,), (897,)),
    Part("larynx", "Larynx", "#9fe3b4", (926,), (886,), on_body=False),
    Part(
        "mouth",
        "Mouth, tongue and teeth",
        "#f2a48f",
        (504, 505, 508, 509, 512, 518, 522),
        (465, 466, 469, 470, 473, 479, 483),
        on_body=False,
    ),
    Part("glands", "Salivary glands", "#e6c36a", (494,), (455,), on_body=False),
    Part("tonsils", "Palatine tonsils", "#f29bb0", (587,), (549,), on_body=False),
    Part("thymus", "Thymus", "#d7a6e8", (992,), (962,), on_body=False),
    Part("vessels", "Cardiac vessels and great vessels", "#ef8878", (841,), (770,)),
    Part("brain", "Brain regions", "#ba9aff", (85,), (39,)),
    Part("cord", "Spinal cord", "#ffda71", (373,), (8,)),
    Part("optic", "Ocular nerves", "#ffcf6a", (78,), (327,)),
    Part("eyes", "Eyes", "#83e1e8", (27,), (334,)),
    Part("kidneys", "Kidneys", "#e1758c", (605,), (607,)),
    Part("gallbladder", "Gallbladder", "#8fd16a", (601,), (563,), on_body=False),
    Part("bileducts", "Bile and pancreatic ducts", "#c8dc6e", (564,), (525,), on_body=False),
    Part("pancreas", "Pancreas", "#f0c090", (558,), (519,), on_body=False),
    Part("spleen", "Spleen", "#b98be0", (986,), (948,), on_body=False),
    Part("ureters", "Renal pelvis and ureters", "#f0d38a", (666,), (571,), on_body=False),
    Part("bladder", "Urinary bladder", "#e3ad73", (706,), (664,)),
    Part("urethra", "Urethra", "#f3cf9b", (), (673,), on_body=False),
    Part("spine", "Vertebral column", "#e2d9c8", (1016,), (1052,)),
    Part("pelvis", "Pelvic bones", "#e2d9c8", (1006,), (967,)),
    Part("sternum", "Sternum", "#e2d9c8", (1004, 1005), (), on_body=False),
    Part("uterus", "Uterus and cervix", "#eb91b6", (477,), ()),
    Part("ovaries", "Ovaries", "#ffc775", (474,), ()),
    Part("tubes", "Uterine tubes", "#ed9ebe", (439,), ()),
    Part("vagina", "Vagina", "#f3b3cc", (437,), (), on_body=False),
    Part("prostate", "Prostate", "#eb91b6", (), (433,)),
    Part("ducts", "Seminal vesicle and ducts", "#ffc775", (), (427,)),
    Part(
        "visceral",
        "Vessels of the abdomen and pelvis",
        "#e4705f",
        (734, 762, 771, 815, 820, 825),
        (717, 761, 822, 827, 832),
        on_body=False,
    ),
    Part("liver", "Liver", "#d98a5f", (525,), (486,), on_body=False),
    Part("colon", "Large intestine", "#e9a27c", (590,), (552,), on_body=False),
    Part("intestine", "Small intestine", "#f2b8a0", (576,), (537,), on_body=False),
    Part("lungs", "Lungs", "#5ac4cc", (891,), (851,)),
    Part("legs", "Leg bones and knee joints", "#e2d9c8", (1099,), (991,), on_body=False),
    Part("thighs", "Thigh muscles (rectus femoris)", "#c9605a", (419,), (403,), on_body=False),
    Part("breasts", "Breasts", "#f0a8c0", (7,), (), on_body=False),
    Part("fat", "Samples of abdominal fat", "#f4dc8a", (2, 489), (2, 565), on_body=False),
    Part("skin", "Skin", "#63d5e9", (6,), (6,)),
)


def _surface(body: ReferenceBody, roots: Sequence[int]) -> tuple[Points, Faces]:
    """Join the meshes of one structure. Vertices at the same place become one."""
    points, faces, count = [], [], 0
    for root in roots:
        for node in body.members(root):
            vertices, triangles = body.surface(node)
            points.append(vertices)
            faces.append(triangles + count)
            count += len(vertices)
    places, inverse = np.unique(np.rint(np.concatenate(points) * 1e4), axis=0, return_inverse=True)
    return places / 1e4, inverse.reshape(-1)[np.concatenate(faces)]


def _walk(links: Faces, count: int) -> list[list[int]]:
    """Join pairs of numbered crossings to paths. Open ends come first, then the loops."""
    neighbours: list[list[tuple[int, int]]] = [[] for _ in range(count)]
    for link, (one, other) in enumerate(links.tolist()):
        if one != other:
            neighbours[one].append((other, link))
            neighbours[other].append((one, link))
    used: set[int] = set()
    paths = []
    ends = [place for place in range(count) if len(neighbours[place]) != 2]
    for start in [*ends, *range(count)]:
        path = [start]
        while step := next((s for s in neighbours[path[-1]] if s[1] not in used), None):
            path.append(step[0])
            used.add(step[1])
        if len(path) > 1:
            paths.append(path)
    return paths


def _simplify(line: Points) -> Points:
    """Drop the points within the tolerance of the line between their kept neighbours."""
    keep = np.zeros(len(line), bool)
    keep[[0, -1, *line.argmin(0), *line.argmax(0)]] = True
    marks = np.flatnonzero(keep).tolist()
    spans = list(zip(marks, marks[1:], strict=False))
    while spans:
        first, last = spans.pop()
        if last - first < 2:
            continue
        way = line[last] - line[first]
        offsets = line[first + 1 : last] - line[first]
        # The nearest place between both ends. Ends that meet leave their common place.
        share = np.clip(offsets @ way / max(float(way @ way), 1e-12), 0, 1)
        far = np.hypot(*(offsets - share[:, None] * way).T)
        worst = int(far.argmax())
        if far[worst] > TOLERANCE:
            middle = first + 1 + worst
            keep[middle] = True
            spans += [(first, middle), (middle, last)]
    return line[keep]


def cut(points: Points, faces: Faces, level: float) -> list[Outline]:
    """Return the outlines of a surface in one plane, in whole millimetres.

    ``faces`` holds the triangles that the plane crosses. An edge crosses it if one end lies
    below the level and the other does not, so each triangle gives exactly one segment.
    """
    below = points[:, 1] >= level
    edges = np.stack([faces, np.roll(faces, -1, axis=1)], axis=2)
    first, second = below[edges[:, :, 0]], below[edges[:, :, 1]]
    crossed = np.sort(edges[first != second], axis=1)
    places, links = np.unique(crossed, axis=0, return_inverse=True)
    one, other = points[places[:, 0]], points[places[:, 1]]
    share = (level - one[:, 1]) / (other[:, 1] - one[:, 1])
    spots = (one + share[:, None] * (other - one))[:, [0, 2]] * [10, -10]
    outlines = []
    for path in _walk(links.reshape(-1, 2), len(places)):
        line = np.rint(_simplify(spots[path])).astype(int)
        line = line[np.r_[True, (np.diff(line, axis=0) != 0).any(1)]]
        closed = path[0] == path[-1] and len(line) > 3
        kept = [(int(x), int(y)) for x, y in (line[:-1] if closed else line)]
        if len(kept) > 1:
            outlines.append(Outline(closed, kept))
    return outlines


def reference(body: ReferenceBody, model: str, parts: Sequence[Part]) -> dict[str, object]:
    """Cut every structure of one body. The skin, listed last, gives the first plane."""
    named = [(part, roots) for part in parts if (roots := getattr(part, model))]
    surfaces = [_surface(body, roots) for _part, roots in named]
    heights = surfaces[-1][0][:, 1]
    levels = np.arange(heights.min() + FIRST / 10, heights.max(), STEP / 10)
    layers = []
    for (part, _roots), (points, faces) in zip(named, surfaces, strict=True):
        corners = points[faces][:, :, 1]
        low, high = corners.min(1), corners.max(1)
        sections = [cut(points, faces[(low < y) & (high >= y)], y) for y in levels]
        if not any(sections):
            raise ValueError(f"No section shows {part.key}")
        layers.append(sections)
    return {
        "sections": len(levels),
        "end": ENDS[model],
        "atlasOnly": [part.key for part, _roots in named if not part.on_body],
        "layers": [[part.key, part.title, part.colour] for part, _roots in named],
        "packed": encode(layers),
    }


def build(source: Path, digests: Mapping[str, str], parts: Sequence[Part]) -> str:
    """Return the pack of both reference bodies as one line of JSON."""
    pack: dict[str, object] = {"version": VERSION, "first": FIRST, "step": STEP}
    for model in MODELS:
        body = ReferenceBody(source / f"{model}.glb", digests[model], ORIGINS[model])
        pack[model] = reference(body, model, parts)
    return json.dumps(pack, separators=(",", ":")) + "\n"


def main(
    arguments: Sequence[str] | None = None,
    digests: Mapping[str, str] = DIGESTS,
    parts: Sequence[Part] = PARTS,
) -> None:
    """Write the pack and print its digest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=PACK)
    args = parser.parse_args(arguments)
    content = build(args.source, digests, parts).encode()
    args.output.write_bytes(content)
    print(hashlib.sha256(content).hexdigest(), args.output)


if __name__ == "__main__":
    main()
