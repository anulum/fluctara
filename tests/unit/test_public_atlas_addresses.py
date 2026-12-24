# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Atlas view addresses in both link checks
"""A link to a view of the atlas passes only if the published script answers it."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from tools.check_docs_links import answered_views
from tools.public_atlas_addresses import FOLDER, view_addresses
from tools.public_site_gate import validate

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs/site"


def test_the_addresses_come_from_the_published_scripts(tmp_path: Path) -> None:
    """Name every structure of both bodies and every sample, and nothing on another site."""
    views = {page.name: found for page, found in view_addresses(SITE).items()}
    assert views["conditions.html"] == {"muscle", "blood", "pig-skin", "liver", "fat"}
    assert views["index.html"] == {"wet-skin", "mammary"}
    body = views["body.html"]
    assert len(body) == 69
    assert {"structure/male/prostate", "structure/female/breasts"} <= body
    assert not {"structure/female/prostate", "structure/male/breasts"} & body
    assert view_addresses(tmp_path) == {}


@pytest.mark.parametrize(
    ("page", "link", "broken"),
    [
        ("index.html", "./body.html#structure/female/heart", "./body.html#structure/male/stomach"),
        ("body.html", "./conditions.html#blood", "./conditions.html#plasma"),
        ("body.html", "./index.html#wet-skin", "./index.html#dry-skin"),
    ],
)
def test_the_site_gate_refuses_a_view_that_no_script_answers(
    tmp_path: Path, page: str, link: str, broken: str
) -> None:
    """Change one real link of the published site; tests/website holds the other check to it."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    source = site / FOLDER / page
    text = source.read_text(encoding="utf-8")
    assert link in text
    source.write_text(text.replace(link, broken), encoding="utf-8")
    assert f"{FOLDER}/{page}: broken fragment link: {broken}" in validate(site)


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


def test_stock_height_limits_and_specimen_meshes() -> None:
    """Match the section contract and only structures present in the target 3D reference."""
    patterns = answered_views(SITE)
    body = (SITE / FOLDER / "body.html").as_uri()
    sensory = (SITE / "sensory").as_uri()
    cards = view_addresses(SITE)[SITE / FOLDER / "body.html"]
    for model, end in (("female", 16664), ("male", 18314)):
        for height in (0, 1, 9999, 10000, end - 1, end, end + 1, 99999):
            url = f"{body}#hra1/{model}/{height}"
            assert any(re.search(p, url) for p in patterns) == (height <= end)
        for bad in ("01", "%31", "-1", "1.0", "١", "1/extra", "1?id=x"):
            assert not any(re.search(p, f"{body}#hra1/{model}/{bad}") for p in patterns)
        data = (SITE / "js" / f"sensory-{model}-data.js").read_text(encoding="utf-8")
        meshes, _ = json.JSONDecoder().raw_decode(data.split("export const layers = ")[1])
        keys = {mesh["key"] for mesh in meshes}
        for card in cards:
            if not card.startswith(f"structure/{model}/"):
                continue
            for suffix in ("", "/", "/index.html"):
                url = f"{sensory}{suffix}#{card}"
                assert any(re.search(p, url) for p in patterns) == (card.split("/")[-1] in keys)
    for url in (
        f"{body}#hra1/scan/0",
        f"{sensory}/#hra1/male/5",
        f"{sensory}-other/#structure/male/heart",
    ):
        assert not any(re.search(p, url) for p in patterns)


def test_fragment_checks_distinguish_script_routes_from_element_ids(tmp_path: Path) -> None:
    """Decode element IDs but pass the literal hash to the view matcher."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    source = site / FOLDER / "index.html"
    good = (
        "./body.html#hra1/female/16664",
        "./body.html#hra1/male/18314",
        "../sensory/#structure/female/uterus",
        "../sensory/index.html#structure/male/prostate",
        "./body.html#%6dain-content",
    )
    bad = (
        "./body.html#hra1/female/16665",
        "./body.html#hra1/male/%31",
        "./body.html#structure/female/%68eart",
        "../sensory/#structure/male/uterus",
        "../sensory/#structure/male/liver",
    )
    links = "".join(f'<a href="{url}">Link</a>' for url in (*good, *bad))
    html = source.read_text(encoding="utf-8")
    source.write_text(html.replace("</body>", links + "</body>"), encoding="utf-8")
    prefix = f"{FOLDER}/index.html: broken fragment link: "
    assert {e.removeprefix(prefix) for e in validate(site) if e.startswith(prefix)} == set(bad)
