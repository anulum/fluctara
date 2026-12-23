# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local atlas navigation
"""Open the delivered archive with all network requests disabled."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from scripts.build_sensory_atlas import main

from tests.e2e.test_public_site_layout import public_page as public_page

if TYPE_CHECKING:
    from playwright.sync_api import Page


def test_atlas_offline(public_page: Page, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Visit every tool via its real links and check scripts under file URLs."""
    archive = tmp_path / "bundle.zip"
    monkeypatch.setattr(sys, "argv", ["build_sensory_atlas.py", str(archive)])
    main()
    with zipfile.ZipFile(archive) as files:
        files.extractall(tmp_path)
    page = public_page
    page.context.set_offline(True)
    page.set_viewport_size({"width": 375, "height": 900})
    failures = []
    page.on("pageerror", lambda e: failures.append(str(e)))
    page.on("console", lambda m: failures.append(m.text) if m.type == "error" else None)
    page.on("request", lambda r: failures.append(r.url) if not r.url.startswith("file:") else None)
    page.goto((tmp_path / "index.html").as_uri())
    for name in (
        "review",
        "index",
        "body",
        "conditions",
        "motion",
        "interior",
        "motion",
        "validation",
        "cohort",
        "validation",
        "motion",
        "index",
    ):
        page.locator(f'a[href="./{name}.html"]:not([download])').first.click()
        page.wait_for_url((tmp_path / f"{name}.html").as_uri())
        if name == "body":
            page.locator("#wi").filter(has_text="/ 165").wait_for()
            page.locator("#wo").select_option("ovaries")
            page.locator("#wtrack").press("End")
            assert page.locator("#wi").inner_text() == "Section 81 / 165"
            assert page.locator("#wlater").is_disabled()
        if name == "motion":
            page.locator("#moPlot g").nth(39).wait_for(state="attached")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not failures
