# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static sensory device inventory
"""Render the device directory with stable links and no script dependency."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path

from scripts.generated_header import dated_output

from tools.public_sensory.access import profile_url, reference_nav, reference_sections
from tools.public_sensory_content import (
    BOUNDARY_TEXT,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
)
from tools.public_site_gate import SiteParser, validate_strict_page
from tools.public_site_shell import BASE_URL, breadcrumb, footer, navigation, page_head

_HTML_SPDX_TAG = "SPDX-" + "License-Identifier"
ROOT = "/sensory/devices/"
MARKER = "<!-- generated-by: fluctara-sensory-devices-v1 -->"


@dataclass(frozen=True)
class Inventory:
    """Generated documents, links to body sites and pre-directory fragments."""

    pages: dict[str, str]
    site_urls: dict[str, str]
    legacy_links: str


_CHIP_CLASS: Mapping[str, str] = {
    "works_today": "s-works",
    "simulated": "s-sim",
    "planned": "s-planned",
}


def _esc_attr(value: str) -> str:
    """Escape a double-quoted HTML attribute value without inflating apostrophes."""

    return escape(value, quote=True).replace("&#x27;", "'")


def _render_device_cell(
    devices: Sequence[object],
    status_labels: Mapping[str, object],
    seen_anchor_ids: set[str],
) -> str:
    """Render static HTML devices with per-device status chips, anchors, and vendor links."""

    parts: list[str] = []
    for dev in devices:
        assert isinstance(dev, Mapping)
        display_name = str(dev.get("display_name") or dev["name"])
        short_name = display_name.split(" (")[0] if dev.get("source") != "catalog" else display_name
        name_html = escape(short_name, quote=False)
        tier = str(dev["public_status"])
        status_meta = status_labels[tier]
        assert isinstance(status_meta, Mapping)
        chip_cls = _CHIP_CLASS[tier]
        chip_text = (
            f"{escape(str(status_meta['glyph']), quote=False)} "
            f"{escape(str(status_meta['label']), quote=False)}"
        )
        chip_html = f'<b class="dc {chip_cls}">{chip_text}</b>'
        dt_val = dev.get("device_type")
        is_primary = False
        id_attr = ""
        if dt_val:
            dt_str = str(dt_val)
            id_attr = f' data-dt="{_esc_attr(dt_str)}"'
            if dt_str not in seen_anchor_ids:
                seen_anchor_ids.add(dt_str)
                is_primary = True
                id_attr += f' id="{_esc_attr(dt_str)}"'
        mfr = dev.get("manufacturer")
        if isinstance(mfr, Mapping) and is_primary:
            mfr_name = str(mfr["manufacturer"])
            url = str(mfr["url"])
            note = mfr.get("model_note")
            note_html = f' <i class="mn">{escape(str(note), quote=False)}</i>' if note else ""
            label = _esc_attr(f"{display_name} — {mfr_name} ({MANUFACTURER_LINK_HINT})")
            link_html = (
                f' <a href="{_esc_attr(url)}" rel="noopener" target="_blank" aria-label="{label}">'
                f"{escape(mfr_name, quote=False)} ({MANUFACTURER_LINK_HINT})</a>{note_html}"
            )
        elif isinstance(mfr, Mapping) and dt_val:
            link_html = (
                f' <a href="#{_esc_attr(str(dt_val))}" '
                f'aria-label="See {_esc_attr(display_name)} details">↑</a>'
            )
        else:
            link_html = ""
        if is_primary:
            name_html = f'<a href="{profile_url(str(dt_val))}">{name_html}</a>'
        parts.append(
            f'<span{id_attr} data-status="{_esc_attr(tier)}" '
            f'data-integration="{_esc_attr(str(dev["integration"]))}">'
            f"{name_html} {chip_html}{link_html}</span>"
        )
    return f'<div class="dl">{"".join(parts)}</div>'


def page_header(year: int, title: str) -> str:
    """Render the ownership notice for a generated sensory page."""
    return (
        "<!--\n"
        f"{_HTML_SPDX_TAG}: AGPL-3.0-or-later\n"
        "Commercial license available\n"
        f"© Concepts 1996–{year} Miroslav Šotek. All rights reserved.\n"
        f"© Code 2020–{year} Miroslav Šotek. All rights reserved.\n"
        "ORCID: 0009-0009-3560-0851\n"
        "Contact: www.anulum.li | protoscience@anulum.li\n"
        f"Fluctara — {title}\n"
        "-->\n"
    )


def _body(route: str, title: str, content: str, lead: str = "") -> str:
    canonical = BASE_URL + route
    depth = route.count("/") - 1
    trail: list[tuple[str, str | None]] = [("Home", "/"), ("Sensory body map", "/sensory/")]
    if route != ROOT:
        trail.append(("Device inventory", ROOT))
    trail.append((title, None))
    intro = lead or ("Choose a body site, then select a model for connection and account details.")
    return (
        page_head(
            f"{title} — Fluctara",
            lead
            or (
                f"{title} by body site. Check adapter status, simulated signals, "
                "planned devices and manufacturer links on the Fluctara sensory map."
            ),
            canonical,
            depth,
            marker=MARKER,
            extra_stylesheet="sensory.css",
        )
        + navigation("/sensory/")
        + '<main id="main-content" class="sensory-main">'
        '<div class="container sensory-wide inventory">'
        + breadcrumb(trail)
        + '<header class="sensory-header"><div><p class="sensory-eyebrow">Sensory</p>'
        f"<h1>{escape(title)}</h1>"
        f"<p>{escape(intro)}</p></div></header>"
        f"<p>{escape(BOUNDARY_TEXT)}</p>"
        f'<p class="mfr-disclaimer">{escape(MANUFACTURER_DISCLAIMER)}</p>'
        + reference_nav(route)
        + content
        + '<p><a href="/sensory/">Return to the interactive body map</a></p></div>'
        + footer(depth, canonical)
    )


def _dated_page(route: str, body: str, site_root: Path | None, today: date | None) -> str:
    target = site_root / route.lstrip("/") / "index.html" if site_root is not None else None
    return dated_output(
        target, today, lambda year: page_header(year, "Sensory device inventory") + body
    )


def _checked_files(pages: Mapping[str, str], budget: int) -> dict[str, str]:
    files = {}
    for route, html in pages.items():
        path = route.lstrip("/") + "index.html"
        parser = SiteParser()
        parser.feed(html)
        errors = validate_strict_page(path, parser, html, BASE_URL + route, generated_marker=MARKER)
        # A duplicated body site can also exceed the budget. Report both.
        if len(html.encode()) > budget:
            errors.append(f"{path} exceeds HTML byte budget of {budget}")
        if errors:
            raise ValueError("; ".join(errors))
        files[path] = html
    return files


def render_references(
    budget: int, *, site_root: Path | None = None, today: date | None = None
) -> dict[str, str]:
    """Apply the directory's page constraints and publication dates to every guide."""
    pages = {
        route: _dated_page(route, _body(route, title, content, lead), site_root, today)
        for route, title, lead, content in reference_sections()
    }
    return _checked_files(pages, budget)


