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
from collections.abc import Container
from pathlib import Path
from urllib.parse import unquote

FOLDER = "human-holonomic-atlas"


def view_addresses(site: Path) -> dict[Path, set[str]]:
    """Return the view addresses of each atlas page, read from the published scripts."""
    pages = {name: site / FOLDER / f"{name}.html" for name in ("body", "conditions", "index")}
    if not all(page.is_file() for page in pages.values()):
        return {}
    scripts = {
        name: (site / "js" / f"atlas-{name}.js").read_text(encoding="utf-8")
        for name in ("conditions", "index")
    }
    sections = (site / "js/atlas-body-sections.js").read_text(encoding="utf-8")
    text = sections.split("self.atlasSections=JSON.parse(")[1].removesuffix(");\n")
    pack = json.loads(json.loads(text))
    result = {
        pages["body"]: {
            f"structure/{model}/{layer[0]}"
            for model in ("female", "male")
            for layer in pack[model]["layers"]
        }
    }
    for name, script in scripts.items():
        handlers = [line for line in script.splitlines() if "location.hash" in line]
        result[pages[name]] = set(re.findall(r"'#([a-z-]+)'", "\n".join(handlers)))
    return result


def _section_views() -> list[str]:
    """Reuse the stock height contract inside Python and Lychee full matches."""
    schema = (
        Path(__file__).resolve().parents[1] / "schemas/fluctara.sensory-section-link.v1.schema.json"
    )
    rules = json.loads(schema.read_text(encoding="utf-8"))["oneOf"]
    # Lychee has no lookaround. The enclosing URL matcher supplies both anchors.
    return [rule["pattern"].removeprefix("^#").removesuffix(r"(?![\s\S])") for rule in rules]


def _mesh_views(site: Path) -> list[str]:
    """Read just the layer tables, leaving the compressed meshes on disk."""
    views = []
    for model in ("female", "male"):
        data = site / "js" / f"sensory-{model}-data.js"
        if not data.is_file():
            continue
        with data.open(encoding="utf-8") as stream:
            header = []
            for line in stream:
                header.append(line)
                if line.strip() == "];":
                    break
        table = "".join(header).split("export const layers = ", 1)[1].strip().removesuffix(";")
        for layer in json.loads(table):
            views.append(re.escape(f"structure/{model}/{layer['key']}"))
    return views


def view_patterns(site: Path) -> dict[Path, re.Pattern[str]]:
    """Build one script fragment matcher per target page for all three link checks."""
    patterns = {}
    for page, addresses in view_addresses(site).items():
        options = [re.escape(value) for value in sorted(addresses)]
        if page.name == "body.html":
            options.extend(_section_views())
        patterns[page] = re.compile("|".join(options))
    sensory = site / "sensory/index.html"
    if sensory.is_file() and (meshes := _mesh_views(site)):
        patterns[sensory] = re.compile("|".join(meshes))
    return patterns


def has_fragment(fragment: str, ids: Container[str], views: re.Pattern[str] | None) -> bool:
    """HTML IDs take decoded text while the view scripts read the literal location hash."""
    return unquote(fragment) in ids or (views is not None and views.fullmatch(fragment) is not None)
