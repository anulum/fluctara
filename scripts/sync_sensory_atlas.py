# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Share research viewer styles without external dependencies
"""Synchronise standalone viewers, the Devices scan reader and calibration fixtures.

Run python scripts/sync_sensory_atlas.py --app ../fluctara-app after editing
atlas.css or docs/site/js/sensory-scan.js. Use --check for a read-only comparison.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.build_sensory_atlas import PAGES, SITE, app_index, digest, replace_one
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
    from build_sensory_atlas import PAGES, SITE, app_index, digest, replace_one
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


DEVICE_SCAN = Path("src/components/devices/sensory-scan.js")
CALIBRATION = Path("tests/fixtures/sensory/calibration-v1.json")
APP_POLICY = '<script src="/ui-init.js"></script>'
"""The application's parser-blocking script that registers the default Trusted Types policy."""


def app_copy(page: str) -> str:
    """Load the application's Trusted Types policy before the first script of an app copy.

    The application enforces Trusted Types, so a page it serves registers the default policy
    before any of its own scripts run, whether they sit in the head or at the end of the body.
    Each page's own policy admits only its inline script by hash, so the copy also admits
    same-origin scripts, which the application's header policy admits already; the effective
    policy is therefore unchanged. The standalone site does not serve that script, so only
    the copies written into the application receive it.
    """
    first = page.index("<script")
    page = page[:first] + APP_POLICY + page[first:]
    return replace_one(page, "script-src 'sha256-", "script-src 'self' 'sha256-")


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
            files[args.app / "public" / ROUTE.parent / name] = app_copy(result).encode("utf-8")
    if args.app:
        files[args.app / DEVICE_SCAN] = SCAN.read_bytes()
        # Keep portable calibration data in tests, outside the published atlas.
        for fixture in (CALIBRATION, CALIBRATION.with_suffix(".json.license")):
            source = Path(__file__).resolve().parents[1] / fixture
            files[args.app / fixture] = source.read_bytes()
    for path, data in files.items():
        if path.is_file() and path.read_bytes() == data:
            continue
        if args.check:
            parser.error(f"Stale atlas file {path}")
        if args.app and path in (
            args.app / DEVICE_SCAN,
            args.app / CALIBRATION,
            args.app / CALIBRATION.with_suffix(".json.license"),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


if __name__ == "__main__":
    main()
