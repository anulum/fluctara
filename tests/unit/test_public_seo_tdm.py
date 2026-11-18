# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Site Text and Data Mining Reservation Tests
"""The public site states its TDM reservation in robots, well-known file and every page."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from tools.public_seo_site import (
    AI_TRAINING_CRAWLERS,
    AI_USAGE_PREFERENCES,
    ROBOTS,
    TDMREP,
    TDMREP_PATH,
    SEOError,
    build,
    self_test,
    validate,
)

SITE = Path(__file__).parents[2] / "docs/site"


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """A writable copy of the committed public site."""

    copy = tmp_path / "site"
    shutil.copytree(SITE, copy)
    return copy


def test_committed_site_carries_the_reservation_everywhere() -> None:
    """The committed tree validates, including robots, tdmrep.json and page metadata."""

    records = validate(SITE)
    assert sum(record.indexable for record in records) == 36
    assert (SITE / TDMREP_PATH).read_text(encoding="utf-8") == TDMREP
    robots = (SITE / "robots.txt").read_text(encoding="utf-8")
    assert robots == ROBOTS
    for name in AI_TRAINING_CRAWLERS + AI_USAGE_PREFERENCES:
        assert f"User-agent: {name}\nDisallow: /\n" in robots
    assert "User-agent: __usage_ai-training\nDisallow: /\n" in robots
    assert robots.startswith("User-agent: *\nAllow: /\nDisallow: /data/\n")


def test_search_and_fetch_agents_stay_allowed() -> None:
    """Only training crawlers get their own group; search and fetch agents fall under *."""

    lowered = {name.lower() for name in AI_TRAINING_CRAWLERS}
    assert len(lowered) == len(AI_TRAINING_CRAWLERS)
    for agent in (
        "Googlebot",
        "Bingbot",
        "Applebot",
        "OAI-SearchBot",
        "ChatGPT-User",
        "Claude-SearchBot",
        "Claude-User",
        "Perplexity-User",
        "DuckAssistBot",
    ):
        assert agent.lower() not in lowered


def test_build_restores_the_reservation_file(site: Path) -> None:
    """A missing well-known file is refused, and build writes it back exactly."""

    (site / TDMREP_PATH).unlink()
    with pytest.raises(SEOError, match="tdmrep.json must serve the exact TDM reservation"):
        validate(site)
    build(site)
    assert (site / TDMREP_PATH).read_text(encoding="utf-8") == TDMREP
    validate(site)


@pytest.mark.parametrize("page", ["404.html", "terms.html", "programmes/instant-calm/index.html"])
def test_every_page_kind_needs_the_meta(site: Path, page: str) -> None:
    """Indexable, draft and error pages all refuse to validate without the meta."""

    path = site / page
    content = path.read_text(encoding="utf-8")
    path.write_text(content.replace('<meta name="tdm-reservation" content="1">', ""), "utf-8")
    with pytest.raises(SEOError, match=f"{page}: expected one tdm-reservation meta"):
        validate(site)


def test_self_test_includes_the_reservation_controls() -> None:
    """The tool's own negative controls, now including the three TDM ones, all fire."""

    assert self_test(SITE) == 18
