# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What fails the browser check of the rendered documentation
"""A published page may not ask another host for anything, and its formulas must appear."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from tools.check_docs_accessibility import PUBLISHED, ROUTES, failures

ROOT = Path(__file__).resolve().parents[2]


def _page(**changes: Any) -> dict[str, Any]:
    """Return the findings of a page that passes, with changes."""
    page: dict[str, Any] = {
        "violations": [],
        "overflow_px": {"320": 0, "390": 0, "1280": 0},
        "incomplete": [{"id": "color-contrast", "viewport_px": 320}],
        "foreign_requests": [],
        "unrendered_formulas": 0,
    }
    return page | changes


def test_a_clean_page_passes_and_an_undecided_rule_does_not_fail_it() -> None:
    """Findings that need a person stay in the report only."""
    assert failures({surface: {"/": _page()} for surface in ROUTES}) == []


@pytest.mark.parametrize("surface", list(ROUTES))
def test_a_violation_fails_on_every_surface(surface: str) -> None:
    """Accessibility holds for the unpublished reference too."""
    page = _page(
        violations=[
            {"id": "color-contrast", "nodes": [1, 2], "viewport_px": 320},
            {"id": "link-name", "nodes": [1, 2], "viewport_px": 1280},
        ]
    )
    assert failures({surface: {"/x/": page}}) == [
        f"{surface}/x/ at 320px: color-contrast (2 nodes)",
        f"{surface}/x/ at 1280px: link-name (2 nodes)",
    ]


@pytest.mark.parametrize("surface", list(ROUTES))
def test_only_widths_that_force_sideways_scrolling_fail(surface: str) -> None:
    """Name each affected viewport, including on the repository reference."""
    page = _page(overflow_px={"320": 1, "390": 0, "1280": 164})
    assert failures({surface: {"/x/": page}}) == [
        f"{surface}/x/ at 320px: page exceeds the viewport by 1px",
        f"{surface}/x/ at 1280px: page exceeds the viewport by 164px",
    ]


@pytest.mark.parametrize("surface", PUBLISHED)
def test_a_published_page_stays_on_its_own_host_and_shows_its_formulas(surface: str) -> None:
    """Both findings are named with their page."""
    page = _page(foreign_requests=["https://fonts.example/a.css"], unrendered_formulas=3)
    assert failures({surface: {"/": page}}) == [
        f"{surface}/: asks another host for https://fonts.example/a.css",
        f"{surface}/: 3 formulas are not rendered",
    ]


def test_the_reference_in_the_repository_may_use_a_remote_renderer() -> None:
    """The Sphinx pages are not on the public site."""
    page = _page(foreign_requests=["https://cdn.example/x.js"], unrendered_formulas=1)
    assert failures({"sphinx": {"/": page}}) == []


def test_the_manual_names_no_remote_font_script_or_repository_widget() -> None:
    """The three settings through which the theme contacts another host stay off."""
    settings = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    assert settings["theme"]["font"] is False
    assert "repo_url" not in settings
    assert [path for path in settings["extra_javascript"] if "//" in path] == []
