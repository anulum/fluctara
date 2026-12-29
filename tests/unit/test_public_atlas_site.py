# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test public atlas parity
"""Protect the web and offline editions against divergent content."""

import json
import re
import runpy
import sys
from pathlib import Path

import pytest
from scripts.build_sensory_atlas import (
    PACK,
    PAGES,
    SECTIONS,
    SITE,
    sections_script,
    standalone_download,
    whole_body,
)
from tools.public_atlas_site import ROUTE, render

PUBLIC = Path(__file__).resolve().parents[2] / "docs/site"


@pytest.mark.parametrize("name", PAGES)
def test_public_edition(name: str) -> None:
    assets = render(name, site=PUBLIC)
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
    for element in re.findall(r'\bid="[^"]+"', source.replace(SECTIONS, "").split("<script>")[0]):
        assert element in html
    if 'type="file"' in source:
        assert re.search(r'<input(?=[^>]*type="file")[^>]*\bdisabled\b', html)
        if 'id="load"' in source:
            assert 'id="load" disabled' in html
    if " download=" in source:
        assert f'href="./offline/{name}.txt" download=' in html
        if name == "body.html":
            pack = (SITE / PACK).read_text(encoding="utf-8")
            source = whole_body(source, pack)
            assert assets[Path("js/atlas-body-sections.js")] == sections_script(
                pack, target=PUBLIC / "js/atlas-body-sections.js"
            )
            order = re.findall(r'<script src="\.\./js/(atlas-[\w-]+)\.js" defer>', html)
            assert order == ["atlas-body-sections", "atlas-body"]
        saved = assets[Path(ROUTE) / "offline" / f"{name}.txt"]
        markup, code = saved.split("<script", 1)
        original, original_code = source.split("<script", 1)
        assert code == original_code
        assert " download=" not in markup
        assert "This viewer works offline" in markup
        expected = re.sub(r'<p class="atlas-save">.*?</p>', "", original)
        restored = markup.replace('href="https://fluctara.com/human-holonomic-atlas/', 'href="./')
        assert re.sub(r'<p class="atlas-save">.*?</p>', "", restored) == expected
        links = re.findall(r'href="([^"]+)"', markup)
        assert all(link.startswith("https://") for link in links)
        assert {f"https://fluctara.com/human-holonomic-atlas/{page}" for page in PAGES} <= set(
            links
        )


def test_overview_loads_the_light_with_its_script() -> None:
    """Both light maps come with the script, in the order of the drawings, and not in the page."""
    lights = re.findall(r'data-relief="([^"]+)"', (SITE / "index.html").read_text(encoding="utf-8"))
    assert len(lights) == 2
    assets = render("index.html", site=PUBLIC)
    page = assets[Path(ROUTE) / "index.html"]
    assert "data-relief" not in page
    assert page.count('<div class="atlas-model"><canvas hidden ') == 2
    assert f"const lights={json.dumps(lights)};\n" in assets[Path("js/atlas-index.js")]


def test_overview_has_no_download() -> None:
    """The web overview depends on separate assets and cannot be offered as one file."""
    overview = (SITE / "index.html").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="one atlas download link"):
        standalone_download(overview, "https://fluctara.com/human-holonomic-atlas")


def test_public_build_and_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the publishing CLI on a new tree, a clean build and a stale script."""
    from tools import public_atlas_site

    argv = ["public_atlas_site", "--site", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_path(public_atlas_site.__file__, run_name="__main__")
    argv.append("--check")
    public_atlas_site.main()
    script = tmp_path / "js/atlas-body.js"
    assert script.read_bytes() == (PUBLIC / "js/atlas-body.js").read_bytes()
    script.write_text("// stale", encoding="utf-8")
    with pytest.raises(SystemExit) as status:
        public_atlas_site.main()
    assert status.value.code == 2
    assert script.read_text(encoding="utf-8") == "// stale"
    argv.pop()
    public_atlas_site.main()
    assert script.read_bytes() == (PUBLIC / "js/atlas-body.js").read_bytes()
