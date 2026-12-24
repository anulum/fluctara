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
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from scripts.generated_header import dated_output

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from fluctara.visualization.vocabulary import FIGURE_NAMES
from tools.public_sensory import (
    build_ecosystem_payload,
    build_insets_payload,
    build_lab_payload,
    build_layers_payload,
    validate_ecosystem_payload,
    validate_insets_payload,
    validate_lab_payload,
    validate_layers_payload,
)
from tools.public_sensory_anatomy import (
    FIGURE_VARIANTS,
    MARKER_OVERRIDES_BY_FIGURE,
    NEUTRAL_SILHOUETTE_COMPACT,
    build_anatomy_payload,
    render_anatomy_reference_html,
    render_figure_selector_html,
    validate_anatomy_payload,
)
from tools.public_sensory_content import (
    BOUNDARY_TEXT,
    INTERFACE_SPECS,
    LIVE_SCENARIOS,
    LOOP_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    PAGE_DESCRIPTION,
    PAGE_TITLE,
    PLAIN_STATUS_LABELS,
    STATUS_LABELS,
    TRANSPORT_LABELS,
    BodyView,
    InterfaceSpec,
    LoopSpec,
    ManufacturerLink,
    MarkerPlacement,
    PublicStatus,
)
from tools.public_sensory_figure import FigureVariantId
from tools.public_sensory_guide import (
    build_guide_payload,
    render_catalogue_controls_and_research_html,
    render_compatibility_and_goals_html,
    render_static_loop_buttons,
    validate_guide_payload,
)
from tools.public_sensory_loops import build_loop_choreography, validate_loop_choreography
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
    figure_overrides: Mapping[
        str, Mapping[FigureVariantId, Mapping[BodyView, MarkerPlacement]]
    ] = MARKER_OVERRIDES_BY_FIGURE,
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
        if spec.catalog_modality_filter:
            device_payload["secondary_modality"] = True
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

    positions: dict[str, dict[str, object]] = {}
    if spec.front is not None:
        positions["front"] = spec.front.to_dict()
    if spec.back is not None:
        positions["back"] = spec.back.to_dict()

    pos_by_figure: dict[str, dict[str, dict[str, object]]] = {}
    overrides = figure_overrides.get(spec.id)
    if overrides:
        for fig_id, view_map in overrides.items():
            pos_by_figure[fig_id] = {v: placement.to_dict() for v, placement in view_map.items()}
        positions = pos_by_figure.get("neutral", positions)

    payload: dict[str, object] = {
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
    if pos_by_figure:
        payload["pos_by_figure"] = pos_by_figure
    return payload


def build_snapshot(
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    specs: Sequence[InterfaceSpec] = INTERFACE_SPECS,
    loops: Sequence[LoopSpec] = LOOP_SPECS,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
    figure_overrides: Mapping[
        str, Mapping[FigureVariantId, Mapping[BodyView, MarkerPlacement]]
    ] = MARKER_OVERRIDES_BY_FIGURE,
) -> dict[str, object]:
    """Build the complete ``fluctara.body-map.v1`` data snapshot from live code sources."""

    catalog_devices = {
        device_type.value: catalog_device_record(info, links)
        for device_type, info in catalog.items()
    }
    interfaces = [_project_interface(spec, catalog, links, figure_overrides) for spec in specs]
    loop_dicts = [loop.to_dict() for loop in loops]
    guide = build_guide_payload(catalog, interfaces, loop_dicts, links)
    anatomy = build_anatomy_payload(catalog)
    layers = build_layers_payload()
    insets = build_insets_payload(specs)
    ecosystem = build_ecosystem_payload(catalog=catalog, links=links)
    loop_choreography = build_loop_choreography(interfaces=specs, loops=loops)
    lab = build_lab_payload(catalog, interfaces, loop_dicts)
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
        "loops": loop_dicts,
        "loop_choreography": loop_choreography,
        "guide": guide,
        "anatomy": anatomy,
        "layers": layers,
        "insets": insets,
        "ecosystem": ecosystem,
        "lab": lab,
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

    guide = snapshot.get("guide")
    if not isinstance(guide, Mapping):
        raise SensorySiteError("guide must be a mapping")
    try:
        validate_guide_payload(guide, catalog)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    anatomy = snapshot.get("anatomy")
    if not isinstance(anatomy, Mapping):
        raise SensorySiteError("anatomy must be a mapping")
    try:
        validate_anatomy_payload(anatomy, catalog)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    layers = snapshot.get("layers")
    if not isinstance(layers, Mapping):
        raise SensorySiteError("layers must be a mapping")
    try:
        validate_layers_payload(layers)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    insets = snapshot.get("insets")
    if not isinstance(insets, Mapping):
        raise SensorySiteError("insets must be a mapping")
    try:
        validate_insets_payload(insets)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    ecosystem = snapshot.get("ecosystem")
    if not isinstance(ecosystem, Mapping):
        raise SensorySiteError("ecosystem must be a mapping")
    try:
        validate_ecosystem_payload(ecosystem, catalog=catalog, links=links)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    loop_choreography = snapshot.get("loop_choreography")
    if not isinstance(loop_choreography, Mapping):
        raise SensorySiteError("loop_choreography must be a mapping")
    try:
        validate_loop_choreography(loop_choreography, loops=LOOP_SPECS)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    lab = snapshot.get("lab")
    if not isinstance(lab, Mapping):
        raise SensorySiteError("lab must be a mapping")
    try:
        validate_lab_payload(lab, catalog=catalog)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    lowered_dump = json.dumps(snapshot, ensure_ascii=False).lower()
    for phrase in STALE_OR_UNSAFE_COPY:
        if phrase in lowered_dump:
            raise SensorySiteError(f"forbidden public copy detected in snapshot: {phrase!r}")


def render_data_js(
    snapshot: Mapping[str, object], *, target: Path | None = None, today: date | None = None
) -> str:
    """Serialise the validated body-map snapshot as a strict-CSP static JS file."""

    validate_snapshot(snapshot)
    encoded = json.dumps(snapshot, indent=2, ensure_ascii=False).replace("</", r"<\/")
    return dated_output(target, today, lambda year: _snapshot_script(encoded, year))


def _snapshot_script(encoded: str, year: int) -> str:
    """Wrap a validated snapshot in the public script."""
    return (
        f"// {_SPDX_TAG}: AGPL-3.0-or-later\n"
        "// Commercial license available\n"
        f"// © Concepts 1996–{year} Miroslav Šotek. All rights reserved.\n"
        f"// © Code 2020–{year} Miroslav Šotek. All rights reserved.\n"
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
            if dt_str not in seen_anchor_ids:
                seen_anchor_ids.add(dt_str)
                is_primary = True
                id_attr = f' id="{_esc_attr(dt_str)}"'
        mfr = dev.get("manufacturer")
        if isinstance(mfr, Mapping) and is_primary:
            mfr_name = str(mfr["manufacturer"])
            url = str(mfr["url"])
            note = mfr.get("model_note")
            note_html = f' <i class="mn">{escape(str(note), quote=False)}</i>' if note else ""
            link_html = (
                f' <a href="{_esc_attr(url)}" rel="noopener" target="_blank">'
                f"{escape(mfr_name, quote=False)}</a>{note_html}"
            )
        elif isinstance(mfr, Mapping) and dt_val:
            link_html = f' <a href="#{_esc_attr(str(dt_val))}">↑</a>'
        else:
            link_html = ""
        # Styled as `.dl > :where(span)`; the class would cost 16 bytes on each of ~50 devices.
        parts.append(f"<span{id_attr}>{name_html} {chip_html}{link_html}</span>")
    return f'<div class="dl">{"".join(parts)}</div>'


def _render_static_table_rows(snapshot: Mapping[str, object]) -> str:
    """Render static fallback HTML rows so crawlers and no-JS readers see the full table."""

    interfaces = snapshot["interfaces"]
    status_labels = snapshot["status_labels"]
    assert isinstance(interfaces, Sequence)
    assert isinstance(status_labels, Mapping)

    seen_anchor_ids: set[str] = set()
    rows: list[str] = []
    for item in interfaces:
        assert isinstance(item, Mapping)
        direction_label = "● Measures" if item["direction"] == "measures" else "◆ Acts"
        devices = item["devices"]
        assert isinstance(devices, Sequence)
        devices_html = _render_device_cell(devices, status_labels, seen_anchor_ids)
        status_cell = escape(str(item["status_breakdown"]), quote=False)
        # HTML closes each td at the next cell or row end. Keep every static cell.
        rows.append(
            "<tr>"
            f'<th scope="row">{escape(str(item["site"]), quote=False)}</th>'
            f'<td class="tm">{escape(direction_label, quote=False)}'
            f"<td>{escape(str(item['modality']), quote=False)}"
            f"<td>{devices_html}"
            f'<td class="tm">{status_cell}'
            "</tr>"
        )
    return "".join(rows)


def _render_header_and_controls(crumbs: str) -> str:
    """Render a compact header so the clinical figure dominates above the fold."""

    lines = (
        crumbs,
        '<header class="sensory-header">',
        '<div><p class="sensory-eyebrow">Sensory Interfaces · Clinical Atlas</p>'
        '<h1 class="fx" data-fx="phase">'
        "Sensory body map</h1>"
        "<p>Where Fluctara senses the body, acts on it, and closes a loop.</p></div>",
        '<p class="sensory-lede">'
        "Choose a clinical figure, inspect 19 anatomical sites, explore EEG 10–20 montages, "
        "and trace all five closed-loop pathways. "
        '<a href="/human-holonomic-atlas/">Human Holonomic Atlas</a></p>',
        '<div class="honesty-strip">'
        "<span><b>Status:</b></span>"
        '<span><i class="glyph glyph-measure" aria-hidden="true">✓</i> '
        "<b>Works today</b> = adapter implemented, qualification pending</span>"
        '<span><i class="glyph glyph-sim" aria-hidden="true">◈</i> '
        "<b>Simulated</b> = test signal</span>"
        '<span><i class="glyph" aria-hidden="true">○</i> <b>Planned</b> = not built yet</span>'
        "<span>· No medical or efficacy claims.</span></div>",
        "</header>",
        '<nav class="sensory-jump" id="sensory-jump-bar" aria-label="Section navigation">'
        '<a href="#body-atlas">Map</a>'
        '<a href="#loop-list">Loops</a>'
        '<a href="#anatomy-reference">Anatomy</a>'
        '<a href="#compatibility">Compatibility</a>'
        '<a href="#device-guide">Guide</a>'
        '<a href="#table-heading">Inventory</a></nav>',
        '<section class="sensory-toolbar" aria-label="Display filters">',
        '<div class="tool-group" role="group" aria-label="Surface">'
        '<span class="tool-label">Surface</span>'
        '<button type="button" class="seg-btn" id="mode-site-btn" aria-pressed="true">'
        "Atlas (fluctara.com)</button>"
        '<button type="button" class="seg-btn mode-live" id="mode-app-btn" aria-pressed="false">'
        "Live Session Preview (app)</button></div>",
        '<div class="tool-group" role="group" aria-label="Direction">'
        '<span class="tool-label">Direction</span>'
        '<button type="button" class="seg-btn" data-dir="all" aria-pressed="true">All</button>'
        '<button type="button" class="seg-btn" data-dir="measures" aria-pressed="false">'
        '<span class="glyph glyph-measure" aria-hidden="true">●</span> Measures</button>'
        '<button type="button" class="seg-btn" data-dir="acts" aria-pressed="false">'
        '<span class="glyph glyph-act" aria-hidden="true">◆</span> Acts</button>'
        '<button type="button" class="seg-btn" data-dir="loop" aria-pressed="false">'
        '<span class="glyph glyph-loop" aria-hidden="true">⟶</span> Loops</button></div>',
        '<div class="tool-group" role="group" aria-label="Status">'
        '<span class="tool-label">Status</span>'
        '<button type="button" class="seg-btn" data-status="all" aria-pressed="true">All</button>'
        '<button type="button" class="seg-btn" data-status="works_today" aria-pressed="false">'
        '<span class="glyph" aria-hidden="true">✓</span> Works today</button>'
        '<button type="button" class="seg-btn" data-status="simulated" aria-pressed="false">'
        '<span class="glyph glyph-sim" aria-hidden="true">◈</span> Simulated</button>'
        '<button type="button" class="seg-btn" data-status="planned" aria-pressed="false">'
        '<span class="glyph" aria-hidden="true">○</span> Planned</button></div>',
        '<div class="tool-group" role="group" aria-label="Motion">'
        '<button type="button" class="seg-btn motion-btn" id="motion-toggle" '
        'aria-pressed="false">Reduced motion: Off</button></div>',
        "</section>",
        '<section class="live-bar" id="live-bar" hidden aria-label="Live scenarios">',
        '<div class="live-bar-top">'
        '<span class="live-badge"><span class="live-dot" aria-hidden="true"></span>'
        " Live Preview · Bus + Slots 0–3</span>"
        '<div class="scenario-pills" role="group" aria-label="Live preview scenarios">'
        '<button type="button" class="scenario-btn" data-scenario="rsa_active" '
        'aria-pressed="true">0.1 Hz RSA + Tactile</button>'
        '<button type="button" class="scenario-btn" data-scenario="sws_active" '
        'aria-pressed="false">SWS PLAS (Slot 0)</button>'
        '<button type="button" class="scenario-btn" data-scenario="refusal" '
        'aria-pressed="false">Fail-Closed Refusal</button>'
        '<button type="button" class="scenario-btn" data-scenario="sim_demo" '
        'aria-pressed="false">Simulated Demo</button></div></div>',
        '<div class="app-telemetry-strip" aria-live="polite">'
        '<div class="tele-cell"><span class="tele-k">Sensor Bus</span>'
        '<span class="tele-v" id="tele-bus">—</span></div>'
        '<div class="tele-cell"><span class="tele-k">Worklet &amp; Trust Gate</span>'
        '<span class="tele-v" id="tele-worklet">—</span></div>'
        '<div class="tele-cell"><span class="tele-k">Audio Routing</span>'
        '<span class="tele-v" id="tele-audio">—</span></div>'
        '<div class="tele-cell"><span class="tele-k">Tactile &amp; WebHID Gate</span>'
        '<span class="tele-v" id="tele-tactile">—</span></div></div>',
        "</section>",
    )
    return "".join(lines)


def _render_anatomical_svg() -> str:
    """Render the inline Anterior/Posterior clinical SVG and compact legend."""

    neutral = FIGURE_VARIANTS[0]
    svg_aria = neutral.text_alternative
    lines = (
        '<div class="stage-card">',
        '<div class="stage-head">',
        '<span class="stage-title" id="view-readout">Anterior (Front) · Clinical Reference</span>',
        '<div class="stage-controls">',
        '<button type="button" class="mini-btn" id="view-front-btn" aria-pressed="true">'
        "Front (Anterior)</button>",
        '<button type="button" class="mini-btn" id="view-back-btn" aria-pressed="false">'
        "Back (Posterior)</button>",
        '<button type="button" class="mini-btn" id="overlay-toggle-btn" aria-pressed="true">'
        "Internal overlay</button>",
        "</div></div>",
        '<div class="svg-stage">',
        '<svg id="body-svg" class="body-svg" viewBox="-166 0 792 760" '
        f'data-figure="neutral" data-proportion="standard" role="group" '
        f'aria-label="{_esc_attr(svg_aria)}">',
        "<defs>",
        '<pattern id="hatch-sim" width="5" height="5" patternUnits="userSpaceOnUse" '
        'patternTransform="rotate(45)"><rect width="5" height="5" fill="var(--bg-primary)"/>'
        '<line x1="0" y1="0" x2="0" y2="5" stroke="var(--state-simulated)" '
        'stroke-width="2.2"/></pattern>',
        '<pattern id="hatch-refused" width="5" height="5" patternUnits="userSpaceOnUse" '
        'patternTransform="rotate(-45)"><rect width="5" height="5" fill="var(--bg-primary)"/>'
        '<line x1="0" y1="0" x2="0" y2="5" stroke="var(--state-refused)" '
        'stroke-width="2.4"/></pattern>',
        '<marker id="loop-arrow" viewBox="0 0 10 10" refX="8" refY="5" '
        'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
        '<path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="var(--dir-loop)"/></marker>',
        f'<path id="body-sil" d="{NEUTRAL_SILHOUETTE_COMPACT}"/>',
        "</defs>",
        '<line class="anatomy-midline" x1="230" y1="20" x2="230" y2="742"/>',
        '<g id="view-front" class="anatomy-view is-current">'
        '<use class="body-silhouette" href="#body-sil"/>'
        '<g id="internal-front" class="anatomy-internal" data-internal="1">'
        '<g id="internal-front-organs"></g>'
        '<path id="variant-landmarks-front" class="anatomy-sensor-landmarks" d=""/>'
        '<path id="chest-strap-line" class="anatomy-strap-line" d=""/>'
        "</g></g>",
        '<g id="view-back" class="anatomy-view">'
        '<use class="body-silhouette" href="#body-sil"/>'
        '<g id="internal-back" class="anatomy-internal" data-internal="1">'
        '<g id="internal-back-organs"></g>'
        '<path id="variant-landmarks-back" class="anatomy-sensor-landmarks" d=""/>'
        '<path id="variant-spine-back" class="anatomy-spine" d=""/>'
        "</g></g>",
        '<g id="loop-tracks-layer" class="loop-tracks" aria-hidden="true"></g>'
        '<g id="markers-layer"></g><g id="loop-layer" class="loop-layer" aria-hidden="true"></g>',
        "</svg></div>",
        '<div class="mobile-site-strip" id="mobile-site-strip" role="group" '
        'aria-label="Select body site"></div>',
        render_figure_selector_html(),
        '<p class="figure-readout" id="figure-alt-readout" aria-live="polite">'
        f"{escape(neutral.short_label, quote=False)} · Standard — "
        f"{escape(neutral.strap_label, quote=False)}</p>",
        '<div class="stage-legend" aria-label="Legend">'
        '<div class="legend-col"><h2>Direction</h2><div class="legend-items">'
        '<span class="li"><i class="lg lg-m" aria-hidden="true">●</i> Measures</span>'
        '<span class="li"><i class="lg lg-a" aria-hidden="true">◆</i> Acts</span>'
        '<span class="li"><i class="lg lg-l" aria-hidden="true">⟶</i> Loop</span>'
        "</div></div>"
        '<div class="legend-col"><h2>Status</h2><div class="legend-items">'
        '<span class="li"><i class="lg lg-w" aria-hidden="true">✓</i> Works today</span>'
        '<span class="li"><i class="lg lg-s" aria-hidden="true">◈</i> Simulated</span>'
        '<span class="li"><i class="lg lg-p" aria-hidden="true">○</i> Planned</span>'
        '<span class="li"><i class="lg lg-r" aria-hidden="true">✕</i> Refused</span>'
        "</div></div></div></div>",
    )
    return "".join(lines)


def _render_right_rail_and_footer_sections(
    total_interfaces: int,
    static_loops: str,
    anatomy_ref_html: str,
    compat_and_goals_html: str,
    directory_and_research_html: str,
    table_rows: str,
    boundary_text: str,
) -> str:
    """Render the loop stepper, detail inspector, anatomy ref, guide, table, and boundary box."""

    lines = (
        '<div class="right-rail">',
        '<section class="sensory-panel" aria-label="Closed-loop feedback pathways">',
        '<div class="panel-head">',
        '<span class="panel-kicker">Closed-Loop Pathways (5) · Measure → Decide → Act</span>',
        '<button type="button" class="mini-btn" id="clear-loop-btn" hidden>Clear loop</button>',
        "</div>",
        '<div class="loop-list" id="loop-list" role="group" '
        f'aria-label="Select feedback loop">{static_loops}</div>',
        '<div class="stepper-box" id="loop-stepper" hidden>',
        '<div class="stepper-tabs" role="group" aria-label="Loop execution phase">',
        '<button type="button" class="step-tab" data-step="0" aria-pressed="true">'
        "1 · Measure</button>",
        '<button type="button" class="step-tab" data-step="1" aria-pressed="false">'
        "2 · Decide</button>",
        '<button type="button" class="step-tab" data-step="2" aria-pressed="false">'
        "3 · Act</button>",
        "</div>",
        '<p class="stepper-text" id="stepper-text" aria-live="polite"></p>',
        '<div class="stepper-meta"><span id="stepper-gate"></span>'
        '<button type="button" class="mini-btn" id="loop-play-btn" aria-pressed="false">'
        "Auto-step</button></div>",
        "</div></section>",
        '<section class="sensory-panel inspector" id="inspector" aria-live="polite" '
        'aria-label="Selected sensory interface details">',
        '<div class="inspector-badges" id="insp-badges"></div>',
        '<h2 id="insp-title">Select a body site</h2>',
        '<p class="inspector-site" id="insp-site"></p>',
        '<p class="inspector-desc" id="insp-desc"></p>',
        '<div class="wave-card"><div class="wave-head">'
        '<span id="wave-label">Illustrative signal signature</span>'
        '<span id="wave-stamp">Illustrative only — not live telemetry</span></div>'
        '<canvas id="wave-canvas" class="wave-canvas" width="460" height="54" role="img" '
        'aria-label="Illustrative waveform schematic for selected sensory modality"></canvas>'
        "</div>",
        '<ul class="device-list" id="insp-devices"></ul>',
        '<p class="inspector-note" id="insp-note"></p>',
        "</section></div></section>",
        anatomy_ref_html,
        compat_and_goals_html,
        directory_and_research_html,
        '<section class="table-section" aria-labelledby="table-heading">',
        '<div class="table-section-head">',
        '<h2 id="table-heading">Complete Sensory Interface Inventory</h2>',
        '<span class="count-status" id="visible-count" aria-live="polite">'
        f"Showing {total_interfaces} of {total_interfaces} interfaces</span>",
        "</div>",
        '<p class="catalogue-source">Generated from <code>fluctara.devices.catalog</code>.</p>',
        f'<p class="mfr-disclaimer">{escape(MANUFACTURER_DISCLAIMER, quote=False)} '
        f"External link ({escape(MANUFACTURER_LINK_HINT, quote=False)}).</p>",
        '<div class="table-wrap"><table class="sensory-table">'
        '<caption class="sr-only">Every interface on the body map, with its catalogue '
        "status</caption><thead><tr>"
        '<th scope="col">Body Site</th><th scope="col">Direction</th>'
        '<th scope="col">Modality</th><th scope="col">Devices &amp; Routes</th>'
        '<th scope="col">Catalogue Status</th></tr></thead>'
        f'<tbody id="inventory-tbody">{table_rows}</tbody></table></div></section>',
        '<aside class="boundary-box" aria-label="Stated limits">'
        f"<h2>What this page does not claim</h2><p>{escape(boundary_text)}</p></aside>",
        "</div>",
    )
    return "\n".join(lines)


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
    loops = snapshot["loops"]
    guide = snapshot["guide"]
    anatomy = snapshot["anatomy"]
    assert isinstance(interfaces, Sequence)
    assert isinstance(loops, Sequence)
    assert isinstance(guide, Mapping)
    assert isinstance(anatomy, Mapping)
    crumbs = breadcrumb([("Home", "/"), ("Sensory body map", None)])
    anatomy_ref_html = render_anatomy_reference_html(anatomy)
    compat_and_goals = render_compatibility_and_goals_html(guide)
    static_loops = render_static_loop_buttons(loops)
    table_rows = _render_static_table_rows(snapshot)
    dir_and_research = render_catalogue_controls_and_research_html(guide)

    body = "\n".join(
        (
            "",
            '<main id="main-content" class="sensory-main">',
            '<div class="container sensory-wide">',
            _render_header_and_controls(crumbs),
            '<section class="sensory-workspace" id="body-atlas" '
            'aria-label="Interactive anatomical sensory map">',
            _render_anatomical_svg(),
            _render_right_rail_and_footer_sections(
                len(interfaces),
                static_loops,
                anatomy_ref_html,
                compat_and_goals,
                dir_and_research,
                table_rows,
                boundary_text,
            ),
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
            extra_scripts=(
                "fx.js",
                "sensory-data.js",
                "sensory-map.js",
                "sensory-anatomy.js",
                "sensory-layers.js",
                "sensory-insets.js",
                "sensory-guide.js",
                "sensory-lab.js",
                "sensory-ecosystem.js",
            ),
        )
        + navigation("/sensory/")
        + body
        + footer(1, CANONICAL_URL)
    )
    html = strip_line_indentation(html)
    validate_rendered_html(html)
    return html


def strip_line_indentation(html: str) -> str:
    """Drop the leading spaces the shared page shell indents its lines with.

    A newline already separates the lines, so the spaces after it collapse into that
    one space and render nothing. That holds only where whitespace collapses, so a
    page with a preformatted element is refused rather than altered.
    """
    if re.search(r"<(?:pre|textarea)\b", html, flags=re.IGNORECASE):
        raise SensorySiteError(
            "sensory/index.html: cannot strip indentation around preformatted text"
        )
    return "\n".join(line.lstrip(" ") for line in html.split("\n"))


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
    id_set = set(parser.ids)
    for dt in DEVICE_CATALOG:
        if dt.value not in id_set:
            raise SensorySiteError(f"rendered HTML missing static device anchor #{dt.value}")
    for loop in LOOP_SPECS:
        loop_anchor = f"loop-{loop.id}"
        if loop_anchor not in id_set:
            raise SensorySiteError(f"rendered HTML missing static loop anchor #{loop_anchor}")
    lowered = html.lower()
    for phrase in STALE_OR_UNSAFE_COPY:
        if phrase in lowered:
            raise SensorySiteError(f"forbidden public copy detected in rendered HTML: {phrase!r}")


def build(site_root: Path, *, today: date | None = None) -> list[Path]:
    """Write ``docs/site/sensory/index.html`` and ``docs/site/js/sensory-data.js``."""

    snapshot = build_snapshot()
    html = render_html(snapshot)

    html_path = site_root / "sensory" / "index.html"
    js_path = site_root / "js" / "sensory-data.js"
    data_js = render_data_js(snapshot, target=js_path, today=today)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    js_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(html, encoding="utf-8")
    js_path.write_text(data_js, encoding="utf-8")
    return [html_path, js_path]


def check(site_root: Path, *, today: date | None = None) -> list[str]:
    """Report drift if committed HTML or JS files differ from the current catalogue render."""

    snapshot = build_snapshot()
    js_path = site_root / "js" / "sensory-data.js"
    expected = {
        site_root / "sensory" / "index.html": render_html(snapshot),
        js_path: render_data_js(snapshot, target=js_path, today=today),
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


def _probe_unverified_dossier(base_snapshot: Mapping[str, object]) -> None:
    """Forge a verified dossier without a QualificationRecord to prove refusal fires."""

    lab = base_snapshot["lab"]
    assert isinstance(lab, Mapping)
    dossiers = lab["qualification_dossiers"]
    assert isinstance(dossiers, Mapping)
    polar = dossiers[DeviceType.POLAR_H10.value]
    assert isinstance(polar, Mapping)
    forged_dossiers = {
        **dict(dossiers),
        DeviceType.POLAR_H10.value: {**dict(polar), "verified": True},
    }
    validate_snapshot(
        {
            **base_snapshot,
            "lab": {**dict(lab), "qualification_dossiers": forged_dossiers},
        }
    )


def _probe_excluded_neuromod_promoted(base_snapshot: Mapping[str, object]) -> None:
    """Promote an excluded TMS vendor to open_bridge to prove fail-closed refusal fires."""

    eco = base_snapshot["ecosystem"]
    assert isinstance(eco, Mapping)
    mfrs = eco["manufacturers"]
    assert isinstance(mfrs, Sequence)
    mutated = [
        (
            {**dict(entry), "access_tier": "open_bridge"}
            if isinstance(entry, Mapping) and entry.get("id") == "magventure"
            else entry
        )
        for entry in mfrs
    ]
    validate_snapshot({**base_snapshot, "ecosystem": {**dict(eco), "manufacturers": mutated}})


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
        (
            "corrupted loop choreography schema",
            "loop_choreography.schema",
            lambda: validate_snapshot(
                {**base_snapshot, "loop_choreography": {"schema": "corrupted"}}
            ),
        ),
        (
            "unverified qualification dossier claim",
            "cannot claim verified hardware qualification",
            lambda: _probe_unverified_dossier(base_snapshot),
        ),
        (
            "excluded neuromodulation promoted into supported tier",
            "excluded_boundary",
            lambda: _probe_excluded_neuromod_promoted(base_snapshot),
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
