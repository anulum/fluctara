# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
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
    DeviceTransport,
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
from tools.public_sensory.inventory import (
    Inventory,
    page_header,
    render_inventory,
    render_references,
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
from tools.public_sensory_content import BOUNDARY_TEXT as BOUNDARY_TEXT
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    LIVE_SCENARIOS,
    LOOP_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    OPENBCI_MODELS,
    PAGE_DESCRIPTION,
    PAGE_TITLE,
    PLAIN_STATUS_LABELS,
    QUALIFICATION_RECORDS,
    STATUS_LABELS,
    TRANSPORT_LABELS,
    BodyView,
    InterfaceSpec,
    LoopSpec,
    ManufacturerLink,
    MarkerPlacement,
    PublicStatus,
    QualificationRecord,
    hardware_boundary_text,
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
        ("works_today", "✓", "with adapters · hardware unverified"),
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


def _interface_positions(
    spec: InterfaceSpec,
    figure_overrides: Mapping[str, Mapping[FigureVariantId, Mapping[BodyView, MarkerPlacement]]],
) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, dict[str, object]]]]:
    """Choose the neutral placement for legacy readers and retain every figure."""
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
    return positions, pos_by_figure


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

    for device_type in spec.catalog_devices:
        if device_type not in catalog:
            raise SensorySiteError(f"{spec.id}: unknown DeviceType {device_type!r}")
        info = catalog[device_type]
        # Only local BrainFlow accepts per-input assignments on these boards.
        assigned_input = device_type in OPENBCI_MODELS and spec.id in {
            "eyes-gaze",
            "chest-ecg",
            "surface-emg",
        }
        if assigned_input:
            local = tuple(p for p in info.paths if p.transport is DeviceTransport.BRAINFLOW_LOCAL)
            info = replace(info, paths=local)
        public_status = project_integration_status(info.integration)
        catalog_statuses.append(public_status)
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
        if assigned_input or spec.catalog_modality_filter:
            device_payload["secondary_modality"] = True
        devices.append(device_payload)

    runtime_statuses: list[PublicStatus] = []
    for entry in spec.runtime_devices:
        runtime_statuses.append(entry.public_status)
        devices.append(entry.to_dict())

    status, catalog_status = _resolve_interface_status(
        catalog_statuses, runtime_statuses, spec.fallback_status
    )
    status_counts = _status_breakdown_counts(devices)

    positions, pos_by_figure = _interface_positions(spec, figure_overrides)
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
        "has_simulated": status_counts["simulated"] > 0,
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
    *,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, object]:
    """Build the complete ``fluctara.body-map.v1`` data snapshot from live code sources."""
    catalog_devices = {
        device_type.value: catalog_device_record(info, links)
        for device_type, info in catalog.items()
    }
    interfaces = [_project_interface(spec, catalog, links, figure_overrides) for spec in specs]
    loop_dicts = [loop.to_dict() for loop in loops]
    guide = build_guide_payload(catalog, interfaces, loop_dicts, links, records=records)
    anatomy = build_anatomy_payload(catalog)
    layers = build_layers_payload()
    insets = build_insets_payload(specs)
    ecosystem = build_ecosystem_payload(catalog=catalog, links=links)
    loop_choreography = build_loop_choreography(interfaces=specs, loops=loops)
    lab = build_lab_payload(catalog, interfaces, loop_dicts, records=records)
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
    validate_snapshot(snapshot, catalog=catalog, links=links, records=records)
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
    if parsed.hostname == "github.com" and link.url not in {
        "https://github.com/neuroidss/FreeEEG32-beta",
        "https://github.com/neuroidss/FreeEEG128-alpha",
        "https://github.com/oymotion/SynchroniSDKPython",
    }:
        raise SensorySiteError(f"{device_label}: unapproved hardware project URL")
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


def _validate_interface_devices(
    item_id: str,
    item: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
    links: Mapping[DeviceType, ManufacturerLink],
) -> set[str]:
    """Check device evidence and the displayed counts at one body site."""
    mapped_catalog_devices: set[str] = set()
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
    return mapped_catalog_devices


