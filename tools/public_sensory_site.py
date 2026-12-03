# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensory body map generator
"""Generate the strict-CSP ``/sensory/`` page and its catalogue-derived data script.

This module owns catalogue projection, truthfulness validation, HTML/JS
rendering, and the CLI. Authored anatomical copy, landmark placements, loop
descriptions, and preview scenarios live in ``tools/public_sensory_content.py``.

Run as a module::

    python -m tools.public_sensory_site --site docs/site
    python -m tools.public_sensory_site --site docs/site --check
    python -m tools.public_sensory_site --self-test
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from fluctara.visualization.vocabulary import FIGURE_NAMES
from tools.public_sensory_content import (
    BOUNDARY_TEXT,
    INTERFACE_SPECS,
    LIVE_SCENARIOS,
    LOOP_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    PAGE_DESCRIPTION,
    PAGE_TITLE,
    PLAIN_STATUS_LABELS,
    SILHOUETTE_PATH,
    STATUS_LABELS,
    TRANSPORT_LABELS,
    InterfaceSpec,
    LoopSpec,
    ManufacturerLink,
    PublicStatus,
)
from tools.public_site_gate import STALE_OR_UNSAFE_COPY, SiteParser, validate_strict_page
from tools.public_site_shell import BASE_URL, breadcrumb, footer, navigation, page_head

MARKER = "<!-- generated-by: fluctara-public-sensory-v1 -->"
SCHEMA_VERSION = "fluctara.body-map.v1"
CANONICAL_URL = f"{BASE_URL}/sensory/"
HTML_BYTE_BUDGET = 45_000

# Assembled dynamically so licence scanners read this module's own header only.
_SPDX_TAG = "SPDX-" + "License-Identifier"


class SensorySiteError(RuntimeError):
    """Raised when the sensory body map projection violates a structural or truthfulness rule."""


def project_integration_status(status: IntegrationStatus) -> PublicStatus:
    """Map one canonical ``IntegrationStatus`` onto its honest public tier.

    ``IntegrationStatus.SIMULATED`` always maps to ``"simulated"`` and is never
    promoted to ``"works_today"``.
    """

    if status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
        return "works_today"
    if status is IntegrationStatus.SIMULATED:
        return "simulated"
    return "planned"


def catalog_device_record(
    info: DeviceInfo,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> dict[str, object]:
    """Project one ``DeviceInfo`` entry verbatim from ``DEVICE_CATALOG``."""

    record: dict[str, object] = {
        "device_type": info.device_type.value,
        "display_name": info.display_name,
        "category": info.category.value,
        "sample_rate": info.sample_rate,
        "eeg_channel_count": len(info.eeg_channels),
        "integration": info.integration.value,
        "public_status": project_integration_status(info.integration),
        "paths": [
            {
                "transport": path.transport.value,
                "status": path.status.value,
                "requirement": path.requirement,
            }
            for path in info.paths
        ],
    }
    link = links.get(info.device_type)
    if link is not None:
        record["manufacturer"] = link.to_dict()
    return record


def _format_catalog_device_name(info: DeviceInfo) -> str:
    """Build a concise display title carrying channel count or sample rate when present."""

    parts: list[str] = []
    if info.eeg_channels:
        parts.append(f"{len(info.eeg_channels)} ch")
    if info.sample_rate > 0:
        parts.append(f"{info.sample_rate} Hz")
    if not parts:
        return info.display_name
    return f"{info.display_name} ({' · '.join(parts)})"


def _format_catalog_device_detail(info: DeviceInfo, modality_note: str = "") -> str:
    """Summarise every catalogued transport path in plain customer language."""

    path_summaries = [
        f"{TRANSPORT_LABELS.get(path.transport.value, path.transport.value)} "
        f"({PLAIN_STATUS_LABELS[path.status.value]}): {path.requirement}"
        for path in info.paths
    ]
    joined = " ".join(path_summaries)
    if modality_note:
        return f"{modality_note} {joined}"
    return joined


def _format_catalog_technical_detail(info: DeviceInfo) -> str:
    """Format verbatim catalogue identifiers for the expandable technical details."""

    path_ids = ", ".join(f"{path.transport.value} [{path.status.value}]" for path in info.paths)
    return (
        f"device_type={info.device_type.value} · "
        f"integration={info.integration.value} · "
        f"paths: {path_ids}"
    )


def _status_breakdown_counts(devices: Sequence[Mapping[str, object]]) -> dict[str, int]:
    """Count how many devices on one body site belong to each honest status tier."""

    counts: dict[str, int] = {"works_today": 0, "simulated": 0, "planned": 0}
    for dev in devices:
        tier = str(dev["public_status"])
        counts[tier] = counts.get(tier, 0) + 1
    return counts


def _format_status_breakdown(counts: Mapping[str, int], *, compact: bool = False) -> str:
    """Format an honest per-status summary so mixed sites never hide planned devices."""

    order: tuple[tuple[PublicStatus, str, str], ...] = (
        ("works_today", "✓", "works today"),
        ("simulated", "◈", "simulated"),
        ("planned", "○", "planned"),
    )
    present = [(tier, glyph, label, counts.get(tier, 0)) for tier, glyph, label in order]
    active = [item for item in present if item[3] > 0]
    if len(active) == 1:
        tier, glyph, _, _ = active[0]
        return f"{glyph} {STATUS_LABELS[tier]['label']}"
    if compact:
        return " · ".join(f"{glyph}{count}" for _, glyph, _, count in active)
    return " · ".join(f"{glyph} {count} {label}" for _, glyph, label, count in active)


def _resolve_interface_status(
    catalog_statuses: Sequence[PublicStatus],
    runtime_statuses: Sequence[PublicStatus],
    fallback: PublicStatus,
) -> tuple[PublicStatus, str]:
    """Derive an interface's aggregate public status without inflating simulated entries."""

    all_statuses = [*catalog_statuses, *runtime_statuses]
    if "works_today" in all_statuses:
        return "works_today", IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value
    if "simulated" in all_statuses:
        return "simulated", IntegrationStatus.SIMULATED.value
    if all_statuses:
        return "planned", IntegrationStatus.NOT_INTEGRATED.value
    return fallback, STATUS_LABELS[fallback]["catalog"]


