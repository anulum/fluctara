# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Draw the reference bodies on the atlas overview
"""Draw both reference bodies for the overview from the sections of the body page.

Each band of the drawing is one section seen from the front. A band covers the
columns that the outline of a structure occupies, so the drawing holds no
shape that the body page does not hold. sync_sensory_atlas.py writes it.
"""

from __future__ import annotations

import base64
import gzip
import json
from html import escape
from typing import Any

START, END = "<!-- structures:start -->", "<!-- structures:end -->"
#: Structures for which the card on the body page lists measured values.
MEASURED = {"skin": "measured values", "vessels": "values of pig blood"}
type Rows = list[list[int]]


def read_pack(page: str) -> dict[str, Any]:
    """Return the embedded section pack of the standalone body page."""
    pack, _ = json.JSONDecoder().raw_decode(page.split("const pack=", 1)[1])
    if pack["version"] != 2:
        raise ValueError("Unknown section format")
    return dict(pack)


def structures(pack: dict[str, Any], model: str) -> list[tuple[str, str, str, Rows]]:
    """Decode the outline cells of every structure, one list for each section."""
    reference = pack[model]
    planes = gzip.decompress(base64.b64decode(reference["packed"], validate=True))
    middle = len(planes) // 2
    words = iter(
        [low + 256 * high for low, high in zip(planes[:middle], planes[middle:], strict=True)]
    )
    result = []
    for key, title, colour in reference["layers"]:
        rows: Rows = []
        for _level in reference["levels"]:
            cell, cells = 0, []
            for _point in range(next(words)):
                cell += next(words)
                cells.append(cell)
            rows.append(cells)
        result.append((key, title, colour, rows))
    if next(words, None) is not None:
        raise ValueError("Trailing section data")
    return result


def _bands(rows: Rows, levels: list[float], width: int, pixel: float) -> str:
    """Join neighbouring columns of each section into horizontal strokes."""
    path = []
    for cells, level in zip(rows, levels, strict=True):
        columns = sorted({cell % width for cell in cells})
        starts = [x for x in columns if x - 1 not in columns]
        ends = [x for x in columns if x + 1 not in columns]
        height = f"{level / pixel:.0f}"
        path += [f"M{a} {height}h{b - a + 1}" for a, b in zip(starts, ends, strict=True)]
    return "".join(path)


def _drawing(pack: dict[str, Any], model: str) -> str:
    """Draw one body, the skin first and the smallest listed structures last."""
    levels, width, pixel = pack[model]["levels"], pack["width"], pack["pix"]
    shapes = [
        f'<a href="./body.html#structure/{model}/{key}" tabindex="-1">'
        f'<path stroke="{colour}" d="{_bands(rows, levels, width, pixel)}"/></a>'
        for key, _title, colour, rows in reversed(structures(pack, model))
    ]
    height = round(levels[-1] / pixel) + 4
    return f'<svg viewBox="0 0 {width} {height}" class="atlas-{model}">{"".join(shapes)}</svg>'


def section(body: str) -> str:
    """Return the drawings and the list of structures with links to their cards."""
    pack = read_pack(body)
    names: dict[str, tuple[str, str]] = {}
    for model in ("female", "male"):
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
        "has measured values for, how certain they are and where nothing is known. Each band is "
        "one section of the female or the male reference body.</p>\n"
        f"<ul>{''.join(items)}</ul>\n"
        "<p><small>Drawn by FLUCTARA from HuBMAP reference organs v1.10, "
        '<a href="https://doi.org/10.48539/HBM637.DWBM.744">female</a> and '
        '<a href="https://doi.org/10.48539/HBM833.WZWN.425">male</a>, '
        "K. Browne &amp; H. Schlehlein (2026), CC BY 4.0.</small></p></div>\n"
        "</section>"
    )


def apply_figure(index: str, body: str) -> str:
    """Write the section between its markers on the overview."""
    if index.count(START) != 1 or index.count(END) != 1:
        raise ValueError("Expected one place for the body on the overview")
    before, rest = index.split(START)
    return f"{before}{START}\n{section(body)}\n{END}{rest.split(END)[1]}"
