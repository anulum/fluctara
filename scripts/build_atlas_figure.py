# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Draw the reference bodies on the atlas overview
"""Draw both reference bodies for the overview from the sections of the body page.

The drawing shows each structure from the front. Every section gives the widths that its
outlines cover, and the widths that lie below one another join to one shape. So the
drawing holds no shape that the body page does not hold. An edge can run up to 5 mm beside its
sections. sync_sensory_atlas.py writes the drawing.
"""

from __future__ import annotations

import base64
import gzip
import itertools
import math
from collections.abc import Sequence
from html import escape
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from scripts.atlas_sections import MODELS, Section, decode
else:
    from atlas_sections import MODELS, Section, decode

START, END = "<!-- structures:start -->", "<!-- structures:end -->"
#: Structures for which the card on the body page lists measured values.
MEASURED = {
    "skin": "measured values",
    "vessels": "values of pig blood",
    "visceral": "values of pig blood",
    "liver": "values of pig liver",
    "breasts": "values of rat tissue",
    "thighs": "values of forearm and pig muscle",
    "fat": "values of forearm and pig fat",
}
#: Millimetres for each unit of the drawing. A section covers half a step on either side.
UNIT = 5
type Span = tuple[int, int]

# Soften the light at organ edges without changing the hit areas or their section colours.
EDGE_LIGHT = (
    '<defs><filter id="atlasEdge" color-interpolation-filters="sRGB">'
    '<feGaussianBlur in="SourceAlpha" stdDeviation="2.2"/>'
    '<feDiffuseLighting surfaceScale="8" diffuseConstant="1.2">'
    '<feDistantLight azimuth="225" elevation="48"/></feDiffuseLighting>'
    '<feComposite in2="SourceGraphic" operator="arithmetic" k1=".68" k3=".32"/>'
    "</filter></defs>"
)


def spans(section: Section) -> list[Span]:
    """Return the widths that the outlines of one section cover, joined where they meet."""
    joined: list[Span] = []
    for left, right in sorted(
        (min(x for x, _y in points), max(x for x, _y in points)) for _closed, points in section
    ):
        first = round(left / UNIT)
        last = max(round(right / UNIT), first + 1)
        if joined and first <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(last, joined[-1][1]))
        else:
            joined.append((first, last))
    return joined


def shapes(sections: Sequence[Section]) -> list[tuple[int, list[Span]]]:
    """Join widths of neighbouring sections that touch only each other.

    Each shape is the number of its first section and one width for every section it covers.
    A speck of one section and at most ten millimetres is left out, unless nothing else remains.
    """
    result: list[tuple[int, list[Span]]] = []
    above: list[list[Span]] = []
    for number, section in enumerate(sections):
        row = spans(section)

        def touching(one: Span, others: Sequence[Span]) -> list[int]:
            return [i for i, two in enumerate(others) if one[0] < two[1] and two[0] < one[1]]

        ends = [shape[-1] for shape in above]
        current = []
        for span in row:
            over = touching(span, ends)
            if len(over) == 1 and len(touching(ends[over[0]], row)) == 1:
                current.append(above[over[0]])
                current[-1].append(span)
            else:
                current.append([span])
                result.append((number, current[-1]))
        above = current
    large = [shape for shape in result if len(shape[1]) > 1 or shape[1][0][1] - shape[1][0][0] > 2]
    return large or result


def _ease(edge: Sequence[Span]) -> list[Span]:
    """Keep the points of an edge that lie more than one unit beside the line around them."""
    (x, y), (u, v) = edge[0], edge[-1]
    away = [abs((p - x) * (v - y) - (q - y) * (u - x)) for p, q in edge]
    worst = max(range(len(edge)), key=away.__getitem__)
    if away[worst] <= math.hypot(u - x, v - y):
        return [edge[0], edge[-1]]
    return _ease(edge[: worst + 1])[:-1] + _ease(edge[worst:])


def _path(first: int, widths: Sequence[Span], half: int) -> str:
    """Trace a shape down its left edge and up its right edge."""
    rows = [2 * half * (first + i) for i in range(len(widths))]
    ends = [rows[0] - half, *rows, rows[-1] + half]
    sides = [
        [(x, y) for x, y in zip([edge[0], *edge, edge[-1]], ends, strict=True)]
        for edge in zip(*widths, strict=True)
    ]
    corners = _ease(sides[0]) + _ease(sides[1])[::-1]
    moves = [f"{b[0] - a[0]} {b[1] - a[1]}" for a, b in itertools.pairwise(corners)]
    return f"M{corners[0][0]} {corners[0][1]}l{' '.join(moves)}z".replace(" -", "-")


def skin_profile(section: Section, radius: int, step: int) -> list[float]:
    """Take the frontmost intersection with each column through a skin section.

    X and Y are millimetres from the Sensory origin. Y increases towards the back.
    Half-open segments count shared endpoints once. Never bridge an open outline.
    """
    row = [math.inf] * (2 * radius)
    for closed, points in section:
        vertices = [*points, *points[:1]] if closed else points
        for (x, y), (u, v) in itertools.pairwise(vertices):
            if u < x:
                x, y, u, v = u, v, x, y
            start = math.ceil(x / step - 0.5)
            stop = math.ceil(u / step - 0.5)
            for column in range(start, stop):
                distance = (column + 0.5) * step - x
                depth = y + (v - y) * distance / (u - x)
                slot = column + radius
                row[slot] = min(row[slot], depth)
    return row