def _project_interface(
    spec: InterfaceSpec,
    catalog: Mapping[DeviceType, DeviceInfo],
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> dict[str, object]:
    """Build one serialised ``fluctara.body-map.v1`` interface entry."""

    devices: list[dict[str, object]] = []
    catalog_statuses: list[PublicStatus] = []
    has_simulated = False

    for device_type in spec.catalog_devices:
        if device_type not in catalog:
            raise SensorySiteError(f"{spec.id}: unknown DeviceType {device_type!r}")
        info = catalog[device_type]
        public_status = project_integration_status(info.integration)
        catalog_statuses.append(public_status)
        if info.integration is IntegrationStatus.SIMULATED:
            has_simulated = True
        device_payload: dict[str, object] = {
            "name": _format_catalog_device_name(info),
            "display_name": info.display_name,
            "source": "catalog",
            "device_type": info.device_type.value,
            "integration": info.integration.value,
            "public_status": public_status,
            "status_plain": PLAIN_STATUS_LABELS[info.integration.value],
            "transports": [path.transport.value for path in info.paths],
            "detail": _format_catalog_device_detail(info, spec.catalog_modality_filter),
            "technical_detail": _format_catalog_technical_detail(info),
        }
        link = links.get(device_type)
        if link is not None:
            device_payload["manufacturer"] = link.to_dict()
        devices.append(device_payload)

    runtime_statuses: list[PublicStatus] = []
    for entry in spec.runtime_devices:
        runtime_statuses.append(entry.public_status)
        if entry.public_status == "simulated":
            has_simulated = True
        devices.append(entry.to_dict())

    status, catalog_status = _resolve_interface_status(
        catalog_statuses, runtime_statuses, spec.fallback_status
    )
    status_counts = _status_breakdown_counts(devices)

    positions: dict[str, dict[str, int | str]] = {}
    if spec.front is not None:
        positions["front"] = spec.front.to_dict()
    if spec.back is not None:
        positions["back"] = spec.back.to_dict()

    return {
        "id": spec.id,
        "site": spec.site,
        "modality": spec.modality,
        "direction": spec.direction,
        "status": status,
        "catalog_status": catalog_status,
        "status_counts": status_counts,
        "status_breakdown": _format_status_breakdown(status_counts),
        "callout_status": _format_status_breakdown(status_counts, compact=True),
        "has_simulated": has_simulated,
        "views": list(spec.views),
        "pos": positions,
        "short_label": spec.short_label,
        "wave_kind": spec.wave_kind,
        "summary": spec.summary,
        "devices": devices,
        "note": spec.note,
    }


def build_snapshot(
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    specs: Sequence[InterfaceSpec] = INTERFACE_SPECS,
    loops: Sequence[LoopSpec] = LOOP_SPECS,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> dict[str, object]:
    """Build the complete ``fluctara.body-map.v1`` data snapshot from live code sources."""

    catalog_devices = {
        device_type.value: catalog_device_record(info, links)
        for device_type, info in catalog.items()
    }
    interfaces = [_project_interface(spec, catalog, links) for spec in specs]
    snapshot: dict[str, object] = {
        "schema": SCHEMA_VERSION,
        "generated_from": "fluctara.devices.catalog",
        "manufacturer_disclaimer": MANUFACTURER_DISCLAIMER,
        "status_labels": {key: dict(value) for key, value in STATUS_LABELS.items()},
        "visual_vocabulary": {
            "figure_names": list(FIGURE_NAMES),
            "max_brightness": MAXIMUM_VISUAL_BRIGHTNESS,
        },
        "catalog_devices": catalog_devices,
        "interfaces": interfaces,
        "loops": [loop.to_dict() for loop in loops],
        "live_scenarios": {key: dict(value) for key, value in LIVE_SCENARIOS.items()},
    }
    validate_snapshot(snapshot, catalog=catalog, links=links)
    return snapshot


def _validate_manufacturer_url(device_label: str, link: ManufacturerLink) -> None:
    """Refuse non-HTTPS, off-host, credentialed, fragment, or query-bearing vendor URLs."""

    parsed = urlparse(link.url)
    if parsed.scheme != "https":
        raise SensorySiteError(f"{device_label}: manufacturer link must use https: {link.url!r}")
    if not link.allowed_host or parsed.hostname != link.allowed_host:
        raise SensorySiteError(
            f"{device_label}: host {parsed.hostname!r} does not match "
            f"allowed_host {link.allowed_host!r}"
        )
    if parsed.username or parsed.password:
        raise SensorySiteError(f"{device_label}: manufacturer link must not carry credentials")
    if parsed.query or parsed.fragment:
        raise SensorySiteError(
            f"{device_label}: manufacturer link must not carry tracking or query parameters"
        )


def _validate_manufacturer_link_table(
    catalog: Mapping[DeviceType, DeviceInfo],
    links: Mapping[DeviceType, ManufacturerLink],
) -> None:
    """Verify every real-product device has one valid link and non-product entries have none."""

    forbidden = sorted(dt.value for dt in links if dt in NON_PRODUCT_CATALOG_DEVICES)
    if forbidden:
        raise SensorySiteError(f"non-product device must not carry manufacturer link: {forbidden}")
    expected_real = set(catalog) - NON_PRODUCT_CATALOG_DEVICES
    missing = sorted(dt.value for dt in expected_real - set(links))
    if missing:
        raise SensorySiteError(f"real-product device missing manufacturer link: {missing}")
    for dt, link in links.items():
        _validate_manufacturer_url(dt.value, link)


def _validate_device_manufacturer_field(
    label: str,
    dt: DeviceType,
    record: Mapping[str, object],
    links: Mapping[DeviceType, ManufacturerLink],
) -> None:
    """Ensure projected manufacturer metadata matches the allowlisted editorial entry exactly."""

    expected_link = links.get(dt)
    actual = record.get("manufacturer")
    if expected_link is None:
        if actual is not None:
            raise SensorySiteError(f"{label}: non-product device must not carry manufacturer link")
        return
    if actual != expected_link.to_dict():
        raise SensorySiteError(f"{label}: manufacturer link missing or altered in snapshot")


def _validate_catalog_section(
    raw_catalog: object,
    catalog: Mapping[DeviceType, DeviceInfo],
    links: Mapping[DeviceType, ManufacturerLink],
) -> set[str]:
    """Verify every catalogued ``DeviceType`` is present with its verbatim status and link."""

    if not isinstance(raw_catalog, Mapping):
        raise SensorySiteError("catalog_devices must be a mapping")
    expected_keys = {dt.value for dt in catalog}
    if set(raw_catalog.keys()) != expected_keys:
        missing = sorted(expected_keys - set(raw_catalog.keys()))
        extra = sorted(set(raw_catalog.keys()) - expected_keys)
        raise SensorySiteError(f"catalog_devices drift: missing={missing}, extra={extra}")

    for dt, info in catalog.items():
        record = raw_catalog[dt.value]
        if not isinstance(record, Mapping):
            raise SensorySiteError(f"{dt.value}: malformed catalog record")
        if record.get("integration") != info.integration.value:
            raise SensorySiteError(
                f"{dt.value}: integration status {record.get('integration')!r} "
                f"differs from catalog {info.integration.value!r}"
            )
        expected_tier = project_integration_status(info.integration)
        if record.get("public_status") != expected_tier:
            raise SensorySiteError(
                f"{dt.value}: public_status {record.get('public_status')!r} "
                f"must equal {expected_tier!r} (no status inflation)"
            )
        _validate_device_manufacturer_field(dt.value, dt, record, links)
    return expected_keys


def _validate_interfaces_section(
    interfaces: object,
    catalog: Mapping[DeviceType, DeviceInfo],
    expected_keys: set[str],
    links: Mapping[DeviceType, ManufacturerLink],
) -> set[str]:
    """Verify every interface is well-formed and all catalogued devices are mapped honestly."""

    if not isinstance(interfaces, Sequence) or isinstance(interfaces, str) or not interfaces:
        raise SensorySiteError("interfaces must be a non-empty sequence")

    mapped_catalog_devices: set[str] = set()
    interface_ids: set[str] = set()
    for item in interfaces:
        if not isinstance(item, Mapping):
            raise SensorySiteError("every interface entry must be a mapping")
        item_id = str(item.get("id", ""))
        if not item_id or item_id in interface_ids:
            raise SensorySiteError(f"duplicate or empty interface id: {item_id!r}")
        interface_ids.add(item_id)
        devices = item.get("devices")
        if not isinstance(devices, Sequence) or isinstance(devices, str) or not devices:
            raise SensorySiteError(f"{item_id}: interface must list at least one device or route")
        for dev in devices:
            if not isinstance(dev, Mapping):
                raise SensorySiteError(f"{item_id}: malformed device entry")
            if dev.get("source") == "catalog":
                dt_value = str(dev.get("device_type", ""))
                mapped_catalog_devices.add(dt_value)
                dt = DeviceType(dt_value)
                cat_info = catalog[dt]
                if dev.get("integration") != cat_info.integration.value:
                    raise SensorySiteError(
                        f"{item_id}/{dt_value}: integration status does not match DEVICE_CATALOG"
                    )
                expected_tier = project_integration_status(cat_info.integration)
                if dev.get("public_status") != expected_tier:
                    raise SensorySiteError(
                        f"{item_id}/{dt_value}: simulated or unintegrated device was promoted"
                    )
                _validate_device_manufacturer_field(f"{item_id}/{dt_value}", dt, dev, links)
        expected_counts = _status_breakdown_counts(devices)
        if item.get("status_counts") != expected_counts:
            raise SensorySiteError(f"{item_id}: status_counts differs from per-device statuses")
        expected_breakdown = _format_status_breakdown(expected_counts)
        if item.get("status_breakdown") != expected_breakdown:
            raise SensorySiteError(f"{item_id}: status_breakdown differs from per-device statuses")

    if mapped_catalog_devices != expected_keys:
        unmapped = sorted(expected_keys - mapped_catalog_devices)
        raise SensorySiteError(f"unmapped DEVICE_CATALOG entries: {unmapped}")
    return interface_ids


def validate_snapshot(
    snapshot: Mapping[str, object],
    *,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> None:
    """Refuse a snapshot that drops a device, inflates a status, or alters vendor links."""

    if snapshot.get("schema") != SCHEMA_VERSION:
        raise SensorySiteError(f"schema must equal {SCHEMA_VERSION!r}")
    if snapshot.get("manufacturer_disclaimer") != MANUFACTURER_DISCLAIMER:
        raise SensorySiteError("manufacturer_disclaimer must match MANUFACTURER_DISCLAIMER")

    _validate_manufacturer_link_table(catalog, links)

    vocab = snapshot.get("visual_vocabulary")
    if not isinstance(vocab, Mapping):
        raise SensorySiteError("visual_vocabulary must be a mapping")
    figure_names = vocab.get("figure_names")
    if not isinstance(figure_names, Sequence) or tuple(figure_names) != FIGURE_NAMES:
        raise SensorySiteError("visual_vocabulary.figure_names must match FIGURE_NAMES verbatim")
    if vocab.get("max_brightness") != MAXIMUM_VISUAL_BRIGHTNESS:
        raise SensorySiteError(
            "visual_vocabulary.max_brightness must match MAXIMUM_VISUAL_BRIGHTNESS"
        )

    expected_keys = _validate_catalog_section(snapshot.get("catalog_devices"), catalog, links)
    interface_ids = _validate_interfaces_section(
        snapshot.get("interfaces"), catalog, expected_keys, links
    )

    loops = snapshot.get("loops")
    if not isinstance(loops, Sequence) or isinstance(loops, str) or len(loops) != 5:
        raise SensorySiteError("expected exactly 5 closed-loop pathways")
    for loop in loops:
        if not isinstance(loop, Mapping):
            raise SensorySiteError("every loop entry must be a mapping")
        for endpoint_key in ("from", "to", "secondary_from", "secondary_to"):
            endpoint = loop.get(endpoint_key)
            if endpoint is not None and endpoint not in interface_ids:
                raise SensorySiteError(
                    f"loop {loop.get('id')!r}: unknown endpoint {endpoint!r} for {endpoint_key}"
                )

    lowered_dump = json.dumps(snapshot, ensure_ascii=False).lower()
    for phrase in STALE_OR_UNSAFE_COPY:
        if phrase in lowered_dump:
            raise SensorySiteError(f"forbidden public copy detected in snapshot: {phrase!r}")


def render_data_js(snapshot: Mapping[str, object]) -> str:
    """Serialise the validated body-map snapshot as a strict-CSP static JS file."""

    validate_snapshot(snapshot)
    encoded = json.dumps(snapshot, indent=2, ensure_ascii=False).replace("</", r"<\/")
    return (
        f"// {_SPDX_TAG}: AGPL-3.0-or-later\n"
        "// Commercial license available\n"
        "// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.\n"
        "// © Code 2020–2026 Miroslav Šotek. All rights reserved.\n"
        "// ORCID: 0009-0009-3560-0851\n"
        "// Contact: www.anulum.li | protoscience@anulum.li\n"
        "// Fluctara — Generated sensory body map snapshot (fluctara.devices.catalog)\n"
        "// Generated by tools/public_sensory_site.py — do not edit by hand.\n"
        "(function () {\n"
        "  'use strict';\n"
        f"  window.FLUCTARA_BODY_MAP = Object.freeze({encoded});\n"
        "})();\n"
    )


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
) -> str:
    """Render static HTML devices with per-device status chips and manufacturer links."""

    parts: list[str] = []
    for dev in devices:
        assert isinstance(dev, Mapping)
        name_html = escape(str(dev["name"]), quote=False)
        tier = str(dev["public_status"])
        status_meta = status_labels[tier]
        assert isinstance(status_meta, Mapping)
        chip_cls = _CHIP_CLASS[tier]
        chip_text = (
            f"{escape(str(status_meta['glyph']), quote=False)} "
            f"{escape(str(status_meta['label']), quote=False)}"
        )
        chip_html = f'<span class="dc {chip_cls}">{chip_text}</span>'
        dt_val = dev.get("device_type")
        dt_attr = f' data-dt="{_esc_attr(str(dt_val))}"' if dt_val else ""
        st_attr = f' data-st="{_esc_attr(tier)}"'
        mfr = dev.get("manufacturer")
        if isinstance(mfr, Mapping):
            display_name = str(dev.get("display_name") or dev["name"])
            mfr_name = str(mfr["manufacturer"])
            hint = str(mfr["hint"])
            url = str(mfr["url"])
            aria = f"{display_name} — {mfr_name} ({hint})"
            note = mfr.get("model_note")
            note_html = f' <span class="mn">{escape(str(note), quote=False)}</span>' if note else ""
            link_html = (
                f' <a class="ml" href="{_esc_attr(url)}" rel="noopener" '
                f'target="_blank" aria-label="{_esc_attr(aria)}">'
                f"{escape(mfr_name, quote=False)} "
                f'<span class="mh">({escape(hint, quote=False)})</span></a>'
                f"{note_html}"
            )
        else:
            link_html = ""
        parts.append(
            f'<span class="tbl-dev"{dt_attr}{st_attr}>{name_html} {chip_html}{link_html}</span>'
        )
    return f'<div class="tbl-dev-list">{"".join(parts)}</div>'


def _render_static_table_rows(snapshot: Mapping[str, object]) -> str:
    """Render static fallback HTML rows so crawlers and no-JS readers see the full table."""

    interfaces = snapshot["interfaces"]
    status_labels = snapshot["status_labels"]
    assert isinstance(interfaces, Sequence)
    assert isinstance(status_labels, Mapping)

    rows: list[str] = []
    for item in interfaces:
        assert isinstance(item, Mapping)
        direction_label = "● Measures" if item["direction"] == "measures" else "◆ Acts"
        devices = item["devices"]
        assert isinstance(devices, Sequence)
        devices_html = _render_device_cell(devices, status_labels)
        status_cell = escape(str(item["status_breakdown"]), quote=False)
        rows.append(
            "<tr>"
            f"<td>{escape(str(item['site']), quote=False)}</td>"
            f'<td class="td-mono">{escape(direction_label, quote=False)}</td>'
            f"<td>{escape(str(item['modality']), quote=False)}</td>"
            f"<td>{devices_html}</td>"
            f'<td class="td-mono">{status_cell}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _render_header_and_controls(crumbs: str) -> str:
    """Render the page header, honesty strip, toolbar, and live-preview telemetry bar."""

    lines = (
        f"    {crumbs}",
        '    <header class="sensory-header">',
        "      <div>",
        '        <p class="sensory-eyebrow">Sensory Interfaces · Anatomical Map</p>',
        "        <h1>Where Fluctara senses the body, acts on it, and closes a loop.</h1>",
        "      </div>",
        "      <div>",
        '        <p class="sensory-lede">',
        "          Every interface below maps directly to <code>fluctara.devices.catalog</code>"
        " and the",
        "          session runtime. Select any anatomical landmark, flip anterior and posterior"
        " views,",
        "          filter by direction or status, step through all five closed-loop pathways,"
        " or preview",
        "          how the live app shows active, idle, simulated, and fail-closed refused states.",
        "        </p>",
        "      </div>",
        '      <div class="honesty-strip">',
        "        <span><strong>Honest catalogue status:</strong></span>",
        (
            '        <span><span class="glyph glyph-measure" aria-hidden="true">✓</span> '
            "<strong>Works today</strong> = adapter implemented, hardware not yet qualified</span>"
        ),
        (
            '        <span><span class="glyph glyph-sim" aria-hidden="true">◈</span> '
            "<strong>Simulated</strong> = synthetic demonstration signal</span>"
        ),
        (
            '        <span><span class="glyph" aria-hidden="true">○</span> '
            "<strong>Planned</strong> = not built yet</span>"
        ),
        "        <span>· No medical or efficacy claims.</span>",
        "      </div>",
        "    </header>",
        "",
        '    <section class="sensory-toolbar" aria-label="Body map display mode and filters">',
        '      <div class="tool-group" role="group" aria-label="Surface mode">',
        '        <span class="tool-label">Surface</span>',
        (
            '        <button type="button" class="seg-btn" id="mode-site-btn" '
            'aria-pressed="true">Atlas (fluctara.com)</button>'
        ),
        (
            '        <button type="button" class="seg-btn mode-live" id="mode-app-btn" '
            'aria-pressed="false">Live Session Preview (app)</button>'
        ),
        "      </div>",
        "",
        '      <div class="tool-group" role="group" aria-label="Filter by direction">',
        '        <span class="tool-label">Direction</span>',
        '        <button type="button" class="seg-btn" data-dir="all" aria-pressed="true">'
        "All</button>",
        (
            '        <button type="button" class="seg-btn" data-dir="measures" '
            'aria-pressed="false"><span class="glyph glyph-measure" aria-hidden="true">●</span>'
            " Measures</button>"
        ),
        (
            '        <button type="button" class="seg-btn" data-dir="acts" '
            'aria-pressed="false"><span class="glyph glyph-act" aria-hidden="true">◆</span>'
            " Acts</button>"
        ),
        (
            '        <button type="button" class="seg-btn" data-dir="loop" '
            'aria-pressed="false"><span class="glyph glyph-loop" aria-hidden="true">⟶</span>'
            " Loops</button>"
        ),
        "      </div>",
        "",
        '      <div class="tool-group" role="group" aria-label="Filter by catalogue status">',
        '        <span class="tool-label">Status</span>',
        '        <button type="button" class="seg-btn" data-status="all" aria-pressed="true">'
        "All</button>",
        (
            '        <button type="button" class="seg-btn" data-status="works_today" '
            'aria-pressed="false"><span class="glyph" aria-hidden="true">✓</span> '
            "Works today</button>"
        ),
        (
            '        <button type="button" class="seg-btn" data-status="simulated" '
            'aria-pressed="false"><span class="glyph glyph-sim" aria-hidden="true">◈</span>'
            " Simulated</button>"
        ),
        (
            '        <button type="button" class="seg-btn" data-status="planned" '
            'aria-pressed="false"><span class="glyph" aria-hidden="true">○</span> '
            "Planned</button>"
        ),
        "      </div>",
        "",
        '      <div class="tool-group" role="group" aria-label="Animation preference">',
        (
            '        <button type="button" class="seg-btn motion-btn" id="motion-toggle" '
            'aria-pressed="false">Reduced motion: Off</button>'
        ),
        "      </div>",
        "    </section>",
        "",
        (
            '    <section class="live-bar" id="live-bar" hidden '
            'aria-label="Live in-app session preview scenarios">'
        ),
        '      <div class="live-bar-top">',
        (
            '        <span class="live-badge"><span class="live-dot" aria-hidden="true"></span>'
            " Live In-App Variant Preview · Sensor Bus + Worklet Slots 0–3 + "
            "Multichannel Routing</span>"
        ),
        '        <div class="scenario-pills" role="group" aria-label="Simulated live session'
        ' states">',
        (
            '          <button type="button" class="scenario-btn" data-scenario="rsa_active" '
            'aria-pressed="true">Active: 0.1 Hz RSA + Tactile Ch 3–4</button>'
        ),
        (
            '          <button type="button" class="scenario-btn" data-scenario="sws_active" '
            'aria-pressed="false">Active: SWS PLAS (Slot 0 · EEG)</button>'
        ),
        (
            '          <button type="button" class="scenario-btn" data-scenario="refusal" '
            'aria-pressed="false">Fail-Closed Refusal (A2DP + Screen)</button>'
        ),
        (
            '          <button type="button" class="scenario-btn" data-scenario="sim_demo" '
            'aria-pressed="false">Simulated Demo (Synthetic Bus)</button>'
        ),
        "        </div>",
        "      </div>",
        '      <div class="app-telemetry-strip" aria-live="polite">',
        (
            '        <div class="tele-cell"><span class="tele-k">'
            'Sensor Bus (fluctara.frame.v1)</span><span class="tele-v" id="tele-bus">—</span>'
            "</div>"
        ),
        (
            '        <div class="tele-cell"><span class="tele-k">'
            "Worklet Slots 0–3 &amp; Trust Gate</span>"
            '<span class="tele-v" id="tele-worklet">—</span></div>'
        ),
        (
            '        <div class="tele-cell"><span class="tele-k">'
            'Multichannel Audio Routing</span><span class="tele-v" id="tele-audio">—</span></div>'
        ),
        (
            '        <div class="tele-cell"><span class="tele-k">'
            "Tactile &amp; WebHID Safety Gate</span>"
            '<span class="tele-v" id="tele-tactile">—</span></div>'
        ),
        "      </div>",
        "    </section>",
    )
    return "\n".join(line.lstrip() for line in lines)


def _render_anatomical_svg() -> str:
    """Render the inline Anterior/Posterior anatomical SVG and visual-grammar legend."""

    svg_aria = (
        "Anatomical human body map of Fluctara sensory interfaces. "
        "Use Tab or Arrow keys to move between body sites and Enter to inspect."
    )
    spine_ticks = (
        "M 224 162 H 236 M 224 176 H 236 M 223 192 H 237 M 223 210 H 237 "
        "M 223 228 H 237 M 223 246 H 237 M 223 264 H 237 M 223 282 H 237 "
        "M 223 300 H 237 M 223 318 H 237 M 222 338 H 238 M 222 356 H 238 "
        "M 222 374 H 238 M 223 392 H 237"
    )
    legend_text = (
        '<text x="8" y="8.5" text-anchor="middle" dominant-baseline="central" '
        'font-size="{size}"{weight} fill="var({fill})">{glyph}</text>'
    )
    lines = (
        '      <div class="stage-card">',
        '        <div class="stage-head">',
        '          <span class="stage-title" id="view-readout">'
        "Anterior (Front) · Anatomical Reference</span>",
        '          <div class="stage-controls">',
        (
            '            <button type="button" class="mini-btn" id="view-front-btn" '
            'aria-pressed="true">Front (Anterior)</button>'
        ),
        (
            '            <button type="button" class="mini-btn" id="view-back-btn" '
            'aria-pressed="false">Back (Posterior)</button>'
        ),
        (
            '            <button type="button" class="mini-btn" id="overlay-toggle-btn" '
            'aria-pressed="true">Internal overlay</button>'
        ),
        "          </div>",
        "        </div>",
        "",
        '        <div class="svg-stage">',
        (
            '          <svg id="body-svg" class="body-svg" viewBox="-64 0 588 760" '
            f'role="group" aria-label="{svg_aria}">'
        ),
        "            <defs>",
        (
            '              <pattern id="hatch-sim" width="5" height="5" '
            'patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        ),
        '                <rect width="5" height="5" fill="var(--bg-primary)"/>',
        (
            '                <line x1="0" y1="0" x2="0" y2="5" '
            'stroke="var(--state-simulated)" stroke-width="2.2"/>'
        ),
        "              </pattern>",
        (
            '              <pattern id="hatch-refused" width="5" height="5" '
            'patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">'
        ),
        '                <rect width="5" height="5" fill="var(--bg-primary)"/>',
        (
            '                <line x1="0" y1="0" x2="0" y2="5" '
            'stroke="var(--state-refused)" stroke-width="2.4"/>'
        ),
        "              </pattern>",
        '              <marker id="loop-arrow" viewBox="0 0 10 10" refX="8" refY="5" '
        'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
        '                <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="var(--dir-loop)"/>'
        "              </marker>",
        f'              <path id="body-sil" d="{SILHOUETTE_PATH}"/>',
        "            </defs>",
        "",
        '            <line class="anatomy-midline" x1="230" y1="20" x2="230" y2="742"/>',
        '            <g class="anatomy-guides">',
        '              <text x="-54" y="22">CRANIAL / 10-20</text>',
        '              <text x="-54" y="206">THORACIC</text>',
        '              <text x="-54" y="366">ABDOMINAL</text>',
        '              <text x="-54" y="556">DISTAL / PALMAR</text>',
        '              <text x="514" y="22" text-anchor="end">MEDIAN AXIS 0</text>',
        '              <text x="514" y="746" text-anchor="end">ANATOMICAL SCALE 1:1</text>',
        "            </g>",
        "",
        '            <g id="view-front" class="anatomy-view is-current">',
        '              <use class="body-silhouette" href="#body-sil"/>',
        '              <g class="anatomy-internal" data-internal="1">',
        (
            '                <path class="anatomy-organ" d="M 228 56 C 210 56, 198 68, '
            '198 84 C 198 91, 204 95, 214 94 C 221 93, 227 89, 228 84 Z"/>'
        ),
        (
            '                <path class="anatomy-organ" d="M 232 56 C 250 56, 262 68, '
            '262 84 C 262 91, 256 95, 246 94 C 239 93, 233 89, 232 84 Z"/>'
        ),
        '                <path d="M 196 78 Q 230 67 264 78" stroke-dasharray="2 3"/>',
        '                <path d="M 205 63 Q 230 56 255 63" stroke-dasharray="2 3"/>',
        '                <ellipse cx="212" cy="105" rx="8.5" ry="4.5"/>',
        '                <ellipse cx="248" cy="105" rx="8.5" ry="4.5"/>',
        '                <path d="M 230 100 L 227 120 Q 230 123 233 120"/>',
        '                <path d="M 220 135 Q 230 139 240 135"/>',
        (
            '                <path d="M 190 101 C 186 105, 186 114, 190 118 '
            'M 270 101 C 274 105, 274 114, 270 118"/>'
        ),
        '                <path d="M 218 164 L 226 198 M 242 164 L 234 198"/>',
        (
            '                <path d="M 224 200 C 202 197, 174 202, 152 212 '
            'M 236 200 C 258 197, 286 202, 308 212"/>'
        ),
        (
            '                <path class="anatomy-organ" d="M 224 218 C 203 219, 184 238, '
            '180 268 C 178 288, 182 308, 194 313 C 206 310, 217 306, 224 307 Z"/>'
        ),
        (
            '                <path class="anatomy-organ" d="M 236 218 C 257 219, 276 238, '
            '280 268 C 282 288, 278 308, 266 313 C 254 310, 243 306, 236 307 Z"/>'
        ),
        '                <path d="M 176 322 Q 204 304 230 315 Q 256 304 284 322"'
        ' stroke-width="1.35"/>',
        '                <path d="M 230 202 L 230 296"/>',
        '                <path d="M 182 238 Q 206 244 226 238 M 234 238 Q 254 244 278 238"/>',
        '                <path d="M 178 258 Q 205 266 226 258 M 234 258 Q 255 266 282 258"/>',
        '                <path d="M 176 279 Q 204 288 226 280 M 234 280 Q 256 288 284 279"/>',
        '                <path d="M 178 301 Q 205 314 230 298 Q 255 314 282 301"/>',
        (
            '                <path class="anatomy-organ anatomy-heart" d="M 236 254 '
            "C 242 246, 258 248, 261 262 C 264 276, 256 291, 244 295 "
            'C 235 291, 229 278, 231 265 C 231 259, 233 256, 236 254 Z"/>'
        ),
        (
            '                <path d="M 225 148 C 224 188, 227 218, 234 252 '
            'M 235 148 C 236 188, 239 224, 237 254" stroke-dasharray="2 3"/>'
        ),
        (
            '                <path d="M 152 214 C 138 258, 120 330, 88 434 '
            'M 308 214 C 322 258, 340 330, 372 434" stroke-dasharray="2.5 4"/>'
        ),
        '                <path d="M 172 394 Q 230 412 288 394"/>',
        '                <ellipse cx="196" cy="560" rx="11" ry="8"/>',
        '                <ellipse cx="264" cy="560" rx="11" ry="8"/>',
        "              </g>",
        "            </g>",
        "",
        '            <g id="view-back" class="anatomy-view">',
        '              <use class="body-silhouette" href="#body-sil"/>',
        '              <g class="anatomy-internal" data-internal="1">',
        (
            '                <path class="anatomy-organ" d="M 200 72 C 204 56, 256 56, '
            '260 72 C 263 96, 256 122, 230 126 C 204 122, 197 96, 200 72 Z"/>'
        ),
        (
            '                <path d="M 200 94 Q 230 88 260 94 M 204 112 Q 230 108 256 112" '
            'stroke-dasharray="2 3"/>'
        ),
        '                <text class="anatomy-landmark-label" x="213" y="109">O1</text>',
        '                <text class="anatomy-landmark-label" x="240" y="109">O2</text>',
        '                <path d="M 230 144 L 230 416" stroke-width="1.6"/>',
        f'                <path d="{spine_ticks}"/>',
        (
            '                <path class="anatomy-organ" '
            'd="M 218 398 L 242 398 L 236 428 L 224 428 Z"/>'
        ),
        (
            '                <path class="anatomy-organ" '
            'd="M 164 218 L 214 222 L 208 294 L 176 286 Z"/>'
        ),
        (
            '                <path class="anatomy-organ" '
            'd="M 296 218 L 246 222 L 252 294 L 284 286 Z"/>'
        ),
        '                <rect class="anatomy-tactile-zone" x="200" y="256" width="60"'
        ' height="72" rx="10"/>',
        '                <rect class="anatomy-tactile-zone" x="204" y="340" width="52"'
        ' height="44" rx="8"/>',
        '                <path d="M 174 434 Q 202 454 228 446 M 286 434 Q 258 454 232 446"/>',
        "              </g>",
        "            </g>",
        "",
        '            <g id="markers-layer"></g>',
        '            <g id="loop-layer" class="loop-layer" aria-hidden="true"></g>',
        "          </svg>",
        "        </div>",
        "",
        '        <div class="stage-legend" aria-label="Symbol and status legend">',
        '          <div class="legend-col">',
        "            <h2>Direction (Shape + Colour)</h2>",
        '            <div class="legend-items">',
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" '
            'fill="var(--dir-measure)" stroke="var(--dir-measure)" stroke-width="1.5"/>'
            "</svg> Measures (senses)</span>"
        ),
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><polygon points="8,1.5 14.5,8 8,14.5 1.5,8" '
            'fill="var(--dir-act)" stroke="var(--dir-act)" stroke-width="1.5"/>'
            "</svg> Acts (outputs)</span>"
        ),
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><line x1="1" y1="8" x2="12" y2="8" '
            'stroke="var(--dir-loop)" stroke-width="2"/><polygon points="10,4.5 15,8 10,11.5" '
            'fill="var(--dir-loop)"/></svg> Feedback loop</span>'
        ),
        "            </div>",
        "          </div>",
        '          <div class="legend-col">',
        "            <h2>Catalogue Status (Fill + Stroke + Glyph)</h2>",
        '            <div class="legend-items">',
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" '
            'fill="var(--dir-measure)" stroke="var(--dir-measure)" stroke-width="1.5"/>'
            + legend_text.format(
                size="8", weight=' font-weight="700"', fill="--on-accent", glyph="✓"
            )
            + "</svg> Works today</span>"
        ),
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" '
            'fill="url(#hatch-sim)" stroke="var(--state-simulated)" stroke-width="1.5"/>'
            + legend_text.format(
                size="7.5", weight=' font-weight="700"', fill="--text-primary", glyph="◈"
            )
            + "</svg> Simulated</span>"
        ),
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" '
            'fill="var(--bg-primary)" stroke="var(--text-secondary)" stroke-width="1.5" '
            'stroke-dasharray="2.6 2"/>'
            + legend_text.format(size="8", weight="", fill="--text-primary", glyph="○")
            + "</svg> Planned</span>"
        ),
        (
            '              <span class="legend-item"><svg class="legend-svg" '
            'viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" '
            'fill="url(#hatch-refused)" stroke="var(--state-refused)" stroke-width="1.5"/>'
            + legend_text.format(
                size="8", weight=' font-weight="700"', fill="--text-primary", glyph="✕"
            )
            + "</svg> Refused (app)</span>"
        ),
        "            </div>",
        "          </div>",
        "        </div>",
        "      </div>",
    )
    return "\n".join(line.lstrip() for line in lines)


