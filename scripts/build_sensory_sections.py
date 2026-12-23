# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reconstruct HuBMAP reference contours
"""Derive the offline transverse sections from the two shipped Sensory meshes.

All geometry here is in centimetres. The source modules carry HuBMAP CC BY
attribution and derive from the pinned GLBs in build_sensory_hra.py.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import struct
import zlib
from bisect import bisect_left, insort
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.build_sensory_atlas import SITE, digest, replace_one
else:
    from build_sensory_atlas import SITE, digest, replace_one

MESHES = SITE.parents[1] / "docs/site/js"
PINS = {
    "female": "1c8a37aa7a762d29232f780381b22a435f6cddf933635ca96243b10cfcf9beb7",
    "male": "5e87f8aae92264816a75d4767e084a9a9ae3a07e13c117f388eaefc150ef0f36",
}
WIDTH, HEIGHT, PIXEL = 253, 120, 0.45
STEP, OFFSET = 1.5, 0.141
type Point = tuple[float, float, float]
type Pixel = tuple[int, int]


@dataclass
class Layer:
    """One triangular surface in the fixed Sensory frame."""

    labels: list[str]
    vertices: list[Point]
    triangles: bytes


def _read(path: Path, pin: str) -> list[Layer]:
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != pin:
        raise ValueError(f"Unrecognised reference mesh: {path.name}")
    text = source.decode()
    layers = json.loads(text.split("export const layers = ")[1].split(";")[0])
    payload = text.split("export const packed = '")[1].split("'")[0]
    raw = gzip.decompress(base64.b64decode(payload, validate=True))
    offset = 0
    result = []
    for layer in layers:
        end = offset + 6 * layer["vertices"]
        vertices = [
            (x / 160, y / 160, z / 160) for x, y, z in struct.iter_unpack("<hhh", raw[offset:end])
        ]
        offset = end + 2 * layer["indices"]
        labels = [layer[k] for k in ("key", "title", "colour")]
        result.append(Layer(labels, vertices, raw[end:offset]))
    if offset != len(raw) or result[-1].labels[0] != "skin":
        raise ValueError("Invalid reference layout")
    return result


def _levels(layers: list[Layer]) -> list[float]:
    bounds = []
    for layer in layers:
        heights = [v[1] for v in layer.vertices]
        bounds.append((min(heights), max(heights)))
    top, bottom = bounds[-1]
    start = top + OFFSET
    levels: list[float] = []
    while (height := start + len(levels) * STEP) < bottom:
        levels.append(height)
    # Keep small structures between the regular planes. Offset the extra
    # plane slightly to avoid coinciding with vertices at the midpoint.
    for lo, hi in bounds:
        if not any(lo < y < hi for y in levels):
            insort(levels, (lo + hi) * 0.5 + 0.001)
    return levels


def _line(row: set[int], a: Pixel, b: Pixel) -> None:
    """Rasterise a closed segment with integer Bresenham error accumulation."""
    x, y = a
    dx, dy = abs(b[0] - x), abs(b[1] - y)
    sx, sy = 1 if x < b[0] else -1, 1 if y < b[1] else -1
    error = dx - dy
    while True:
        row.add(y * WIDTH + x)
        if (x, y) == b:
            return
        twice = 2 * error
        if twice >= -dy:
            error -= dy
            x += sx
        if twice <= dx:
            error += dx
            y += sy


def _cross(p: Point, q: Point, y: float) -> Pixel:
    t = (y - p[1]) / (q[1] - p[1])
    x = p[0] + t * (q[0] - p[0])
    z = p[2] + t * (q[2] - p[2])
    u, v = round((x + 57) / PIXEL), round((27 - z) / PIXEL)
    if not (0 <= u < WIDTH and 0 <= v < HEIGHT):
        raise ValueError("Contour outside the reference grid")
    return u, v


def _sections(layer: Layer, levels: list[float]) -> bytes:
    rows: list[set[int]] = [set() for _ in levels]
    for i, j, k in struct.iter_unpack("<HHH", layer.triangles):
        a, b, c = layer.vertices[i], layer.vertices[j], layer.vertices[k]
        first = bisect_left(levels, min(a[1], b[1], c[1]))
        stop = bisect_left(levels, max(a[1], b[1], c[1]), first)
        for n in range(first, stop):
            y = levels[n]
            # Half-open edges give exactly two crossings even at a vertex.
            start, end = [
                _cross(p, q, y) for p, q in ((a, b), (b, c), (c, a)) if (p[1] > y) != (q[1] > y)
            ]
            _line(rows[n], start, end)
    if not any(rows):
        raise ValueError(f"No sections for {layer.labels[0]}")
    stream = bytearray()
    for row in rows:
        stream.extend(struct.pack("<H", len(row)))
        previous = 0
        for index in sorted(row):
            stream.extend(struct.pack("<H", index - previous))
            previous = index
    return bytes(stream)


def _reference(layers: list[Layer]) -> dict[str, object]:
    levels = _levels(layers)
    stream = b"".join(_sections(layer, levels) for layer in layers)
    # All low bytes come first, then all high bytes. Most high bytes are zero,
    # which saves 9,728 base64 bytes in the two embedded contour streams. The
    # window and memory level are the smallest result of a search over both.
    # Keep the gzip header platform-independent.
    encoder = zlib.compressobj(level=9, wbits=16 + 14, memLevel=5)
    compressed = encoder.compress(stream[0::2] + stream[1::2]) + encoder.flush()
    compressed = compressed[:9] + b"\xff" + compressed[10:]
    return {
        "levels": [round(v - levels[0] + OFFSET, 3) for v in levels],
        "layers": [layer.labels for layer in layers],
        "packed": base64.b64encode(compressed).decode("ascii"),
    }


def rebuild(template: str, meshes: Path = MESHES) -> str:
    """Replace the geometry and script integrity hash in a trusted standalone viewer."""
    data: dict[str, object] = {"version": 2, "width": WIDTH, "height": HEIGHT, "pix": PIXEL}
    for sex, pin in PINS.items():
        data[sex] = _reference(_read(meshes / f"sensory-{sex}-data.js", pin))
    script = template.split("<script>")[1].split("</script>")[0]
    marker = "const pack="
    prefix, sep, tail = script.partition(marker)
    if not sep or ";" not in tail:
        raise ValueError("Missing section payload")
    replacement = (
        prefix + marker + json.dumps(data, separators=(",", ":")) + ";" + tail.split(";", 1)[1]
    )
    result = replace_one(template, script, replacement)
    return replace_one(result, digest(script), digest(replacement))


def main() -> None:
    """Check the published geometry or emit a new self-contained HTML file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = (SITE / "body.html").read_text(encoding="utf-8")
    rebuilt = rebuild(source)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(rebuilt)
    elif source != rebuilt:
        parser.error("Section pack differs from the reference meshes")
    else:
        print("Both section sets match the Sensory reference meshes.")


if __name__ == "__main__":
    main()