def _light(depth: float, left: float, right: float, above: float, below: float, step: int) -> int:
    """Quantise grazing light on the reference skin. Zero stays transparent outside."""
    if not math.isfinite(depth):
        return 0

    def slope(a: float, b: float) -> float:
        # Reject jumps to another surface, such as a hand beside a thigh.
        before = abs(a - depth) <= 3 * step
        after = abs(b - depth) <= 3 * step
        if not (before or after):
            return 0
        return ((b if after else depth) - (a if before else depth)) / ((before + after) * step)

    dx, dy = slope(left, right), slope(above, below)
    facing = 1 / math.hypot(dx, dy, 1)
    diffuse = max(0, (0.64 - 0.6 * dx - 0.48 * dy) * facing)
    return 1 + round(24 * diffuse + 6 * (1 - facing) ** 2)


def _relief(skin: Sequence[Section], radius: int, rows: int, step: int) -> str:
    """Pack lighting only, one byte per sample, aligned with the SVG at the feet."""
    width = 2 * radius
    empty = [math.inf] * width
    profiles = [skin_profile(section, radius, step) for section in skin]
    tones = bytearray(width * (rows - len(skin)))
    for i, row in enumerate(profiles):
        above = profiles[i - 1] if i else empty
        below = profiles[i + 1] if i + 1 < len(profiles) else empty
        padded = [math.inf, *row, math.inf]
        for j, depth in enumerate(row):
            tones.append(_light(depth, padded[j], padded[j + 2], above[j], below[j], step))
    packed = gzip.compress(bytes(tones), compresslevel=9, mtime=0)
    # Match the section pack across Python versions that expose the OS in byte ten.
    return base64.b64encode(packed[:9] + b"\xff" + packed[10:]).decode("ascii")


def _drawing(
    pack: dict[str, Any], model: str, planes: Sequence[Sequence[Section]], radius: int, rows: int
) -> str:
    """Draw one body at the shared scale, with its original vector links above the light."""
    reference = pack[model]
    step = pack["step"]
    half = step // (2 * UNIT)
    layers = list(zip(reference["layers"], planes, strict=True))
    links = [
        f'<a href="./body.html#structure/{model}/{key}" tabindex="-1"><path fill="{colour}" '
        f'd="{"".join(_path(first, widths, half) for first, widths in shapes(sections))}"/></a>'
        for (key, _title, colour), sections in reversed(layers)
    ]
    width = 2 * radius
    top = -half - (rows - reference["sections"]) * 2 * half
    box = f"{-width * half} {top} {width * 2 * half} {rows * 2 * half}"
    light = _relief(planes[-1], radius, rows, step)
    definitions = EDGE_LIGHT if model == MODELS[0] else ""
    return (
        '<div class="atlas-model">'
        f'<canvas hidden width="{width}" height="{rows}" data-relief="{light}"></canvas>'
        f'<svg viewBox="{box}" class="atlas-{model}">{definitions}{"".join(links)}</svg></div>'
    )


def _pair(pack: dict[str, Any]) -> str:
    """Use a single scale and the same origin for both models from the reviewed pack."""
    planes = {model: decode(pack[model]) for model in MODELS}
    rows = max(pack[model]["sections"] for model in MODELS)
    extent = max(
        abs(x)
        for layers in planes.values()
        for section in layers[-1]
        for _closed, points in section
        for x, _y in points
    )
    radius = math.ceil(extent / pack["step"])
    figures = "".join(_drawing(pack, key, planes[key], radius, rows) for key in MODELS)
    sources = {"female": "HBM637.DWBM.744", "male": "HBM833.WZWN.425"}
    links = "".join(
        f'<a href="https://doi.org/10.48539/{sources[key]}">{key.title()} '
        f"<span>{pack[key]['sections']} sections</span></a>"
        for key in MODELS
    )
    return (
        '<div class="atlas-pair">'
        f'<div id="atlasReferences" class="atlas-figure" aria-hidden="true">{figures}'
        '<p id="structureName">Female and male reference body</p></div>'
        f'<div class="atlas-origins">{links}</div>'
        '<p class="atlas-credit"><small>Drawn by FLUCTARA from HuBMAP reference organs v1.10. '
        "K. Browne &amp; H. Schlehlein (2026), "
        '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. '
        f"Front views at the same scale. The sections are {pack['step']} mm apart. "
        "Shading follows each reference surface. Tissue measurements are listed separately."
        "</small></p></div>"
    )


def section(pack: dict[str, Any]) -> str:
    """Return the drawings and the list of structures with links to their cards."""
    names: dict[str, tuple[str, str]] = {}
    for model in MODELS:
        for key, title, _colour in pack[model]["layers"]:
            names.setdefault(key, (title, model))
    items = []
    for key, (title, model) in sorted(names.items(), key=lambda item: item[1][0]):
        note = f"<small>{MEASURED[key]}</small>" if key in MEASURED else ""
        link = f'<a href="./body.html#structure/{model}/{key}">{escape(title)}</a>'
        items.append(f"<li>{link}{note}</li>")
    return (
        '<section class="atlas-start" aria-labelledby="atlasStart">\n'
        f"{_pair(pack)}\n"
        '<div><h2 id="atlasStart">Start with the body</h2>\n'
        f"<p>Choose one of {len(names)} structures. Its card says where it lies, what this atlas "
        "has measured values for, how certain they are and where nothing is known. The drawing "
        "shows the female and the male reference body from the front.</p>\n"
        f"<ul>{''.join(items)}</ul>\n"
        "</div>\n"
        "</section>"
    )


def apply_figure(index: str, pack: dict[str, Any]) -> str:
    """Write the section between its markers on the overview."""
    if index.count(START) != 1 or index.count(END) != 1:
        raise ValueError("Expected one place for the body on the overview")
    before, rest = index.split(START)
    return f"{before}{START}\n{section(pack)}\n{END}{rest.split(END)[1]}"
