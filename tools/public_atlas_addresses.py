# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Addresses that the atlas scripts answer
"""List the fragments that select a view of an atlas page instead of an element.

``body.html#structure/male/kidneys`` opens a card, and ``conditions.html#blood``
opens a sample. The three link checks of the website accept such a fragment only if
the published script of the page answers it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

FOLDER = "human-holonomic-atlas"


def view_addresses(site: Path) -> dict[Path, set[str]]:
    """Return the view addresses of each atlas page, read from the published scripts."""
    pages = {name: site / FOLDER / f"{name}.html" for name in ("body", "conditions", "index")}
    if not all(page.is_file() for page in pages.values()):
        return {}
    scripts = {
        name: (site / "js" / f"atlas-{name}.js").read_text(encoding="utf-8") for name in pages
    }
    pack, _ = json.JSONDecoder().raw_decode(scripts["body"].split("const pack=", 1)[1])
    result = {
        pages["body"]: {
            f"structure/{model}/{layer[0]}"
            for model in ("female", "male")
            for layer in pack[model]["layers"]
        }
    }
    for name in ("conditions", "index"):
        handlers = [line for line in scripts[name].splitlines() if "location.hash" in line]
        result[pages[name]] = set(re.findall(r"'#([a-z-]+)'", "\n".join(handlers)))
    return result
