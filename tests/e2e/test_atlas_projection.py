# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shape of the whole-body projection between two sections
"""Check on the real page what the shaded projection draws between two sections."""

from __future__ import annotations

import itertools
import json
from typing import TYPE_CHECKING, Any

import pytest
from scripts.atlas_sections import Outline, decode, encode, read_pack
from scripts.build_sensory_atlas import SITE, whole_body

from tests.e2e.test_public_site_layout import public_page as public_page

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from playwright.sync_api import Page
    from scripts.atlas_sections import Section

type _Runs = list[tuple[float, float]]

#: Canvas pixels for each millimetre, as in scripts/atlas/body.html.
_SCALE = 0.359
#: The amber line of the first section ends above this row.
_FIRST_FREE_ROW = 18


def _height(section: int) -> float:
    """Return the canvas height of a section; the sections lie 10 mm apart from 10 mm on."""
    return 12 + 10 * (section + 1) * _SCALE


def _across(millimetres: float) -> float:
    """Return the canvas column of a distance from the middle of the body in the front view."""
    return 210 + millimetres * _SCALE


def _open_alone(page: Page, folder: Path, model: str, key: str, rows: Sequence[Section]) -> None:
    """Open a saved copy of the page that holds one structure, with its first section chosen."""
    pack = read_pack()
    body: dict[str, Any] = pack[model]
    layer = next(layer for layer in body["layers"] if layer[0] == key)
    pack[model] = body | {"layers": [layer], "packed": encode([rows])}
    saved = folder / f"{model}-{key}.html"
    source = (SITE / "body.html").read_text(encoding="utf-8")
    saved.write_text(whole_body(source, json.dumps(pack)), encoding="utf-8")
    page.goto(f"{saved.as_uri()}#structure/{model}/{key}")
    page.locator("#wname").filter(has_text=" · ").wait_for()
    page.locator("#wl").fill("0")


def _drawn(page: Page, yaw: int) -> dict[int, _Runs]:
    """Turn the body and return the drawn spans of every canvas row that holds any."""
    page.locator("#wr").fill(str(yaw))
    rows: list[_Runs] = page.locator("#wb").evaluate(
        """canvas => {
          const {width, height} = canvas;
          const {data} = canvas.getContext('2d').getImageData(0, 0, width, height);
          return Array.from({length: height}, (_, y) => {
            const spans = [];
            for (let x = 0, open = false; x < width; x++) {
              const lit = data[(y * width + x) * 4 + 3] > 0;
              if (lit && !open) spans.push([x, x]);
              if (lit) spans.at(-1)[1] = x + 1;
              open = lit;
            }
            return spans;
          });
        }"""
    )
    return {row: spans for row, spans in enumerate(rows) if spans and row >= _FIRST_FREE_ROW}


def _gaps(section: Section) -> _Runs:
    """Return the empty spans between the separate parts of a section in the front view."""
    spans = sorted((min(x), max(x)) for x in ([x for x, _y in line.points] for line in section))
    gaps: _Runs = []
    reached = spans[0][1] if spans else 0
    for left, right in spans:
        if left > reached:
            gaps.append((_across(reached), _across(left)))
        reached = max(reached, right)
    return gaps


def _box(left: int, right: int) -> Outline:
    """Return a closed outline that is 40 mm deep."""
    return Outline(True, [(left, -20), (right, -20), (right, 20), (left, 20)])


def test_neighbouring_outlines_are_joined(public_page: Page, tmp_path: Path) -> None:
    """The edge runs evenly between two outlines; parts that split or lie apart keep their shape."""
    page = public_page
    sections: list[Section] = [[] for _section in range(read_pack()["female"]["sections"])]
    sections[40:44] = [
        [_box(-100, 100)],
        [_box(-60, 60)],
        [_box(-60, -20), _box(20, 60)],
        [_box(-180, -140), _box(-120, -80)],
    ]
    _open_alone(page, tmp_path, "female", "kidneys", sections)
    drawn = _drawn(page, 0)
    upper, middle, split, lower = (_height(section) for section in (40, 41, 42, 43))
    half = (middle - upper) / 2
    assert list(drawn) == [
        row for row in range(700) if upper - half <= row + 0.5 <= lower + half
    ], "the drawing ends half a step beyond the outer sections"
    for row, spans in drawn.items():
        place = row + 0.5
        if place > split + half:
            wanted = [(-180.0, -140.0), (-120.0, -80.0)]
        elif place > middle + half:
            wanted = [(-60.0, -20.0), (20.0, 60.0)]
        else:
            part = min(1.0, max(0.0, (place - upper) / (middle - upper)))
            wanted = [(40 * part - 100, 100 - 40 * part)]
        assert len(spans) == len(wanted), row
        for span, side in zip(spans, wanted, strict=True):
            assert span == pytest.approx([_across(x) for x in side], abs=1.5), row
    assert "These intermediate shapes are not measured." in page.locator("main").inner_text()


@pytest.mark.parametrize("key", ["kidneys", "lungs", "skin"])
@pytest.mark.parametrize("model", ["female", "male"])
def test_separate_parts_stay_apart(public_page: Page, tmp_path: Path, model: str, key: str) -> None:
    """Both kidneys, lungs and legs keep their gap, and nothing is drawn beyond half a step."""
    page = public_page
    body = read_pack()[model]
    layer = [name for name, _title, _colour in body["layers"]].index(key)
    rows = decode(body)[layer]
    _open_alone(page, tmp_path, model, key, rows)
    held = [section for section, outlines in enumerate(rows) if outlines]
    allowed = [
        row
        for row in range(_FIRST_FREE_ROW, 700)
        if any(abs(row + 0.5 - _height(section)) <= 5 * _SCALE for section in held)
    ]
    front = _drawn(page, 0)
    assert list(front) == allowed
    for yaw in (90, 180, -90):
        assert list(_drawn(page, yaw)) == allowed
    checked = 0
    for section, (above, below) in enumerate(itertools.pairwise(rows)):
        between = [row for row in front if _height(section) <= row + 0.5 <= _height(section + 1)]
        for one, other in itertools.product(_gaps(above), _gaps(below)):
            left, right = max(one[0], other[0]) + 1, min(one[1], other[1]) - 1
            if right - left < 2:
                continue
            checked += 1
            for start, end in itertools.chain.from_iterable(front[row] for row in between):
                assert end <= left or start >= right, section
    assert checked > 3
