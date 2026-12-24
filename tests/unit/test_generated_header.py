# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calendar boundaries for the public generators
"""Check ownership years against separate website and application files."""

from __future__ import annotations

import os
import shutil
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from scripts import build_sensory_atlas as atlas
from tools import public_atlas_site, public_sensory_site, public_seo_site, public_topic_site
from tools.public_topic_content import TOPIC_PAGES

DECEMBER = date(2026, 12, 31)
JANUARY = date(2027, 1, 1)
SITE = Path(__file__).resolve().parents[2] / "docs/site"


def _year(text: str, year: int) -> None:
    assert f"© Concepts 1996–{year} Miroslav Šotek." in text
    assert f"© Code 2020–{year} Miroslav Šotek." in text


def test_zurich_midnight_before_utc(tmp_path: Path) -> None:
    """At 00:30 in Zurich the UTC ownership year is still December's."""
    previous = os.environ.get("TZ")
    try:
        os.environ["TZ"] = "CET-1"
        time.tzset()
        instant = datetime(2026, 12, 31, 23, 30, tzinfo=UTC).astimezone()
    finally:
        if previous is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = previous
        time.tzset()
    assert instant.date() == JANUARY
    data = tmp_path / "data"
    data.mkdir()
    shutil.copyfile(SITE / "data/public_evidence.json", data / "public_evidence.json")
    _year(public_seo_site.render_atom_feed(tmp_path, today=instant), DECEMBER.year)


@pytest.mark.parametrize("today", [DECEMBER, JANUARY])
def test_new_changed_and_unchanged_outputs(tmp_path: Path, today: date) -> None:
    """All four generators compare payloads, including non-header dates."""
    data = tmp_path / "data"
    data.mkdir()
    for name in ("public_evidence.json", "public_reliability.json"):
        shutil.copyfile(SITE / "data" / name, data / name)
    snapshot = public_sensory_site.build_snapshot()
    page = next(p for p in TOPIC_PAGES if p.slug == "statistics")
    pack = (atlas.SITE / atlas.PACK).read_text(encoding="utf-8")

    def outputs(day: date) -> dict[Path, str]:
        script = tmp_path / "sensory-data.js"
        stats = tmp_path / "statistics.html"
        return {
            tmp_path / "feed.xml": public_seo_site.render_atom_feed(tmp_path, today=day),
            script: public_sensory_site.render_data_js(snapshot, target=script, today=day),
            stats: public_topic_site.render(page, target=stats, today=day),
            tmp_path / atlas.APP_SECTIONS: atlas.app_files({}, pack, directory=tmp_path, today=day)[
                atlas.APP_SECTIONS
            ],
        }

    fresh = outputs(today)
    for text in fresh.values():
        _year(text, today.year)
    previous = outputs(DECEMBER)
    for path, text in previous.items():
        path.write_bytes(text.encode())
    assert outputs(today) == previous
    for path, text in previous.items():
        path.write_bytes((text + "drift").encode())
    assert outputs(today) == fresh
    assert "Schlehlein (2026)" in fresh[tmp_path / atlas.APP_SECTIONS]
    assert "2026-08-29T00:00:00Z" in fresh[tmp_path / "feed.xml"]


def test_atlas_destinations_age_independently(tmp_path: Path) -> None:
    """A fresh app copy must not inherit the old website year or vice versa."""
    relative = Path("js/atlas-body-sections.js")
    target = tmp_path / relative
    target.parent.mkdir()
    pack = (atlas.SITE / atlas.PACK).read_text(encoding="utf-8")
    old = atlas.sections_script(pack, today=DECEMBER)
    target.write_bytes(old.encode())
    public = public_atlas_site.render("body.html", site=tmp_path, today=JANUARY)
    assert public[relative] == old
    fresh = atlas.app_files({}, pack, today=JANUARY)[atlas.APP_SECTIONS]
    _year(fresh, 2027)
    assert fresh != old
    for broken in (
        old.replace("2020–2026", "2020–2025"),
        old.replace("–2026", "–2028"),
        old.replace("\n", "\r\n"),
        "no header",
    ):
        target.write_bytes(broken.encode())
        assert atlas.sections_script(pack, target=target, today=JANUARY) == fresh
        assert target.read_bytes() == broken.encode()


def test_unchanged_site_checks_across_new_year(tmp_path: Path) -> None:
    """Run the public writers and drift checks on both sides of midnight."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)

    def check(day: date) -> None:
        assert not public_sensory_site.check(site, today=day)
        assert not public_topic_site.check(site, today=day)
        assert public_seo_site.validate(site, today=day)

    for day in (DECEMBER, JANUARY):
        if day == JANUARY:
            check(day)
        public_sensory_site.build(site, today=day)
        public_topic_site.build(site, today=day)
        public_seo_site.build(site, today=day)
        check(day)
        for name in ("js/sensory-data.js", "statistics/index.html", "feed.xml"):
            _year((site / name).read_text(encoding="utf-8"), 2026)