def _family(item: Mapping[str, object]) -> tuple[str, str]:
    if item["id"] == "scalp-eeg":
        return "eeg", "EEG devices"
    if item["direction"] == "measures":
        return "sensors", "Sensors and measurement routes"
    return "outputs", "Output devices and routes"


def render_inventory(
    snapshot: Mapping[str, object],
    budget: int,
    *,
    site_root: Path | None = None,
    today: date | None = None,
) -> Inventory:
    """Keep one directory while it fits, then publish independently bounded families."""
    interfaces = snapshot["interfaces"]
    labels = snapshot["status_labels"]
    assert isinstance(interfaces, Sequence) and isinstance(labels, Mapping)
    title = "Sensory device inventory"
    groups: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    for item in interfaces:
        assert isinstance(item, Mapping)
        groups.setdefault(_family(item), []).append(item)

    # Count across all families so the root index and destination agree.
    names = Counter(str(item["site"]) for item in interfaces)

    def site_label(item: Mapping[str, object]) -> str:
        name = str(item["site"])
        if names[name] > 1:
            name = f"{name} · {item['short_label']}"
        return escape(name)

    pages: dict[str, str] = {}
    sites: dict[str, str] = {}
    anchors: dict[str, str] = {}

    def _document(route: str, title: str, content: str) -> str:
        return _dated_page(route, _body(route, title, content), site_root, today)

    def render_sites(route: str, items: Sequence[Mapping[str, object]]) -> str:
        seen: set[str] = set()
        sections: list[str] = []
        links: list[str] = []
        for item in items:
            key = str(item["id"])
            site = site_label(item)
            fragment = "site-" + key
            sites[key] = route + "#" + fragment
            devices = item["devices"]
            assert isinstance(devices, Sequence)
            for device in devices:
                assert isinstance(device, Mapping)
                if device.get("device_type"):
                    dt = _esc_attr(str(device["device_type"]))
                    name = escape(str(device.get("display_name") or device["name"]))
                    anchors.setdefault(dt, f'<a id="{dt}" href="{route}#{dt}">{name}</a>')
            links.append(f'<a href="#{fragment}">{site} ({len(devices)})</a>')
            direction = "Measures" if item["direction"] == "measures" else "Acts"
            sections.append(
                f'<section id="{fragment}"><h2>{site}</h2>'
                f"<p>{direction} · {escape(str(item['modality']))}</p>"
                + _render_device_cell(devices, labels, seen)
                + '<a href="#sites">Back to body sites</a></section>'
            )
        return (
            '<nav id="sites" aria-label="Body sites">'
            + "".join(links)
            + "</nav>"
            + "".join(sections)
        )

    index = _document(ROOT, title, render_sites(ROOT, interfaces))
    if len(index.encode()) > budget:
        anchors.clear()
        links = []
        for (slug, name), items in groups.items():
            route = ROOT + slug + "/"
            pages[route] = _document(route, name, render_sites(route, items))
            links.append(f'<h2><a href="{route}">{name}</a></h2>')
            for item in items:
                url = sites[str(item["id"])]
                links.append(f'<a href="{url}">{site_label(item)}</a>')
        index = _document(
            ROOT, title, '<nav id="sites" aria-label="Device families">' + "".join(links) + "</nav>"
        )
    pages[ROOT] = index
    files = _checked_files(pages, budget)
    return Inventory(
        files, sites, '<div class="device-targets">' + "".join(anchors.values()) + "</div>"
    )
