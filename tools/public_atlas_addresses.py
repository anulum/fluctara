# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Addresses that the atlas scripts answer
"""List the fragments that select a view of an atlas page instead of an element.

``body.html#structure/male/kidneys`` opens a card, and ``conditions.html#blood``
opens a sample. The three link checks of the website accept such a fragment only if
the published script of the page answers it. Language editions share the mesh
files and preserve the same structure keys when the visible names change.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Container
from pathlib import Path
from urllib.parse import unquote, urljoin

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


def _mesh_labels(data: Path, field: str) -> list[str]:
    """Read a column of the layer table without loading the compressed mesh."""
    with data.open(encoding="utf-8") as stream:
        header = []
        for line in stream:
            header.append(line)
            if line.rstrip().endswith("];"):
                break
        else:
            raise ValueError(f"Incomplete layer table in {data.name}")
    table = "".join(header).partition("export const layers = ")[2].strip().removesuffix(";")
    return [str(layer[field]) for layer in json.loads(table)]


def _mesh_views(site: Path) -> list[str]:
    """List the selectable stock structures in the sensory viewer."""
    views: list[str] = []
    for model in ("female", "male"):
        data = site / "js" / f"sensory-{model}-data.js"
        if data.is_file():
            views.extend(re.escape(f"structure/{model}/{key}") for key in _mesh_labels(data, "key"))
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


# Each value comes from the viewer that owns the corresponding link or control.
ATLAS_VALUES = {
    "sensory-volume.js": {"variant": "referenceNames[variant]"},
    "sensory-thorax.js": {
        "model": "referenceNames[model]",
        "structure": "names[key]",
        "layer": "layer",
        "body": "referenceNames[body]",
    },
    "sensory-lab.js": {
        "latency": "latMs",
        "quality": "qPct",
        "threshold": "qGatePct",
        "phase": "sigmaPhi",
    },
    "sensory-map.js": {
        "visible": "shown",
        "total": "snapshot.interfaces.length",
        "count": "count",
        "routes": "total",
        "site": "item.site",
        "state": "liveNames[liveState]",
        "views": "item.views.map((name) => viewNames[name]).join(' / ')",
        "quality": "Math.round(sim.quality * 100)",
        "threshold": "Math.round(qGate * 100)",
    },
    "sensory-anatomy.js": {"device": "montage.display_name"},
    "sensory-guide.js": {
        "site": "dev.body_sites[index]",
        "device": "dev.display_name",
        "visible": "Math.min(filtered.length, state.limit)",
        "total": "filtered.length",
        "remaining": "remaining",
        "devices": "directory.length",
        "sites": "snapshot.interfaces.length",
        "available": "goal.recommended.length",
        "planned": "goal.planned.length",
    },
    "sensory-ecosystem.js": {
        "visible": "visible.length",
        "total": "filtered.length",
        "remaining": "remaining",
        "all": "counts.total_manufacturers",
        "sensing": "counts.sensing_modalities",
        "actuation": "counts.actuation_modalities",
    },
}

# Only the paths below point out of the edition. The map, volume, thorax and
# calibration modules use relative imports to stay in the selected language.
SHARED_ASSETS = {
    "sensory-anatomy.js": (
        "../assets/sensory-relief.svg",
        "../assets/sensory-relief.svg#posterior",
    ),
    "sensory-volume.js": ("./sensory-density.js",),
    "sensory-thorax.js": (
        "./sensory-surface.js",
        "./sensory-thorax-data.js",
        "./sensory-head-data.js",
        "./sensory-nerves-data.js",
        "./sensory-body-data.js",
        "./sensory-female-data.js",
        "./sensory-male-data.js",
    ),
}
EDITION_LINKS = {
    "sensory-lab.js": ("/safety/",),
    "sensory-map.js": ("/sensory/devices/#site-",),
    "sensory-volume.js": (
        "/human-holonomic-atlas/review.html",
        "/human-holonomic-atlas/body.html#hra1/",
    ),
    "sensory-thorax.js": ("/human-holonomic-atlas/body.html#structure/",),
}


def _mesh_titles(site: Path, translate: Callable[[str], str]) -> dict[str, str]:
    """Keep the asset keys unchanged while translating the titles used by depth picking."""
    titles: dict[str, str] = {}
    models: dict[str, set[str]] = {"male": set(), "female": set(), "bp3d": set()}
    for ref in SHARED_ASSETS["sensory-thorax.js"]:
        if ref.endswith("-data.js"):
            pack = ref.removeprefix("./sensory-").removesuffix("-data.js")
            labels = models.get(pack, models["bp3d"])
            for title in _mesh_labels(site / "js" / ref, "title"):
                target = translate(title)
                if target in labels:
                    raise ValueError(f"Ambiguous anatomy label in {pack}: {target}")
                labels.add(target)
                titles[title] = target
    return titles


def atlas_edits(
    site: Path, filename: str, lang: str, translate: Callable[[str], str]
) -> tuple[dict[str, str], str]:
    """Bind the viewer to its shared data, translated names and edition links."""
    replacements: dict[str, str] = {}
    for ref in SHARED_ASSETS.get(filename, ()):
        replacements[f"'{ref}'"] = json.dumps(urljoin("/js/", ref))
    for route in EDITION_LINKS.get(filename, ()):
        replacements[f"'{route}'"] = json.dumps(f"/{lang}{route}")
    constants = ""
    if filename == "sensory-map.js":
        states = {key: translate(key.title()) for key in ("active", "idle", "refused", "simulated")}
        views = {
            "front": translate("Front"),
            "back": translate("Back"),
            "zoom": translate("Close-up"),
        }
        replacements["'use strict';"] = (
            "'use strict';\n"
            f"  const liveNames = {json.dumps(states, ensure_ascii=False)};\n"
            f"  const viewNames = {json.dumps(views, ensure_ascii=False)};"
        )
    if filename in {"sensory-volume.js", "sensory-thorax.js"}:
        labels = {
            "male": translate("Male"),
            "female": translate("Female"),
            "scan": translate("My scan"),
        }
        constants += f"\nconst referenceNames = {json.dumps(labels, ensure_ascii=False)};\n"
    if filename == "sensory-thorax.js":
        # The option value is a stable key. A localised accessible name is not a selector.
        replacements["panel.querySelector('[aria-label=\"Reference anatomy\"]')"] = (
            """panel.querySelector('option[value="bp3d"]').closest('select')"""
        )
        titles = _mesh_titles(site, translate)
        constants += f"const meshTitles = {json.dumps(titles, ensure_ascii=False)};\n"
        replacements["return layers.map((layer) => {"] = (
            "return layers.map((original) => {\n"
            "\t\tconst layer = { ...original, title: meshTitles[original.title] };"
        )
    return replacements, constants
