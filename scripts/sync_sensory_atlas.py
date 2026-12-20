# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Share research viewer styles without external dependencies
"""Synchronise standalone viewers and optional Devices calibration fixtures.

Run python scripts/sync_sensory_atlas.py --app ../fluctara-app after editing
the shared theme in atlas.css. Use --check for a read-only comparison.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.build_sensory_atlas import PAGES, SITE, app_index, digest, replace_one
    from scripts.build_sensory_review import MARKER, ROUTE, shared_theme, viewer
else:
    from build_sensory_atlas import PAGES, SITE, app_index, digest, replace_one
    from build_sensory_review import MARKER, ROUTE, shared_theme, viewer


CALIBRATION = Path("tests/fixtures/sensory/calibration-v1.json")


def apply_theme(page: str, theme: str) -> str:
    """Replace only the theme suffix and pin the resulting style block."""
    css = page.split("<style>")[1].split("</style>")[0]
    styled = css.partition(MARKER)[0].rstrip() + "\n" + theme
    page = replace_one(page, f"<style>{css}</style>", f"<style>{styled}</style>")
    return replace_one(page, digest(css), digest(styled))


def main() -> None:
    """Derive every standalone page before writing changed files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    theme = shared_theme()
    files: dict[Path, bytes] = {}
    for name in PAGES:
        if name == "index.html":
            result = app_index(SITE)
        else:
            path = SITE / name
            result = (
                viewer()
                if name == ROUTE.name
                else apply_theme(path.read_text(encoding="utf-8"), theme)
            )
            files[path] = result.encode("utf-8")
        if args.app:
            files[args.app / "public" / ROUTE.parent / name] = result.encode("utf-8")
    if args.app:
        # Keep portable calibration data in tests, outside the published atlas.
        for fixture in (CALIBRATION, CALIBRATION.with_suffix(".json.license")):
            source = Path(__file__).resolve().parents[1] / fixture
            files[args.app / fixture] = source.read_bytes()
    for path, data in files.items():
        if path.is_file() and path.read_bytes() == data:
            continue
        if args.check:
            parser.error(f"Stale atlas file {path}")
        if args.app and path.parent == args.app / CALIBRATION.parent:
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


if __name__ == "__main__":
    main()
