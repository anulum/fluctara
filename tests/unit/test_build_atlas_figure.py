# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The atlas overview against the data behind it
"""Check the drawn bodies, their links and the claims of the structure card."""

import base64
import gzip
import itertools
import json
import math
import re

import pytest
from scripts.atlas_sections import MODELS, Outline, decode, read_pack
from scripts.build_atlas_figure import (
    END,
    MEASURED,
    START,
    UNIT,
    apply_figure,
    section,
    shapes,
    skin_profile,
    spans,
)
from scripts.build_sensory_atlas import SITE

BODY = (SITE / "body.html").read_text(encoding="utf-8")
INDEX = (SITE / "index.html").read_text(encoding="utf-8")
CARD = BODY.split('<section id="wcard"')[1].split("</section>")[0]


def _ring(left: int, right: int) -> Outline:
    """Return a closed outline of the given width."""
    return Outline(True, [(left, 0), (right, 0), (right, 20), (left, 20)])


@pytest.mark.parametrize("model", MODELS)
def test_the_drawing_covers_the_width_of_every_structure(model: str) -> None:
    """Read the paths back and compare their corners with the outlines of the sections."""
    pack = read_pack()
    drawing = INDEX.split(f'class="atlas-{model}">')[1].split("</svg>")[0]
    # A title element in the drawing would count as a second title of the page.
    assert "<title>" not in drawing
    layers = list(zip(pack[model]["layers"], decode(pack[model]), strict=True))
    assert re.findall(r"#structure/\w+/(\w+)", drawing) == [k for (k, *_), _s in layers][::-1]
    for (key, _title, colour), sections in layers:
        shape = drawing.split(f'href="./body.html#structure/{model}/{key}"')[1].split("</a>")[0]
        assert f'fill="{colour}"' in shape
        across, down = set(), set()
        for x, y, moves in re.findall(r"M(-?\d+)[ ]?(-?\d+)l([^z]+)z", shape):
            column, row = int(x), int(y)
            numbers = [int(number) for number in re.findall(r"-?\d+", moves)]
            corners = zip([0, *numbers[::2]], [0, *numbers[1::2]], strict=True)
            for right, below in corners:
                column, row = column + right, row + below
                across.add(column)
                down.add(row)
        drawn = [(first, widths) for first, widths in shapes(sections)]
        # An edge may run one unit beside its sections, and only inwards at the outermost ones.
        assert min(across) - min(span[0] for _f, widths in drawn for span in widths) in (0, 1)
        assert max(span[1] for _f, widths in drawn for span in widths) - max(across) in (0, 1)
        assert min(down) == min(first for first, _w in drawn) * 2 - 1
        assert max(down) == max(first + len(widths) for first, widths in drawn) * 2 - 1


def test_the_two_surfaces_share_a_scale_and_a_baseline() -> None:
    """Compare the relief of both references with actual cuts of the reviewed skin."""
    pack = read_pack()
    step = pack["step"]
    views = re.findall(
        r'<canvas hidden width="(\d+)" height="(\d+)" data-relief="([^"]+)"></canvas>'
        r'<svg viewBox="([^"]+)" class="atlas-(\w+)">',
        INDEX,
    )
    assert tuple(view[-1] for view in views) == MODELS
    assert len({view[:2] for view in views}) == 1
    assert INDEX.count('<filter id="atlasEdge"') == 1
    for columns, rows, encoded, box, model in views:
        width, height = int(columns), int(rows)
        left, top, across, down = map(int, box.split())
        count = pack[model]["sections"]
        assert (across * UNIT, down * UNIT) == (width * step, height * step)
        assert 2 * left == -across
        assert (top + down) * UNIT == (count - 0.5) * step
        data = gzip.decompress(base64.b64decode(encoded, validate=True))
        assert len(data) == width * height and min(data) == 0 and 20 < max(data) <= 31
        assert not any(data[: (height - count) * width])
        skin = decode(pack[model])[-1]
        for index, cut in enumerate(skin):
            first = (height - count + index) * width
            front = skin_profile(cut, width // 2, step)
            assert [bool(t) for t in data[first : first + width]] == list(map(math.isfinite, front))
            # Independently intersect the rays, including the separate fingers and open lines.
            for j in range(0, width, 7):
                x = (j + 0.5 - width / 2) * step
                hits = []
                for closed, points in cut:
                    line = [*points, points[0]] if closed else points
                    for (a, b), (c, d) in itertools.pairwise(line):
                        if min(a, c) <= x < max(a, c):
                            hits.append((b * (c - x) + d * (x - a)) / (c - a))
                assert front[j] == pytest.approx(min(hits, default=math.inf))
        assert f"{model.title()} <span>{count} sections</span>" in INDEX
    assert 'href="https://doi.org/10.48539/HBM637.DWBM.744">Female' in INDEX
    assert 'href="https://doi.org/10.48539/HBM833.WZWN.425">Male' in INDEX
    assert 'href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0' in INDEX


def test_widths_join_where_they_meet_and_shapes_where_nothing_splits() -> None:
    """A fork ends one shape and starts two. A lone speck is left out beside a larger shape."""
    assert spans([]) == []
    assert spans([_ring(-20, 20), _ring(100, 200), _ring(150, 260), _ring(21, 40)]) == [
        (-20 // UNIT, 40 // UNIT),
        (100 // UNIT, 260 // UNIT),
    ]
    # The narrowest width is one unit.
    assert spans([Outline(False, [(0, 0), (1, 0)])]) == [(0, 1)]
    trunk, left, right, speck = _ring(-50, 50), _ring(-50, -10), _ring(10, 50), _ring(400, 405)
    assert shapes([[trunk], [trunk, speck], [left, right], [left, right], [], [trunk]]) == [
        (0, [(-10, 10), (-10, 10)]),
        (2, [(-10, -2), (-10, -2)]),
        (2, [(2, 10), (2, 10)]),
        (5, [(-10, 10)]),
    ]
    assert shapes([[], [speck]]) == [(1, [(80, 81)])]


def test_the_list_names_every_structure_once_and_marks_the_measured_ones() -> None:
    """Link each structure to a body that has it. Only cards with values carry a mark."""
    pack = read_pack()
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
    facts = set(" ".join(re.findall(r'data-for="([\w ]+)"', CARD)).split())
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


def test_the_figure_needs_one_place() -> None:
    """Refuse an overview without the markers or with a second place."""
    pack = read_pack()
    assert apply_figure(INDEX, pack) == INDEX
    assert section(pack) in INDEX
    for broken in (INDEX.replace(START, ""), INDEX.replace(END, END + END)):
        with pytest.raises(ValueError, match="Expected one place for the body"):
            apply_figure(broken, pack)