def _render_right_rail_and_footer_sections(
    total_interfaces: int, table_rows: str, boundary_text: str
) -> str:
    """Render the loop stepper, detail inspector, static inventory table, and boundary box."""

    lines = (
        '      <div class="right-rail">',
        '        <section class="sensory-panel" aria-label="Closed-loop feedback pathways">',
        '          <div class="panel-head">',
        '            <span class="panel-kicker">'
        "Closed-Loop Pathways (5) · Measure → Decide → Act</span>",
        '            <button type="button" class="mini-btn" id="clear-loop-btn" hidden>'
        "Clear loop</button>",
        "          </div>",
        '          <div class="loop-list" id="loop-list" role="group" '
        'aria-label="Select feedback loop"></div>',
        '          <div class="stepper-box" id="loop-stepper" hidden>',
        '            <div class="stepper-tabs" role="group" aria-label="Loop execution phase">',
        (
            '              <button type="button" class="step-tab" data-step="0" '
            'aria-pressed="true">1 · Measure</button>'
        ),
        (
            '              <button type="button" class="step-tab" data-step="1" '
            'aria-pressed="false">2 · Decide</button>'
        ),
        (
            '              <button type="button" class="step-tab" data-step="2" '
            'aria-pressed="false">3 · Act</button>'
        ),
        "            </div>",
        '            <p class="stepper-text" id="stepper-text" aria-live="polite"></p>',
        '            <div class="stepper-meta">',
        '              <span id="stepper-gate"></span>',
        (
            '              <button type="button" class="mini-btn" id="loop-play-btn" '
            'aria-pressed="false">Auto-step</button>'
        ),
        "            </div>",
        "          </div>",
        "        </section>",
        "",
        (
            '        <section class="sensory-panel inspector" id="inspector" '
            'aria-live="polite" aria-label="Selected sensory interface details">'
        ),
        '          <div class="inspector-badges" id="insp-badges"></div>',
        '          <h2 id="insp-title">Select a body site</h2>',
        '          <p class="inspector-site" id="insp-site"></p>',
        '          <p class="inspector-desc" id="insp-desc"></p>',
        '          <div class="wave-card">',
        '            <div class="wave-head">',
        '              <span id="wave-label">Illustrative signal signature</span>',
        '              <span id="wave-stamp">Illustrative only — not live telemetry</span>',
        "            </div>",
        (
            '            <canvas id="wave-canvas" class="wave-canvas" width="460" height="54" '
            'role="img" aria-label="Illustrative waveform schematic for selected sensory '
            'modality"></canvas>'
        ),
        "          </div>",
        '          <ul class="device-list" id="insp-devices"></ul>',
        f'          <p class="mfr-disclaimer">{escape(MANUFACTURER_DISCLAIMER)}</p>',
        '          <p class="inspector-note" id="insp-note"></p>',
        "        </section>",
        "      </div>",
        "    </section>",
        "",
        '    <section class="table-section" aria-labelledby="table-heading">',
        '      <div class="table-section-head">',
        '        <h2 id="table-heading">Complete Sensory Interface Inventory</h2>',
        (
            '        <span class="count-status" id="visible-count" aria-live="polite">'
            f"Showing {total_interfaces} of {total_interfaces} interfaces</span>"
        ),
        "      </div>",
        f'      <p class="mfr-disclaimer">{escape(MANUFACTURER_DISCLAIMER)}</p>',
        '      <div class="table-wrap">',
        '        <table class="sensory-table">',
        "          <thead>",
        "            <tr>",
        "              <th>Body Site</th>",
        "              <th>Direction</th>",
        "              <th>Modality</th>",
        "              <th>Devices &amp; Routes</th>",
        "              <th>Catalogue Status</th>",
        "            </tr>",
        "          </thead>",
        '          <tbody id="inventory-tbody">',
        table_rows,
        "          </tbody>",
        "        </table>",
        "      </div>",
        "    </section>",
        "",
        '    <aside class="boundary-box" aria-label="Stated limits">',
        "      <h2>What this page does not claim</h2>",
        f"      <p>{escape(boundary_text)}</p>",
        "    </aside>",
        "  </div>",
    )
    return "\n".join(line.lstrip() for line in lines)


