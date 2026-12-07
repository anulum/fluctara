# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production static visual preview tests
"""Check every production preview without starting a moving renderer."""

from __future__ import annotations

from xml.etree import ElementTree

import pytest

from fluctara.visualization.gallery_preview import static_visual_preview
from fluctara.visualization.vocabulary import FIGURES, PROPOSED_FIGURES, VocabularyError


@pytest.mark.parametrize("figure_id", [item.name for item in FIGURES])
def test_known_figure_has_stable_motionless_svg(figure_id: str) -> None:
    """Each renderer-backed figure returns one parseable, deterministic image."""

    first = static_visual_preview(figure_id)
    second = static_visual_preview(figure_id)
    root = ElementTree.fromstring(first)
    assert first == second
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.attrib["width"] == "320"
    assert root.attrib["height"] == "180"
    assert not any(
        "animate" in child.tag.lower() or "script" in child.tag.lower() for child in root
    )
    svg_ns = "{http://www.w3.org/2000/svg}"
    if figure_id in {"lissajous", "oscilloscope", "spectrum"}:
        polyline = root.find(f"{svg_ns}polyline")
        assert polyline is not None
        assert len(polyline.attrib["points"].split()) >= 10
    elif figure_id == "entrainment":
        assert "no flashing is shown" in first
        assert root.find(f"{svg_ns}polyline") is None
    else:
        path_elem = root.find(f"{svg_ns}path")
        assert path_elem is not None
        assert path_elem.attrib["d"].startswith("M")


@pytest.mark.parametrize("figure_id", [item.name for item in PROPOSED_FIGURES])
def test_proposed_view_has_no_preview(figure_id: str) -> None:
    """A proposed view cannot acquire a fake image by guessing its URL."""

    with pytest.raises(VocabularyError):
        static_visual_preview(figure_id)
