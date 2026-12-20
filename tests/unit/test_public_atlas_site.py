# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test public atlas parity
"""Protect the web and offline editions against divergent content."""

import re
from pathlib import Path

import pytest
from scripts.build_sensory_atlas import PAGES, SITE
from tools.public_atlas_site import ROUTE, render

PUBLIC = Path(__file__).resolve().parents[2] / "docs/site"


@pytest.mark.parametrize("name", PAGES)
def test_public_edition(name: str) -> None:
    assets = render(name)
    for path, text in assets.items():
        assert (PUBLIC / path).read_bytes() == text.encode()
    html = assets[Path(ROUTE) / name]
    source = (SITE / name).read_text(encoding="utf-8")
    assert html.count("<main ") == html.count("</main>") == 1
    assert html.count("<h1") == 1
    assert "<style" not in html
    assert not re.search(r"<script(?![^>]*(?:src=|application/ld\+json))", html)
    assert ('content="noindex,follow"' in html) == (name == "review.html")
    assert ('rel="canonical"' in html) == (name != "review.html")
    for element in re.findall(r'\bid="[^"]+"', source.split("<script>")[0]):
        assert element in html
    if " download=" in source:
        assert f'href="./offline/{name}.txt" download=' in html
        assert assets[Path(ROUTE) / "offline" / f"{name}.txt"] == source