def render_html(
    snapshot: Mapping[str, object],
    *,
    boundary_text: str = BOUNDARY_TEXT,
) -> str:
    """Render ``docs/site/sensory/index.html`` through the shared public site shell."""

    if not boundary_text.strip() or "not a medical device" not in boundary_text.lower():
        raise SensorySiteError("boundary_text must state the non-medical limit explicitly")
    validate_snapshot(snapshot)

    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    crumbs = breadcrumb([("Home", "/"), ("Sensory body map", None)])
    table_rows = _render_static_table_rows(snapshot)

    body = "\n".join(
        (
            "",
            '<main id="main-content" class="sensory-main">',
            '  <div class="container">',
            _render_header_and_controls(crumbs),
            "",
            '    <section class="sensory-workspace" aria-label="Interactive anatomical'
            ' sensory map">',
            _render_anatomical_svg(),
            "",
            _render_right_rail_and_footer_sections(len(interfaces), table_rows, boundary_text),
            "",
        )
    )
    html = (
        page_head(
            PAGE_TITLE,
            PAGE_DESCRIPTION,
            CANONICAL_URL,
            1,
            marker=MARKER,
            extra_stylesheet="sensory.css",
            extra_scripts=("sensory-data.js", "sensory-map.js"),
        )
        + navigation("/sensory/")
        + body
        + footer(1, CANONICAL_URL)
    )

    validate_rendered_html(html)
    return html


