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


def _drawing(pack: dict[str, Any], model: str) -> str:
    """Draw one body, the skin first and the smallest listed structures last."""
    reference = pack[model]
    half = pack["step"] // (2 * UNIT)
    layers = list(zip(reference["layers"], decode(reference), strict=True))
    links = [
        f'<a href="./body.html#structure/{model}/{key}" tabindex="-1"><path fill="{colour}" '
        f'd="{"".join(_path(first, widths, half) for first, widths in shapes(sections))}"/></a>'
        for (key, _title, colour), sections in reversed(layers)
    ]
    skin = [span for section in layers[-1][1] for span in spans(section)]
    left, right = min(span[0] for span in skin), max(span[1] for span in skin)
    box = f"{left} {-half} {right - left} {2 * half * reference['sections']}"
    return f'<svg viewBox="{box}" class="atlas-{model}">{"".join(links)}</svg>'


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
        f'<div class="atlas-figure" aria-hidden="true">{_drawing(pack, "female")}'
        f"{_drawing(pack, 'male')}"
        '<p id="structureName">Female and male reference body</p></div>\n'
        '<div><h2 id="atlasStart">Start with the body</h2>\n'
        f"<p>Choose one of {len(names)} structures. Its card says where it lies, what this atlas "
        "has measured values for, how certain they are and where nothing is known. The drawing "
        "shows the female and the male reference body from the front.</p>\n"
        f"<ul>{''.join(items)}</ul>\n"
        "<p><small>Drawn by FLUCTARA from HuBMAP reference organs v1.10, "
        '<a href="https://doi.org/10.48539/HBM637.DWBM.744">female</a> and '
        '<a href="https://doi.org/10.48539/HBM833.WZWN.425">male</a>, '
        "K. Browne &amp; H. Schlehlein (2026), CC BY 4.0.</small></p></div>\n"
        "</section>"
    )


def apply_figure(index: str, pack: dict[str, Any]) -> str:
    """Write the section between its markers on the overview."""
    if index.count(START) != 1 or index.count(END) != 1:
        raise ValueError("Expected one place for the body on the overview")
    before, rest = index.split(START)
    return f"{before}{START}\n{section(pack)}\n{END}{rest.split(END)[1]}"
