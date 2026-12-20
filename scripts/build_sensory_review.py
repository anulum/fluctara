# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build the public, empty surface viewer
"""Build the two static review pages from the same renderer as local exports."""

from __future__ import annotations

import argparse
import base64
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUTE = Path("human-holonomic-atlas/review.html")


MARKER = "/* Shared atlas theme. Also embedded in standalone viewers. */"


def shared_theme() -> str:
    """Return the common style embedded into each offline research page."""
    css = (HERE.parent / "docs/site" / ROUTE.parent / "atlas.css").read_text(encoding="utf-8")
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
    result = result.replace("</style>", shared_theme() + "</style>")
    for tag in ("script", "style"):
        content = result.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
        result = result.replace(f"sha256-{tag}", f"sha256-{digest}")
    return result


def main() -> None:
    """Refresh the public site and optionally a companion app checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="Path to the fluctara-app checkout")
    args = parser.parse_args()
    targets = [HERE.parent / "docs/site" / ROUTE]
    if args.app:
        targets.append(args.app / "public" / ROUTE)
    html = viewer()
    for target in targets:
        target.write_text(html, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