def validate_rendered_html(html: str) -> None:
    """Enforce strict CSP, byte budget, safe copy, and structural landmarks on rendered HTML."""

    encoded_size = len(html.encode("utf-8"))
    if encoded_size > HTML_BYTE_BUDGET:
        raise SensorySiteError(
            f"sensory/index.html exceeds HTML byte budget: {encoded_size} > {HTML_BYTE_BUDGET}"
        )
    parser = SiteParser()
    parser.feed(html)
    errors = validate_strict_page(
        "sensory/index.html",
        parser,
        html,
        CANONICAL_URL,
        generated_marker="generated-by: fluctara-public-sensory-v1",
    )
    if errors:
        raise SensorySiteError("; ".join(errors))
    if MANUFACTURER_DISCLAIMER not in html:
        raise SensorySiteError("rendered HTML must include the manufacturer disclaimer")
    lowered = html.lower()
    for phrase in STALE_OR_UNSAFE_COPY:
        if phrase in lowered:
            raise SensorySiteError(f"forbidden public copy detected in rendered HTML: {phrase!r}")


def build(site_root: Path) -> list[Path]:
    """Write ``docs/site/sensory/index.html`` and ``docs/site/js/sensory-data.js``."""

    snapshot = build_snapshot()
    html = render_html(snapshot)
    data_js = render_data_js(snapshot)

    html_path = site_root / "sensory" / "index.html"
    js_path = site_root / "js" / "sensory-data.js"
    html_path.parent.mkdir(parents=True, exist_ok=True)
    js_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(html, encoding="utf-8")
    js_path.write_text(data_js, encoding="utf-8")
    return [html_path, js_path]


