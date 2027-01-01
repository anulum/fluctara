# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory inventory ownership across the UTC year boundary
"""Verify that each generated page and script retains its own last content year."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from tools import public_sensory_site as site
from tools.public_sensory.inventory import render_inventory
from tools.public_site_shell import navigation

# Local New Year in Zurich is still December in UTC.
DECEMBER = datetime(2027, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1)))
JANUARY = datetime(2027, 1, 1, tzinfo=UTC)


def _year(text: str, year: int) -> None:
    """Check both dates in the file that the generator wrote."""
    assert f"© Concepts 1996–{year} Miroslav Šotek." in text
    assert f"© Code 2020–{year} Miroslav Šotek." in text


def test_sensory_build_and_check_across_utc_new_year(tmp_path: Path) -> None:
    """A changed inventory must leave the unchanged script and other pages intact."""
    paths = site.build(tmp_path, today=DECEMBER)
    previous = {path: path.read_bytes() for path in paths}
    inventory = tmp_path / "sensory/devices/index.html"
    script = tmp_path / "js/sensory-data.js"
    for path in paths:
        _year(previous[path].decode(), 2026)
    assert site.check(tmp_path, today=JANUARY) == []
    site.build(tmp_path, today=JANUARY)
    assert {path: path.read_bytes() for path in paths} == previous

    overview = tmp_path / "sensory/index.html"
    overview.write_bytes(previous[overview] + b"<!-- drift -->")
    changed = site.check(tmp_path, today=JANUARY)
    assert len(changed) == 1 and changed[0].startswith("sensory/index.html:")
    site.build(tmp_path, today=JANUARY)
    html = overview.read_text(encoding="utf-8")
    _year(html, 2027)
    assert " ".join(navigation("/sensory/").split()) in " ".join(html.split())
    assert overview.stat().st_size <= site.HTML_BYTE_BUDGET
    assert {path for path in paths if path.read_bytes() != previous[path]} == {overview}

    inventory.write_bytes(previous[inventory] + b"<!-- drift -->")
    drift = site.check(tmp_path, today=JANUARY)
    assert len(drift) == 1 and drift[0].startswith("sensory/devices/index.html:")
    assert inventory.read_bytes().endswith(b"<!-- drift -->")
    site.build(tmp_path, today=JANUARY)
    _year(inventory.read_text(encoding="utf-8"), 2027)
    assert script.read_bytes() == previous[script]
    assert site.check(tmp_path, today=JANUARY) == []


def test_inventory_family_pages_age_independently(tmp_path: Path) -> None:
    """Force the split and change only one family, keeping the directory byte-identical."""
    snapshot = site.build_snapshot()
    root = "sensory/devices/index.html"
    directory = render_inventory(snapshot, site.HTML_BYTE_BUDGET, today=DECEMBER)
    limit = site.HTML_BYTE_BUDGET
    if len(directory.pages) == 1:
        limit = len(directory.pages[root].encode()) - 1
    split = render_inventory(snapshot, limit, site_root=tmp_path, today=DECEMBER)
    for relative, text in split.pages.items():
        _year(text, 2026)
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
    changed = "sensory/devices/eeg/index.html"
    altered = split.pages[changed].replace("Code 2020–2026", "Code 2020–2025")
    (tmp_path / changed).write_bytes(altered.encode())
    updated = render_inventory(snapshot, limit, site_root=tmp_path, today=JANUARY)
    _year(updated.pages[changed], 2027)
    assert {key for key, text in updated.pages.items() if text != split.pages[key]} == {changed}
