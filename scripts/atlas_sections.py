# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hold the sampled outlines of the reference bodies
"""Read, write and check the section pack of the whole-body atlas page.

``body-sections.json`` holds both reference bodies as outlines in whole millimetres. X
points to the anatomical left of the body, Y to its back, and both start at the origin
of the Sensory frame. Section ``i`` lies ``first + i * step`` millimetres below the top
of the head.

``packed`` is base64 of one gzip stream of unsigned 16-bit words. Its first half holds
the low byte of every word, its second half the high bytes. For each layer and then for
each section the words give the number of outlines. An outline starts with twice its
number of points, plus one if it is closed. Its first point is relative to the first
point of the previous outline in the section, or to the origin. Every other point is
relative to the point before it. A signed distance ``d`` is stored as ``2d`` or, below
zero, as ``-2d - 1``. The last point of a closed outline joins the first one.

Run without arguments to check the pack against its recorded digest.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import zlib
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

PACK = Path(__file__).resolve().parent / "atlas/body-sections.json"
#: The digest of the pack that build_sensory_sections.py wrote from the pinned models.
DIGEST = "f41a32a8485a1ee62444e37504a21d9cb94c7f3096121c0d7e12ccc8bebbfd1f"
VERSION = 3
MODELS = ("female", "male")


class Outline(NamedTuple):
    """One line around a structure in one section."""

    closed: bool
    points: Sequence[tuple[int, int]]


type Section = Sequence[Outline]


def _words(layers: Sequence[Sequence[Section]]) -> Iterator[int]:
    """Yield the numbers of every layer in stream order."""

    def fold(distance: int) -> int:
        return 2 * distance if distance >= 0 else -2 * distance - 1

    for sections in layers:
        for section in sections:
            yield len(section)
            start = (0, 0)
            for closed, points in section:
                yield 2 * len(points) + closed
                previous = start
                for point in points:
                    yield fold(point[0] - previous[0])
                    yield fold(point[1] - previous[1])
                    previous = point
                start = points[0]


def encode(layers: Sequence[Sequence[Section]]) -> str:
    """Pack the outlines of every layer, one list of outlines for each section."""
    words = b"".join(word.to_bytes(2, "little") for word in _words(layers))
    encoder = zlib.compressobj(level=9, wbits=16 + zlib.MAX_WBITS, memLevel=9)
    packed = encoder.compress(words[0::2] + words[1::2]) + encoder.flush()
    # The tenth byte names the operating system of the writer.
    return base64.b64encode(packed[:9] + b"\xff" + packed[10:]).decode("ascii")


def decode(reference: dict[str, Any]) -> list[list[list[Outline]]]:
    """Return the outlines of one reference body for each layer and section."""
    planes = gzip.decompress(base64.b64decode(reference["packed"], validate=True))
    middle = len(planes) // 2
    words = iter(
        [low + 256 * high for low, high in zip(planes[:middle], planes[middle:], strict=True)]
    )

    def distance() -> int:
        word = next(words)
        return -(word + 1) // 2 if word % 2 else word // 2

    layers = []
    for _layer in reference["layers"]:
        sections = []
        for _section in range(reference["sections"]):
            outlines: list[Outline] = []
            for _outline in range(next(words)):
                size, closed = divmod(next(words), 2)
                x, y = outlines[-1].points[0] if outlines else (0, 0)
                points = []
                for _point in range(size):
                    x, y = x + distance(), y + distance()
                    points.append((x, y))
                outlines.append(Outline(bool(closed), points))
            sections.append(outlines)
        layers.append(sections)
    if next(words, None) is not None:
        raise ValueError("Trailing section data")
    return layers


def read_pack(path: Path = PACK, digest: str = DIGEST) -> dict[str, Any]:
    """Return the pack after comparing it with the digest of the reviewed build."""
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Unreviewed section pack {path.name}")
    pack = json.loads(content)
    if pack["version"] != VERSION:
        raise ValueError("Unknown section format")
    return dict(pack)


def main() -> None:
    """Check the reviewed pack and name what it holds."""
    pack = read_pack()
    for model in MODELS:
        layers = decode(pack[model])
        outlines = sum(len(section) for sections in layers for section in sections)
        print(f"{model}: {len(layers)} structures, {outlines} outlines")


if __name__ == "__main__":
    main()
