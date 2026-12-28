# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Share research viewer styles without external dependencies
"""Synchronise standalone viewers, shared Devices geometry and calibration fixtures.

Run python scripts/sync_sensory_atlas.py --app ../fluctara-app after editing
atlas.css, sensory-scan.js, sensory-surface.js or sensory-density.js.
Use --check for a read-only comparison.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.atlas_sections import read_pack
    from scripts.build_atlas_figure import apply_figure
    from scripts.build_sensory_atlas import (
        PACK,
        PAGES,
        SITE,
        app_files,
        app_index,
        apply_menu,
        digest,
        replace_one,
    )
    from scripts.build_sensory_review import (
        BEGIN,
        END,
        MARKER,
        ROUTE,
        SCAN,
        shared_reader,
        shared_theme,
        viewer,
    )
else:
    from atlas_sections import read_pack
    from build_atlas_figure import apply_figure
    from build_sensory_atlas import (
        PACK,
        PAGES,
        SITE,
        app_files,
        app_index,
        apply_menu,
        digest,
        replace_one,
    )
    from build_sensory_review import (
        BEGIN,
        END,
        MARKER,
        ROUTE,
        SCAN,
        shared_reader,
        shared_theme,
        viewer,
    )


DEVICES = Path("src/components/devices")
SURFACE = SCAN.with_name("sensory-surface.js")
DENSITY = SCAN.with_name("sensory-density.js")
CALIBRATION = Path("tests/fixtures/sensory/calibration-v1.json")


def apply_theme(page: str, theme: str) -> str:
    """Replace only the theme suffix and pin the resulting style block."""
    css = page.split("<style>")[1].split("</style>")[0]
    styled = css.partition(MARKER)[0].rstrip() + "\n" + theme
    page = replace_one(page, f"<style>{css}</style>", f"<style>{styled}</style>")
    page = replace_one(page, digest(css), digest(styled))
    if BEGIN in page:
        script = page.split("<script>")[1].split("</script>")[0]
        existing = BEGIN + script.split(BEGIN)[1].split(END)[0] + END
        updated = replace_one(script, existing, shared_reader())
        page = replace_one(page, script, updated)
        page = replace_one(page, digest(script), digest(updated))
    return page


def _atlas_pages() -> tuple[dict[Path, bytes], dict[str, str]]:
    """Prepare standalone files and the page sources used by the Devices viewer."""
    theme = shared_theme()
    files: dict[Path, bytes] = {}
    overview = SITE / "index.html"
    index = apply_figure(overview.read_text(encoding="utf-8"), read_pack())
    files[overview] = index.encode("utf-8")
    pages: dict[str, str] = {}
    for name in PAGES:
        if name == "index.html":
            result = app_index(SITE, index)
        else:
            path = SITE / name
            result = (
                viewer()
                if name == ROUTE.name
                else apply_menu(apply_theme(path.read_text(encoding="utf-8"), theme), name)
            )
            files[path] = result.encode("utf-8")
        pages[name] = result
    return files, pages


def main() -> None:
    """Derive every standalone page before writing changed files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    files, pages = _atlas_pages()
    if args.app:
        pack = (SITE / PACK).read_text(encoding="utf-8")
        directory = args.app / "public" / ROUTE.parent
        for name, text in app_files(pages, pack, directory=directory).items():
            files[directory / name] = text.encode("utf-8")
        for module in (SCAN, SURFACE, DENSITY):
            files[args.app / DEVICES / module.name] = module.read_bytes()
        # Keep portable calibration data in tests, outside the published atlas.
        for fixture in (CALIBRATION, CALIBRATION.with_suffix(".json.license")):
            source = Path(__file__).resolve().parents[1] / fixture
            files[args.app / fixture] = source.read_bytes()
    for path, data in files.items():
        if path.is_file() and path.read_bytes() == data:
            continue
        if args.check:
            parser.error(f"Stale atlas file {path}")
        if args.app and path.parent in (args.app / DEVICES, args.app / CALIBRATION.parent):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


if __name__ == "__main__":
    main()
