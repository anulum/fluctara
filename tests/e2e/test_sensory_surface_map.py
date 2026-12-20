# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline anatomical review
"""Check both measurement directions on a local map without a web server."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest
from scripts.compare_sensory_masks import compare, write_map

from tests.e2e.test_public_site_layout import public_page as public_page

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Page


@pytest.mark.parametrize("width", [375, 1320])
def test_local_surface_review(tmp_path: Path, public_page: Page, width: int) -> None:
    """A displaced extra component has a nonzero distance in only one direction."""
    from playwright.sync_api import expect

    ref = np.zeros((12, 12, 12), dtype=bool)
    ref[2:6, 2:6, 2:6] = True
    pred = ref.copy()
    pred[5, 8, 5] = True
    basis = np.diag([1, 2, 1, 1])
    organs = {}
    for name, other in (("Heart", ref), ("Liver", pred)):
        surfaces: dict[str, str] = {}
        metrics = compare(ref, other, basis, surfaces=surfaces)
        organs[name] = {"metrics": metrics, **surfaces}
    path = tmp_path / "review.html"
    write_map(path, {"basis": basis[:3, :3].tolist(), "organs": organs})
    page = public_page
    page.context.set_offline(True)
    page.set_viewport_size({"width": width, "height": 850})
    page.goto(path.as_uri())
    expect(page.locator("#title")).to_have_text("Pečeň")
    expect(page.locator("#distance")).to_have_text("6,00 mm")
    expect(page.locator("#coordinates")).to_contain_text("5 · 8 · 5")
    page.locator("#cutoff").fill("3")
    expect(page.locator("#count")).to_have_text("1 z 57 bodov")
    page.locator("#in").click()
    expect(page.locator("#ratio")).to_have_text("1,5×")
    page.locator("#direction").select_option("reference")
    expect(page.locator("#distance")).to_have_text("0,00 mm")
    expect(page.locator("#maximum")).to_have_text("6,00 mm")
    expect(page.locator("#count")).to_have_text("0 z 56 bodov")
    page.get_by_role("button", name="Srdce").click()
    expect(page.locator("#maximum")).to_have_text("0,00 mm")
    expect(page.locator("#count")).to_have_text("56 z 56 bodov")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