def _validate_interfaces_section(
    interfaces: object,
    catalog: Mapping[DeviceType, DeviceInfo],
    expected_keys: set[str],
    links: Mapping[DeviceType, ManufacturerLink],
) -> dict[str, str]:
    """Verify every interface is well-formed and all catalogued devices are mapped honestly."""
    if not isinstance(interfaces, Sequence) or isinstance(interfaces, str) or not interfaces:
        raise SensorySiteError("interfaces must be a non-empty sequence")

    mapped_catalog_devices: set[str] = set()
    directions: dict[str, str] = {}
    for item in interfaces:
        if not isinstance(item, Mapping):
            raise SensorySiteError("every interface entry must be a mapping")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in directions:
            raise SensorySiteError(f"duplicate or empty interface id: {item_id!r}")
        direction = item.get("direction")
        if direction not in ("measures", "acts"):
            raise SensorySiteError(f"{item_id}: invalid direction")
        directions[item_id] = direction
        mapped_catalog_devices.update(_validate_interface_devices(item_id, item, catalog, links))

    if mapped_catalog_devices != expected_keys:
        unmapped = sorted(expected_keys - mapped_catalog_devices)
        raise SensorySiteError(f"unmapped DEVICE_CATALOG entries: {unmapped}")
    return directions


def _validate_route(
    loop: Mapping[str, object], spec: LoopSpec, directions: Mapping[str, str]
) -> None:
    """Bind every displayed edge to its role and the controller used for choreography."""
    roles = {"from": "measures", "secondary_from": "measures", "to": "acts", "secondary_to": "acts"}
    for key, role in roles.items():
        if key not in loop:
            continue
        site = loop[key]
        if not isinstance(site, str) or site not in directions:
            raise SensorySiteError(f"loop {spec.id!r}: unknown endpoint {site!r} for {key}")
        if directions[site] != role:
            raise SensorySiteError(f"loop {spec.id!r}: expected {role} at {site!r} for {key}")

    expected = spec.to_dict()
    for key in (*roles, "worklet_slot", "worklet_mode", "routing_tier", "max_latency_ms"):
        # A missing property is distinct from null. A JSON boolean is never a slot number.
        if (
            (key in loop) != (key in expected)
            or type(loop.get(key)) is not type(expected.get(key))
            or loop.get(key) != expected.get(key)
        ):
            raise SensorySiteError(f"loop {spec.id!r}: routing field {key} differs from LOOP_SPECS")


def _validate_feedback(loops: object, directions: Mapping[str, str]) -> None:
    """Require one complete route per published loop, independent of list order."""
    expected = {spec.id: spec for spec in LOOP_SPECS}
    if not isinstance(loops, Sequence) or isinstance(loops, str) or len(loops) != len(expected):
        raise SensorySiteError(f"expected exactly {len(expected)} closed-loop pathways")
    routes: dict[str, Mapping[str, object]] = {}
    for loop in loops:
        if not isinstance(loop, Mapping):
            raise SensorySiteError("every loop entry must be a mapping")
        loop_id = loop.get("id")
        if not isinstance(loop_id, str) or loop_id not in expected or loop_id in routes:
            raise SensorySiteError(f"duplicate or unknown loop id: {loop_id!r}")
        routes[loop_id] = loop
    for loop_id, route in routes.items():
        _validate_route(route, expected[loop_id], directions)


def _section(snapshot: Mapping[str, object], name: str) -> Mapping[str, object]:
    """Require an object before handing a section to its own validator."""
    section = snapshot.get(name)
    if not isinstance(section, Mapping):
        raise SensorySiteError(f"{name} must be a mapping")
    return section


