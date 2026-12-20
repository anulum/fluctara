# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Human Holonomic Atlas browser checks
"""Verify public navigation, study bounds, and numerical behaviour."""

from __future__ import annotations

import cmath
from typing import TYPE_CHECKING

from tests.e2e.test_public_site_layout import public_page as public_page
from tests.e2e.test_public_site_layout import public_site_url as public_site_url

if TYPE_CHECKING:
    from playwright.sync_api import Page


def test_holonomic_atlas(public_page: Page, public_site_url: str) -> None:
    """Keep animal measurements separate from the real human conductivity fit."""
    page = public_page
    page.goto(public_site_url + "/")
    page.locator("#human-holonomic-atlas a").click()
    assert page.url == public_site_url + "/human-holonomic-atlas/"
    assert page.locator("#mtValues tr").count() == 5
    for exponent in (2, 4, 6):
        page.locator("#hzHuman").fill(str(exponent))
        for i, (dc, limit, tau, alpha) in enumerate(
            [(0.107, 0.711, 0.901, 0.198), (0.513, 0.808, 3.099, 0.318), (0.194, 0.209, 38.367, 0)]
        ):
            z = 2j * cmath.pi * 10**exponent * tau * 1e-6
            expected = (limit + (dc - limit) / (1 + z ** (1 - alpha))).real
            value = page.locator("#humanResults strong").nth(i).inner_text()
            assert abs(float(value.split()[0]) - expected) <= 0.000051
    muscle = page.locator("#muscleMap")
    before = muscle.get_attribute("fill")
    page.locator("#orientation").select_option(index=1)
    assert muscle.get_attribute("fill") != before
    page.locator("#mtProperty").select_option(index=1)
    page.locator("#mtTissue").select_option(index=1)
    assert page.locator("#mtMeasured").inner_text() == "0.91 S/m"
    page.set_viewport_size({"width": 360, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(public_site_url + "/sensory/")
    page.get_by_role("link", name="Human Holonomic Atlas").click()
    assert page.locator("#hzHuman").is_visible()