def check(site_root: Path) -> list[str]:
    """Report drift if committed HTML or JS files differ from the current catalogue render."""

    snapshot = build_snapshot()
    expected = {
        site_root / "sensory" / "index.html": render_html(snapshot),
        site_root / "js" / "sensory-data.js": render_data_js(snapshot),
    }
    drift: list[str] = []
    for path, content in expected.items():
        rel = path.relative_to(site_root).as_posix()
        if not path.is_file():
            drift.append(f"{rel}: generated file is missing")
        elif path.read_text(encoding="utf-8") != content:
            drift.append(f"{rel}: committed file differs from current catalogue render")
    return drift


def _assert_refused(label: str, expected: str, action: Callable[[], object]) -> None:
    """Require one negative-control probe to raise ``SensorySiteError`` matching ``expected``."""

    try:
        action()
    except SensorySiteError as error:
        if expected not in str(error):
            raise SensorySiteError(f"{label}: raised unexpected error: {error}") from error
        return
    raise SensorySiteError(f"{label}: violating input passed without refusal")


def self_test() -> int:
    """Prove every structural and truthfulness refusal fires, returning the probe count."""

    base_snapshot = build_snapshot()
    raw_catalog = base_snapshot["catalog_devices"]
    assert isinstance(raw_catalog, Mapping)
    synth_entry = raw_catalog[DeviceType.SYNTHETIC_EEG.value]
    assert isinstance(synth_entry, Mapping)
    valid_html = render_html(base_snapshot)

    probes: tuple[tuple[str, str, Callable[[], object]], ...] = (
        (
            "simulated promotion",
            "no status inflation",
            lambda: validate_snapshot(
                {
                    **base_snapshot,
                    "catalog_devices": {
                        **dict(raw_catalog),
                        DeviceType.SYNTHETIC_EEG.value: {
                            **dict(synth_entry),
                            "public_status": "works_today",
                        },
                    },
                }
            ),
        ),
        (
            "invented visual vocabulary",
            "FIGURE_NAMES",
            lambda: validate_snapshot(
                {
                    **base_snapshot,
                    "visual_vocabulary": {
                        "figure_names": [*FIGURE_NAMES, "invented_mandala"],
                        "max_brightness": MAXIMUM_VISUAL_BRIGHTNESS,
                    },
                }
            ),
        ),
        (
            "missing non-medical boundary",
            "non-medical",
            lambda: render_html(base_snapshot, boundary_text="   "),
        ),
        (
            "inline style attribute",
            "inline styles",
            lambda: validate_rendered_html(
                valid_html.replace("<main ", '<main style="color:red" ', 1)
            ),
        ),
        (
            "unmapped catalog device",
            "unmapped DEVICE_CATALOG",
            lambda: build_snapshot(
                specs=[
                    replace(
                        INTERFACE_SPECS[0],
                        catalog_devices=INTERFACE_SPECS[0].catalog_devices[1:],
                    ),
                    *INTERFACE_SPECS[1:],
                ]
            ),
        ),
        (
            "synthetic device manufacturer link",
            "non-product device must not carry manufacturer link",
            lambda: build_snapshot(
                links={
                    **dict(MANUFACTURER_LINKS),
                    DeviceType.SYNTHETIC_EEG: ManufacturerLink(
                        manufacturer="Synthetic",
                        url="https://example.invalid/",
                        allowed_host="example.invalid",
                        checked_date="2026-12-03",
                    ),
                }
            ),
        ),
        (
            "non-https manufacturer link",
            "must use https",
            lambda: build_snapshot(
                links={
                    **dict(MANUFACTURER_LINKS),
                    DeviceType.POLAR_H10: replace(
                        MANUFACTURER_LINKS[DeviceType.POLAR_H10],
                        url="http://www.polar.com/en/sensors/h10-heart-rate-sensor",
                    ),
                }
            ),
        ),
        (
            "tracking query parameter in manufacturer link",
            "tracking or query parameters",
            lambda: build_snapshot(
                links={
                    **dict(MANUFACTURER_LINKS),
                    DeviceType.POLAR_H10: replace(
                        MANUFACTURER_LINKS[DeviceType.POLAR_H10],
                        url="https://www.polar.com/en/sensors/h10-heart-rate-sensor?utm_source=x",
                    ),
                }
            ),
        ),
    )
    for label, expected, action in probes:
        _assert_refused(label, expected, action)
    return len(probes)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for building, checking, and self-testing the sensory body map page."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    parser.add_argument("--check", action="store_true", help="Fail if committed files drift")
    parser.add_argument("--self-test", action="store_true", help="Prove the refusals fire")
    args = parser.parse_args(argv)

    if args.self_test:
        count = self_test()
        print(
            f"public-sensory-site self-test: PASS ({count} negative controls, "
            f"{len(DEVICE_CATALOG)} catalog devices)"
        )
        return 0

    site_root = args.site.resolve()
    if args.check:
        drift = check(site_root)
        for item in drift:
            print(f"FAIL: {item}", file=sys.stderr)
        if drift:
            return 1
        print(
            f"public-sensory-site: PASS ({len(INTERFACE_SPECS)} interfaces, "
            f"{len(DEVICE_CATALOG)} catalog devices)"
        )
        return 0

    written = build(site_root)
    print(f"public-sensory-site: wrote {len(written)} files")
    for path in written:
        print(f"  {path.relative_to(site_root)}: {path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
