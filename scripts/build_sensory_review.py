# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build the public, empty surface viewer
"""Build the standalone viewer and optional hosted and downloadable app copies."""

from __future__ import annotations

import argparse
import base64
import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.build_sensory_atlas import app_copy, app_downloads, apply_menu
else:
    from build_sensory_atlas import app_copy, app_downloads, apply_menu

HERE = Path(__file__).resolve().parent
ROUTE = Path("human-holonomic-atlas/review.html")


MARKER = "/* Shared atlas theme. Also embedded in standalone viewers. */"


SCAN = HERE.parent / "docs/site/js/sensory-scan.js"
BEGIN = "// Shared local JSON reader"
END = "// End local JSON reader"


def shared_reader() -> str:
    """Inline the calibration reader so local files work without network access."""
    source = SCAN.read_text(encoding="utf-8")
    return BEGIN + source.split(BEGIN)[1].split(END)[0] + END


def shared_theme() -> str:
    """Return the common style embedded into each offline research page."""
    css = (HERE / "atlas" / "atlas.css").read_text(encoding="utf-8")
    if css.count(MARKER) != 1:
        raise ValueError("Expected one shared atlas theme")
    return css[css.index(MARKER) :]


def viewer() -> str:
    """Pin the only script and style allowed to run in the isolated viewer."""
    source = (HERE / "sensory_surface_map.html").read_text(encoding="utf-8")
    result = (HERE / "sensory_review.html").read_text(encoding="utf-8")
    for marker, start, end in (
        ("/*STYLE*/", "<style>", "</style>"),
        ("/*RENDERER*/", "// Shared renderer", "// End shared renderer"),
    ):
        if source.count(start) != 1 or source.count(end) != 1 or result.count(marker) != 1:
            raise ValueError("Review template changed")
        result = result.replace(marker, source.split(start)[1].split(end)[0])
    result = result.replace("/*LOCAL_JSON*/", shared_reader())
    result = apply_menu(result, ROUTE.name)
    result = result.replace("</style>", shared_theme() + "</style>")
    for tag in ("script", "style"):
        content = result.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
        result = result.replace(f"sha256-{tag}", f"sha256-{digest}")
    return result


def main() -> None:
    """Refresh the standalone review page and optionally a companion app checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="Path to the fluctara-app checkout")
    parser.add_argument("--check", action="store_true", help="Report stale viewers without writing")
    args = parser.parse_args()
    source = viewer()
    targets = {HERE / "atlas" / ROUTE.name: source}
    if args.app:
        target = args.app / "public" / ROUTE
        targets[target] = app_copy(source)
        for name, download in app_downloads({ROUTE.name: source}).items():
            targets[target.parent / name] = download
    for target, html in targets.items():
        if args.check:
            if not target.is_file() or target.read_bytes() != html.encode("utf-8"):
                parser.error(f"Stale review page {target}")
            continue
        target.write_text(html, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
