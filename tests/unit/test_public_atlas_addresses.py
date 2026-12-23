# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Atlas view addresses in both link checks
"""A link to a view of the atlas passes only if the published script answers it."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from tools.check_docs_links import answered_views
from tools.public_atlas_addresses import FOLDER, view_addresses
from tools.public_site_gate import validate
from tools.public_site_links import check_links

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs/site"


def test_the_addresses_come_from_the_published_scripts(tmp_path: Path) -> None:
    """Name every structure of both bodies and every sample, and nothing on another site."""
    views = {page.name: found for page, found in view_addresses(SITE).items()}
    assert views["conditions.html"] == {"muscle", "blood", "pig-skin"}
    assert views["index.html"] == {"wet-skin"}
    body = views["body.html"]
    assert len(body) == 31
    assert {"structure/male/prostate", "structure/female/ovaries"} <= body
    assert not {"structure/female/prostate", "structure/male/ovaries"} & body
    assert view_addresses(tmp_path) == {}


@pytest.mark.parametrize(
    ("page", "link", "broken"),
    [
        ("index.html", "./body.html#structure/female/heart", "./body.html#structure/female/liver"),
        ("body.html", "./conditions.html#blood", "./conditions.html#plasma"),
        ("body.html", "./index.html#wet-skin", "./index.html#dry-skin"),
    ],
)
def test_both_checks_refuse_a_view_that_no_script_answers(
    tmp_path: Path, page: str, link: str, broken: str
) -> None:
    """Change one real link of the published site and let both checks find it."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    source = site / FOLDER / page
    text = source.read_text(encoding="utf-8")
    assert link in text
    source.write_text(text.replace(link, broken), encoding="utf-8")
    assert f"{FOLDER}/{page}: broken fragment link: {broken}" in validate(site)
    with pytest.raises(ValueError, match=broken.removeprefix("./")):
        check_links(site)


def test_the_link_audit_leaves_out_the_answered_views_only(tmp_path: Path) -> None:
    """A pattern covers the whole address, so a misspelt view stays a broken link."""
    body = (SITE / FOLDER / "body.html").as_uri()
    patterns = answered_views(SITE)
    for fragment, answered in (
        ("structure/female/heart", True),
        ("structure/male/prostate", True),
        ("structure/female/prostate", False),
        ("structure/female/heart/left", False),
        ("sources", False),
    ):
        found = [view for view in patterns if re.search(view, f"{body}#{fragment}")]
        assert bool(found) is answered, fragment
    assert answered_views(tmp_path) == []


@pytest.mark.parametrize("script", ["public_site_gate.py", "check_docs_links.py"])
def test_the_checks_start_from_their_file(tmp_path: Path, script: str) -> None:
    """The site workflow runs them by path, where only their own folder is importable."""
    help_text = subprocess.run(
        [sys.executable, "-I", str(ROOT / "tools" / script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_text.returncode == 0, help_text.stderr
    assert "--site" in help_text.stdout