def validate_snapshot(
    snapshot: Mapping[str, object],
    *,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> None:
    """Refuse a snapshot that drops a device, inflates a status, or alters vendor links."""
    if snapshot.get("schema") != SCHEMA_VERSION:
        raise SensorySiteError(f"schema must equal {SCHEMA_VERSION!r}")
    if snapshot.get("manufacturer_disclaimer") != MANUFACTURER_DISCLAIMER:
        raise SensorySiteError("manufacturer_disclaimer must match MANUFACTURER_DISCLAIMER")

    _validate_manufacturer_link_table(catalog, links)

    vocab = _section(snapshot, "visual_vocabulary")
    figure_names = vocab.get("figure_names")
    if not isinstance(figure_names, Sequence) or tuple(figure_names) != FIGURE_NAMES:
        raise SensorySiteError("visual_vocabulary.figure_names must match FIGURE_NAMES verbatim")
    if vocab.get("max_brightness") != MAXIMUM_VISUAL_BRIGHTNESS:
        raise SensorySiteError(
            "visual_vocabulary.max_brightness must match MAXIMUM_VISUAL_BRIGHTNESS"
        )

    expected_keys = _validate_catalog_section(snapshot.get("catalog_devices"), catalog, links)
    directions = _validate_interfaces_section(
        snapshot.get("interfaces"), catalog, expected_keys, links
    )

    _validate_feedback(snapshot.get("loops"), directions)

    try:
        validate_guide_payload(_section(snapshot, "guide"), catalog, records=records)
        validate_anatomy_payload(_section(snapshot, "anatomy"), catalog)
        validate_layers_payload(_section(snapshot, "layers"))
        validate_insets_payload(_section(snapshot, "insets"))
        validate_ecosystem_payload(_section(snapshot, "ecosystem"), catalog=catalog, links=links)
        validate_loop_choreography(_section(snapshot, "loop_choreography"), loops=LOOP_SPECS)
        validate_lab_payload(_section(snapshot, "lab"), catalog=catalog, records=records)
    except ValueError as error:
        raise SensorySiteError(str(error)) from error

    lowered_dump = json.dumps(snapshot, ensure_ascii=False).lower()
    for phrase in STALE_OR_UNSAFE_COPY:
        if phrase in lowered_dump:
            raise SensorySiteError(f"forbidden public copy detected in snapshot: {phrase!r}")


def render_data_js(
    snapshot: Mapping[str, object],
    *,
    target: Path | None = None,
    today: date | None = None,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> str:
    """Serialise the validated body-map snapshot as a strict-CSP static JS file."""
    validate_snapshot(snapshot, records=records)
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


def _esc_attr(value: str) -> str:
    """Escape a double-quoted HTML attribute value without inflating apostrophes."""
    return escape(value, quote=True).replace("&#x27;", "'")


def _render_static_table_rows(snapshot: Mapping[str, object], inventory: Inventory) -> str:
    """Link each site to its full directory even with scripts disabled."""
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    rows: list[str] = []
    for item in interfaces:
        assert isinstance(item, Mapping)
        direction = "● Measures" if item["direction"] == "measures" else "◆ Acts"
        key = str(item["id"])
        devices = item["devices"]
        assert isinstance(devices, Sequence)
        count = len(devices)
        noun = "route" if count == 1 else "routes"
        # HTML closes each cell at the next cell or row boundary, and the
        # last row at </tbody>. Keep the offline table compact as the catalogue grows.
        rows.append(
            "<tr>"
            f'<th scope="row">{escape(str(item["site"]), quote=False)}</th>'
            f"<td>{direction}"
            f"<td>{escape(str(item['modality']), quote=False)}"
            f'<td><a href="{_esc_attr(inventory.site_urls[key])}">'
            f"{count} {noun}</a>"
            f"<td>{escape(str(item['status_breakdown']), quote=False)}"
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
        "Choose a clinical figure, inspect 20 anatomical sites, explore EEG 10–20 montages, "
        "and trace all five closed-loop pathways. "
        '<a href="/human-holonomic-atlas/">Human Holonomic Atlas</a></p>',
        '<div class="honesty-strip">'
        "<span><b>Status:</b></span>"
        '<span><i class="glyph glyph-measure" aria-hidden="true">✓</i> '
        f"<b>{STATUS_LABELS['works_today']['label']}</b></span>"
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
        '<button type="button" class="seg-btn" data-status="works_today" aria-pressed="false" '
        f'title="{_esc_attr(STATUS_LABELS["works_today"]["label"])}">'
        '<span class="glyph" aria-hidden="true">✓</span> Adapter</button>'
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
        '<span class="li"><i class="lg lg-w" aria-hidden="true">✓</i> '
        f"{STATUS_LABELS['works_today']['label']}</span>"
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
        '<h2 id="table-heading">Sensory interfaces by body site</h2>',
        '<span class="count-status" id="visible-count" aria-live="polite">'
        f"Showing {total_interfaces} of {total_interfaces} interfaces</span>",
        "</div>",
        '<p><a href="/sensory/devices/">Browse the complete device inventory</a></p>',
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
    boundary_text: str | None = None,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
    inventory: Inventory | None = None,
    target: Path | None = None,
    today: date | None = None,
) -> str:
    """Render ``docs/site/sensory/index.html`` through the shared public site shell."""
    if boundary_text is None:
        boundary_text = hardware_boundary_text(records)
    if not boundary_text.strip() or "not a medical device" not in boundary_text.lower():
        raise SensorySiteError("boundary_text must state the non-medical limit explicitly")
    validate_snapshot(snapshot, records=records)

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
    inventory = inventory or render_inventory(snapshot, HTML_BYTE_BUDGET)
    table_rows = _render_static_table_rows(snapshot, inventory)
    dir_and_research = render_catalogue_controls_and_research_html(guide)

    body = "\n".join(
        (
            "",
            '<main id="main-content" class="sensory-main">',
            '<div class="container sensory-wide">',
            _render_header_and_controls(crumbs),
            inventory.legacy_links,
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
    # Compact only the map controls. The shared navigation and footer must
    # match the other pages, including quotes around attribute values.
    body = re.sub(
        r' (type|aria-pressed|aria-hidden)="(button|true|false)"',
        r" \1=\2",
        body,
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
    compact = strip_line_indentation(html)
    html = dated_output(target, today, lambda year: page_header(year, "Sensory body map") + compact)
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


def _generated_files(
    site_root: Path, today: date | None, records: Mapping[DeviceType, QualificationRecord]
) -> dict[str, str]:
    """Render the overview, data script and directory from one snapshot."""
    snapshot = build_snapshot(records=records)
    inventory = render_inventory(snapshot, HTML_BYTE_BUDGET, site_root=site_root, today=today)
    script = "js/sensory-data.js"
    return {
        "sensory/index.html": render_html(
            snapshot,
            inventory=inventory,
            records=records,
            target=site_root / "sensory/index.html",
            today=today,
        ),
        script: render_data_js(snapshot, target=site_root / script, today=today, records=records),
        **inventory.pages,
        **render_references(HTML_BYTE_BUDGET, site_root=site_root, today=today),
    }


def build(
    site_root: Path,
    *,
    today: date | None = None,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> list[Path]:
    """Write the body map, inventory and shared catalogue snapshot."""
    written = []
    for relative, content in _generated_files(site_root, today, records).items():
        path = site_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        written.append(path)
    return written


def check(
    site_root: Path,
    *,
    today: date | None = None,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> list[str]:
    """Report missing, altered and obsolete inventory pages."""
    expected = _generated_files(site_root, today, records)
    drift: list[str] = []
    for rel, content in expected.items():
        path = site_root / rel
        if not path.is_file():
            drift.append(f"{rel}: generated file is missing")
        elif path.read_bytes() != content.encode("utf-8"):
            drift.append(f"{rel}: committed file differs from current catalogue render")
    for page in sorted((site_root / "sensory/devices").rglob("*.html")):
        rel = page.relative_to(site_root).as_posix()
        if rel not in expected:
            drift.append(f"{rel}: obsolete inventory page")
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
                        spec,
                        catalog_devices=tuple(
                            dt for dt in spec.catalog_devices if dt is not DeviceType.OPENBCI_CYTON
                        ),
                    )
                    for spec in INTERFACE_SPECS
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
