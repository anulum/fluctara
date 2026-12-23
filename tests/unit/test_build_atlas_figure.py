# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The atlas overview against the data behind it
"""Check the drawn bodies, their links and the claims of the structure card."""

import json
import re

import pytest
from scripts.build_atlas_figure import (
    END,
    MEASURED,
    START,
    apply_figure,
    read_pack,
    section,
    structures,
)
from scripts.build_sensory_atlas import SITE

BODY = (SITE / "body.html").read_text(encoding="utf-8")
INDEX = (SITE / "index.html").read_text(encoding="utf-8")
CARD = BODY.split('<section id="wcard"')[1].split("</section>")[0]


@pytest.mark.parametrize("model", ["female", "male"])
def test_the_drawing_covers_the_columns_of_every_outline(model: str) -> None:
    """Read the strokes back and find the outline columns of each section, and no others."""
    pack = read_pack(BODY)
    drawing = INDEX.split(f'class="atlas-{model}">')[1].split("</svg>")[0]
    heights = [round(level / pack["pix"]) for level in pack[model]["levels"]]
    assert len(set(heights)) == len(heights)
    decoded = structures(pack, model)
    assert [key for key, *_rest in decoded] == [key for key, *_rest in pack[model]["layers"]]
    # A title element in the drawing would count as a second title of the page.
    assert "<title>" not in drawing
    for key, _title, colour, rows in decoded:
        shape = drawing.split(f'href="./body.html#structure/{model}/{key}"')[1].split("</a>")[0]
        assert f'stroke="{colour}"' in shape
        drawn: dict[int, set[int]] = {}
        for left, height, length in re.findall(r"M(\d+) (\d+)h(\d+)", shape):
            start = int(left)
            drawn.setdefault(int(height), set()).update(range(start, start + int(length)))
        expected = {
            height: {cell % pack["width"] for cell in cells}
            for height, cells in zip(heights, rows, strict=True)
            if cells
        }
        assert drawn == expected


def test_the_list_names_every_structure_once_and_marks_the_measured_ones() -> None:
    """Link each structure to a body that has it. Only cards with values carry a mark."""
    pack = read_pack(BODY)
    known = {(m, layer[0]): layer[1] for m in ("female", "male") for layer in pack[m]["layers"]}
    entries = re.findall(
        r'<li><a href="\./body\.html#structure/(\w+)/(\w+)">([^<]+)</a>(<small>[^<]+</small>)?',
        INDEX,
    )
    assert {key for _model, key, *_rest in entries} == {key for _model, key in known}
    assert len(entries) == len({key for _model, key in known})
    assert f"Choose one of {len(entries)} structures." in INDEX
    assert [title for *_ids, title, _note in entries] == sorted(e[2] for e in entries)
    for model, key, title, note in entries:
        assert known[model, key] == title
        assert note == (f"<small>{MEASURED[key]}</small>" if key in MEASURED else "")
    facts = set(re.findall(r'data-for="(\w+)"', CARD))
    assert facts - {"female", "male", "none"} == set(MEASURED)


def test_the_card_describes_the_data_of_the_linked_pages() -> None:
    """Compare the ranges and counts in the card with the values that the pages draw."""
    conditions = (SITE / "conditions.html").read_text(encoding="utf-8")
    model = json.loads(conditions.split("const model=")[1].split(";\n")[0])
    baths = sorted(int(value) for value in model["temp"])
    assert (len(baths), baths[0], baths[-1]) == (6, 12, 72)
    assert "six temperatures from 12 to 72&nbsp;°C" in CARD
    assert "Four participants. Three regions on each left inner forearm." in conditions
    assert "Four participants, three regions each." in CARD
    assert {"Blood", "Muscle", "Liver", "Fat"} == set(model["thermal"])
    for control, low, high in (("microwave", "0.5", "7"), ("sampleTemp", "30", "50")):
        assert re.search(rf'id="{control}" min="{low}" max="{high}"', conditions)
    assert "from 0.5 to 7&nbsp;GHz and 30 to 50&nbsp;°C" in CARD
    script = (SITE / "atlas.js").read_text(encoding="utf-8")
    skin = json.loads(script.split("const rows=")[1].split(",sk=")[0])[1]
    frequencies = [point[0] for point in skin["pts"]]
    assert (len(frequencies), frequencies[0], frequencies[-1]) == (5, 0.5, 6.0)
    assert "five frequencies from 0.5 to 6&nbsp;GHz" in CARD
    assert "five measurements per sample" in script


def test_the_figure_needs_the_current_format_and_one_place() -> None:
    """Refuse another section format, surplus data and an overview without the markers."""
    assert apply_figure(INDEX, BODY) == INDEX
    assert section(BODY) in INDEX
    with pytest.raises(ValueError, match="Unknown section format"):
        read_pack(BODY.replace('"version":2', '"version":1'))
    pack = read_pack(BODY)
    pack["male"]["levels"].pop()
    with pytest.raises(ValueError, match="Trailing section data"):
        structures(pack, "male")
    for broken in (INDEX.replace(START, ""), INDEX.replace(END, END + END)):
        with pytest.raises(ValueError, match="Expected one place for the body"):
            apply_figure(broken, BODY)
