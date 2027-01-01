# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device guide, compatibility matrix, qualification ladder, and research role
"""Build and render the Addendum 4A device guide sections for ``/sensory/``.

This module keeps the device-guide, transport-compatibility, device-to-loop,
qualification-ladder, research-role, and faceted-catalogue logic cleanly
separated from ``tools/public_sensory_site.py`` so the generator stays modular
and scales cleanly from 33 devices to hundreds with zero hand edits.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from typing import Final

from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from tools.public_sensory_content import (
    DEVICE_PRICE_CLASSES,
    EEGO_MODELS,
    EXPLORE_MODELS,
    KNIGHT_MODELS,
    MANUFACTURER_LINKS,
    PLAIN_STATUS_LABELS,
    PRICE_CLASS_LABELS,
    QUALIFICATION_RECORDS,
    SHARED_EEG_MODELS,
    STATUS_LABELS,
    SYNCHRONI_MODELS,
    TRANSPORT_LABELS,
    ManufacturerLink,
    PriceClass,
    QualificationRecord,
)
from tools.public_sensory_qualification import CLOUD_IMPORTS as CLOUD_IMPORTS

#: Confirmed public contact address for "Missing your device?" (reuses site-wide contact).
DEVICE_REQUEST_MAILTO: Final[str] = "protoscience@anulum.li"
DEVICE_REQUEST_HREF: Final[str] = (
    "mailto:protoscience@anulum.li?subject=Fluctara%20device%20request"
)
RESEARCH_INQUIRY_HREF: Final[str] = (
    "mailto:protoscience@anulum.li?subject=Fluctara%20research%20and%20qualification"
)

#: Factual, explicitly non-endorsed iOS WebBLE browser workaround note and limits.
IOS_BLE_WORKAROUND_NOTE: Final[str] = (
    "iOS note: Safari, the other standard iOS browsers, and Firefox do not implement Web "
    "Bluetooth. Third-party iOS browsers such as Bluefy or WebBLE add navigator.bluetooth "
    "themselves; they are neither endorsed nor verified by Fluctara, Fluctara has not tested "
    "its Bluetooth sensor paths (BLE heart-rate straps, Muse 2/S, OpenBCI Ganglion) in them, "
    "and their Bluetooth and background permissions are controlled by those browsers. If such "
    "a browser lacks cross-origin isolation, SharedArrayBuffer, or AudioWorklet, the app "
    "falls back from local AudioWorklet pacing to server macro pacing, and the phase-locked "
    "Tier-1 loops do not run. Fluctara's Web Serial, WebUSB, and WebHID paths need a Chromium "
    "browser (Web Serial and WebHID on desktop only); local BrainFlow and LSL require a "
    "desktop host on the same LAN."
)

#: Ordered four-rung hardware qualification ladder.
QUALIFICATION_RUNGS: Final[tuple[tuple[str, str], ...]] = (
    ("adapter_implemented", "Adapter implemented"),
    ("unit_received", "Unit received"),
    ("record_published", "Qualification record published"),
    ("hardware_qualified", "Hardware qualified"),
)

#: Plain category labels for faceted browsing.
CATEGORY_LABELS: Final[Mapping[str, str]] = {
    DeviceCategory.EEG.value: "EEG (brainwaves)",
    DeviceCategory.FNIRS.value: "fNIRS (prefrontal optics)",
    DeviceCategory.HR.value: "Heart & ECG",
    DeviceCategory.WEARABLE.value: "Wearable & recovery",
    DeviceCategory.BIOFEEDBACK.value: "Biofeedback (EDA / breath / HRV)",
    DeviceCategory.HAPTIC.value: "Haptic actuation",
    DeviceCategory.METABOLIC.value: "Metabolic (CGM)",
}

#: Platform support tags mapped from canonical transports (MDN compat, checked 2026-12-03).
TRANSPORT_PLATFORMS: Final[Mapping[str, tuple[str, ...]]] = {
    DeviceTransport.WEB_BLUETOOTH.value: ("Chromium desktop", "Chrome Android"),
    DeviceTransport.WEB_SERIAL.value: ("Chromium desktop", "Firefox desktop (151+)"),
    DeviceTransport.WEB_USB.value: ("Chromium desktop", "Chrome Android"),
    DeviceTransport.BRAINFLOW_LOCAL.value: ("Local desktop host",),
    DeviceTransport.LSL_LOCAL.value: ("Local desktop host",),
    DeviceTransport.SYNTHETIC.value: ("Server test signal",),
    DeviceTransport.EMOTIV_CORTEX_LOCAL.value: ("Planned (local desktop host)",),
    DeviceTransport.CLOUD_OAUTH.value: ("Planned (cloud OAuth)",),
    DeviceTransport.VENDOR_SDK.value: ("Planned (vendor SDK)",),
    DeviceTransport.COMPANION_APP.value: ("Planned (native mobile app)",),
    DeviceTransport.NONE.value: ("No published protocol",),
}

#: Browser and host matrix rows shown BEFORE recommendations.
_COMPAT_SPECS: Final[tuple[tuple[str, str, str, str, str, str, str], ...]] = (
    (
        DeviceTransport.WEB_BLUETOOTH.value,
        "Web Bluetooth",
        "Yes",
        "Yes",
        "No",
        "No",
        "BLE straps, Muse 2/S, Ganglion",
    ),
    (
        DeviceTransport.WEB_SERIAL.value,
        "Web Serial",
        "Yes",
        "No",
        "No",
        "Desktop 151+",
        "OpenBCI Cyton/Daisy USB dongle",
    ),
    (
        DeviceTransport.WEB_USB.value,
        "WebUSB",
        "Yes",
        "Yes",
        "No",
        "No",
        "OpenBCI FTDI/CP2102 serial bridge",
    ),
    (
        "web_hid",
        "WebHID",
        "Yes",
        "No",
        "No",
        "No",
        "Runtime tactile & controller haptics",
    ),
    (
        DeviceTransport.BRAINFLOW_LOCAL.value,
        "Local BrainFlow",
        "Via local host",
        "No",
        "Via local host",
        "Via local host",
        "OpenBCI, Muse, Crown, Shimmer3 GSR+ (EDA)",
    ),
    (
        DeviceTransport.LSL_LOCAL.value,
        "Local LSL",
        "Via local host",
        "No",
        "Via local host",
        "Via local host",
        "Any LAN Lab Streaming Layer outlet",
    ),
)


@dataclass(frozen=True)
class GoalSpec:
    """Customer-facing entry goal for the 'Which device do I need?' selector."""

    id: str
    title: str
    summary: str
    categories: tuple[DeviceCategory, ...]
    explicit_devices: tuple[DeviceType, ...] = ()
    excluded_devices: tuple[DeviceType, ...] = ()


GOAL_SPECS: Final[tuple[GoalSpec, ...]] = (
    GoalSpec(
        id="hrv-breath",
        title="Heart & breathing (HRV)",
        summary=(
            "Beat-to-beat cardiac intervals and breath-paced HRV resonance loops "
            "(0.1 Hz RSA and Server Macro)."
        ),
        categories=(DeviceCategory.HR, DeviceCategory.WEARABLE),
        explicit_devices=(DeviceType.HEARTMATH, DeviceType.SPIRE, DeviceType.LIEF),
        excluded_devices=(*CLOUD_IMPORTS, DeviceType.TERRA_UNIFIED),
    ),
    GoalSpec(
        id="eeg-home",
        title="EEG at home",
        summary=(
            "Consumer headbands and compact dry-electrode headsets for home "
            "neurofeedback and sleep/relaxation loops."
        ),
        categories=(DeviceCategory.FNIRS,),
        explicit_devices=(
            DeviceType.MUSE_2,
            DeviceType.MUSE_S,
            DeviceType.MUSE_2016,
            DeviceType.MUSE_2016_BLED,
            DeviceType.MUSE_S_BLED,
            DeviceType.MUSE_2_BLED,
            DeviceType.ENOPHONE,
            DeviceType.BRAINBIT,
            DeviceType.BRAINBIT_BLED,
            DeviceType.NEUROSITY_CROWN,
            DeviceType.OPENBCI_GANGLION,
            DeviceType.OPENBCI_GANGLION_NATIVE,
            DeviceType.EMOTIV_INSIGHT,
            DeviceType.FOCUSCALM,
        ),
    ),
    GoalSpec(
        id="eeg-research",
        title="Research EEG & labs",
        summary=(
            "Multi-channel EEG boards and open Lab Streaming Layer (LSL) pipelines "
            "compatible with BIDS-EEG v1.9.0 export."
        ),
        categories=(),
        explicit_devices=(
            DeviceType.CALLIBRI_EEG,
            *EXPLORE_MODELS,
            *KNIGHT_MODELS,
            DeviceType.FREEEEG32,
            DeviceType.FREEEEG128,
            DeviceType.IRONBCI_32,
            *EEGO_MODELS,
            *SYNCHRONI_MODELS,
            DeviceType.PIEEG,
            DeviceType.OPENBCI_CYTON,
            DeviceType.OPENBCI_CYTON_DAISY,
            DeviceType.LSL_STREAM,
            DeviceType.EMOTIV_EPOC_X,
        ),
    ),
    GoalSpec(
        id="skin-temp-eda",
        title="Skin, temperature & EDA",
        summary=(
            "Electrodermal arousal (EDA/GSR), peripheral skin temperature, optical PPG, "
            "and slow metabolic context."
        ),
        categories=(DeviceCategory.METABOLIC,),
        explicit_devices=(
            DeviceType.SHIMMER3_GSR_PLUS,
            DeviceType.EMOTIBIT,
            DeviceType.EIGHTSLEEP,
        ),
    ),
    GoalSpec(
        id="somatic-haptics",
        title="Somatic & haptics",
        summary=(
            "Dedicated tactile wearables (none integrated yet; audio-coupled tactile "
            "channels and WebHID work in the session runtime)."
        ),
        categories=(DeviceCategory.HAPTIC,),
    ),
)


def resolve_qualification(
    info: DeviceInfo,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, object]:
    """Resolve one device's position on the data-driven four-rung qualification ladder."""
    if info.integration is IntegrationStatus.SIMULATED:
        return {
            "rung": 0,
            "total_rungs": 4,
            "stage_id": "simulated",
            "label": "Simulated test signal (not physical hardware)",
            "unit_received_date": None,
            "record_url": None,
        }
    if info.integration is not IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
        return {
            "rung": 0,
            "total_rungs": 4,
            "stage_id": "not_integrated",
            "label": (
                "0/4 · Live connection disabled"
                if info.device_type is DeviceType.EMOTIBIT
                else "0/4 · Not integrated yet"
            ),
            "unit_received_date": None,
            "record_url": None,
        }
    rec = records.get(info.device_type)
    # A hardware receipt can document possession. Signal captures cannot qualify a cloud import.
    url = rec.published_url if rec is not None and info.device_type not in CLOUD_IMPORTS else None
    if rec is not None and rec.qualifies(info):
        rung = 4
    elif url:
        rung = 3
    elif rec is not None and rec.receipt_date:
        rung = 2
    else:
        rung = 1
    stage_id, stage_label = QUALIFICATION_RUNGS[rung - 1]
    return {
        "rung": rung,
        "total_rungs": 4,
        "stage_id": stage_id,
        "label": f"{rung}/4 · {stage_label}",
        "unit_received_date": rec.receipt_date if rec is not None else None,
        "record_url": url,
    }


def _goal_ids_for_device(info: DeviceInfo) -> list[str]:
    """Return every entry-goal identifier matching ``info`` (synthetic excluded)."""
    if info.integration is IntegrationStatus.SIMULATED:
        return []
    matched: list[str] = []
    for goal in GOAL_SPECS:
        if info.device_type in goal.excluded_devices:
            continue
        if info.device_type in goal.explicit_devices or info.category in goal.categories:
            matched.append(goal.id)
    return matched


def build_compatibility_rows(
    catalog: Mapping[DeviceType, DeviceInfo],
) -> list[dict[str, object]]:
    """Build transport-and-platform compatibility rows with live catalogue counts."""
    counts: dict[str, int] = {}
    implemented_counts: dict[str, int] = {}
    for info in catalog.values():
        seen_t: set[str] = set()
        seen_impl: set[str] = set()
        for path in info.paths:
            key = path.transport.value
            seen_t.add(key)
            if path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
                seen_impl.add(key)
        for key in seen_t:
            counts[key] = counts.get(key, 0) + 1
        for key in seen_impl:
            implemented_counts[key] = implemented_counts.get(key, 0) + 1

    rows: list[dict[str, object]] = []
    for key, label, chr_d, chr_a, safari, ff, devices_note in _COMPAT_SPECS:
        rows.append(
            {
                "transport": key,
                "label": label,
                "chromium_desktop": chr_d,
                "chrome_android": chr_a,
                "safari_ios": safari,
                "firefox": ff,
                "catalog_devices": counts.get(key, 0),
                "implemented_devices": implemented_counts.get(key, 0),
                "note": devices_note,
            }
        )
    return rows


def device_platforms(info: DeviceInfo) -> list[str]:
    """Use the device's actual host when the transport label is too broad."""
    if info.device_type is DeviceType.EMOTIBIT:
        return ["Local desktop host (live connection disabled)"]
    if info.device_type in {DeviceType.POLAR_H10, DeviceType.POLAR_VERITY}:
        return [
            *TRANSPORT_PLATFORMS[DeviceTransport.WEB_BLUETOOTH.value],
            "Polar AccessLink (saved records only)",
        ]
    if info.device_type in CLOUD_IMPORTS:
        return [f"{CLOUD_IMPORTS[info.device_type]} (cloud import)"]
    if info.device_type in {DeviceType.MOVESENSE_HR2, DeviceType.MOVESENSE_FLASH}:
        return ["Web Bluetooth (planned)"]
    if info.device_type in {DeviceType.GFORCE_PRO, DeviceType.GFORCE_DUAL}:
        return ["Windows (planned)"]
    if info.device_type in SYNCHRONI_MODELS:
        return ["Local desktop host (file replay only)"]
    if info.device_type in EEGO_MODELS:
        return ["Windows (planned)", "Linux (planned)"]
    if info.device_type is DeviceType.PIEEG:
        return ["Raspberry Pi (planned)"]
    return list(
        dict.fromkeys(
            platform
            for path in info.paths
            for platform in TRANSPORT_PLATFORMS[path.transport.value]
        )
    )


def loop_source_sites(dt: DeviceType, sites: Sequence[str]) -> list[str]:
    """Exclude cloud imports, raw voltage and optional channels from live loops."""
    if dt in SHARED_EEG_MODELS:
        return [site for site in sites if site == "scalp-eeg"]
    if dt in {
        *EEGO_MODELS,
        *SYNCHRONI_MODELS,
        DeviceType.CALLIBRI_ECG,
        DeviceType.EMOTIBIT,
        DeviceType.MOVESENSE_HR2,
        DeviceType.MOVESENSE_FLASH,
        *CLOUD_IMPORTS,
        DeviceType.PIEEG,
        DeviceType.GFORCE_PRO,
        DeviceType.GFORCE_DUAL,
    }:
        return []
    return list(sites)


def _device_loops(
    site_ids: Sequence[str],
    loops: Sequence[Mapping[str, object]],
) -> list[dict[str, str]]:
    """Return closed loops enabled by any body site belonging to one device."""
    site_set = set(site_ids)
    matched: list[dict[str, str]] = []
    for loop in loops:
        lid = str(loop["id"])
        role = ""
        if str(loop.get("from", "")) in site_set or str(loop.get("secondary_from", "")) in site_set:
            role = "Measures input"
        elif str(loop.get("to", "")) in site_set or str(loop.get("secondary_to", "")) in site_set:
            role = "Acts output"
        if role:
            matched.append(
                {
                    "id": lid,
                    "anchor_id": f"loop-{lid}",
                    "name": str(loop["name"]),
                    "role": role,
                    "requirement": str(loop["gate"]),
                }
            )
    return matched


def build_device_directory(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> list[dict[str, object]]:
    """Build one faceted, deep-linkable directory entry per catalogued ``DeviceType``."""
    sites_by_device: dict[str, list[tuple[bool, str, str, Mapping[str, object]]]] = {}
    for iface in interfaces:
        site_id = str(iface["id"])
        site_name = str(iface["site"])
        devices = iface["devices"]
        assert isinstance(devices, Sequence)
        for dev in devices:
            assert isinstance(dev, Mapping)
            if dev.get("source") != "catalog":
                continue
            dt_val = str(dev["device_type"])
            is_secondary = bool(dev.get("secondary_modality"))
            assert str(dev["public_status"]) in ("works_today", "simulated", "planned")
            sites_by_device.setdefault(dt_val, []).append((is_secondary, site_id, site_name, dev))

    entries: list[dict[str, object]] = []
    for dt, info in catalog.items():
        dt_val = dt.value
        sites = sites_by_device.get(dt_val)
        if not sites:
            continue
        # Keep the app's anatomical order among peers, with secondary modalities last.
        sites.sort(key=lambda site: site[0])
        site_ids = [site[1] for site in sites]
        site_names = [site[2] for site in sites]
        primary = sites[0][3]
        detail = str(primary["detail"])
        tech_detail = str(primary["technical_detail"])
        pub_status = str(primary["public_status"])
        transports = [path.transport.value for path in info.paths]
        transport_labels = [TRANSPORT_LABELS[t] for t in transports]
        platforms = device_platforms(info)
        link = links.get(dt)
        if link is not None:
            mfr_name = link.manufacturer
        elif info.integration is IntegrationStatus.SIMULATED:
            mfr_name = "Synthetic (test signal)"
        else:
            mfr_name = "Open protocol (vendor-neutral)"
        price_class: PriceClass = DEVICE_PRICE_CLASSES.get(dt, "software")
        entry: dict[str, object] = {
            "device_type": dt_val,
            "anchor_id": dt_val,
            "display_name": info.display_name,
            "category": info.category.value,
            "modality_label": {
                DeviceType.CALLIBRI_EMG: "Surface EMG",
                DeviceType.GFORCE_PRO: "Surface EMG",
                DeviceType.GFORCE_DUAL: "Surface EMG",
                DeviceType.CALLIBRI_ECG: "ECG voltage",
            }.get(dt, CATEGORY_LABELS[info.category.value]),
            "site_ids": site_ids,
            "body_sites": site_names,
            "primary_site_id": site_ids[0],
            "manufacturer_name": mfr_name,
            "public_status": pub_status,
            "integration": info.integration.value,
            "status_plain": PLAIN_STATUS_LABELS[info.integration.value],
            "transports": transports,
            "transport_labels": transport_labels,
            "platforms": platforms,
            "price_class": price_class,
            "price_label": PRICE_CLASS_LABELS[price_class],
            "goals": _goal_ids_for_device(info),
            "loops": _device_loops(loop_source_sites(dt, site_ids), loops),
            "qualification": resolve_qualification(info, records),
            "detail": detail,
            "technical_detail": tech_detail,
        }
        if link is not None:
            entry["manufacturer"] = link.to_dict()
        entries.append(entry)
    return entries


def build_goals_payload(
    directory: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    """Build goal-selector recommendations (implemented adapters only) and planned lists."""
    goals_out: list[dict[str, object]] = []
    for goal in GOAL_SPECS:
        recommended: list[str] = []
        planned: list[str] = []
        for item in directory:
            item_goals = item["goals"]
            assert isinstance(item_goals, Sequence)
            if goal.id not in item_goals:
                continue
            dt_val = str(item["device_type"])
            if item["public_status"] == "works_today":
                recommended.append(dt_val)
            elif item["public_status"] == "planned":
                planned.append(dt_val)
        goals_out.append(
            {
                "id": goal.id,
                "title": goal.title,
                "summary": goal.summary,
                "recommended": recommended,
                "planned": planned,
            }
        )
    return goals_out


def build_guide_payload(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, object]:
    """Assemble the complete Addendum 4A device-guide data structure."""
    directory = build_device_directory(catalog, interfaces, loops, links, records)
    return {
        "compatibility": build_compatibility_rows(catalog),
        "ios_ble_workaround_note": IOS_BLE_WORKAROUND_NOTE,
        "goals": build_goals_payload(directory),
        "qualification_rungs": [
            {"id": rid, "label": rlabel} for rid, rlabel in QUALIFICATION_RUNGS
        ],
        "device_directory": directory,
        "missing_device_mailto": DEVICE_REQUEST_HREF,
        "research_mailto": RESEARCH_INQUIRY_HREF,
    }


def _validated_directory(
    guide: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord],
) -> dict[str, Mapping[str, object]]:
    """Index each device once and bind its displayed ladder to the underlying record."""
    raw_dir = guide.get("device_directory")
    if not isinstance(raw_dir, Sequence) or isinstance(raw_dir, str):
        raise ValueError("guide.device_directory must be a sequence")
    by_dt: dict[str, Mapping[str, object]] = {}
    for entry in raw_dir:
        if not isinstance(entry, Mapping):
            raise ValueError("every guide.device_directory entry must be a mapping")
        by_dt[str(entry.get("device_type", ""))] = entry
    expected_keys = {dt.value for dt in catalog}
    if len(raw_dir) != len(expected_keys) or set(by_dt) != expected_keys:
        raise ValueError("guide.device_directory does not match DEVICE_CATALOG exactly")

    for dt, info in catalog.items():
        qualification = by_dt[dt.value].get("qualification")
        if (
            not isinstance(qualification, Mapping)
            or type(qualification.get("rung")) is not int
            or qualification != resolve_qualification(info, records)
        ):
            raise ValueError(f"guide qualification for {dt.value!r} must match its evidence")
    return by_dt


def validate_guide_payload(
    guide: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
    *,
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> None:
    """Refuse unsupported recommendations, qualification claims and catalogue drift."""
    by_dt = _validated_directory(guide, catalog, records)
    raw_goals = guide.get("goals")
    if not isinstance(raw_goals, Sequence) or isinstance(raw_goals, str) or not raw_goals:
        raise ValueError("guide.goals must be a non-empty sequence")
    for goal in raw_goals:
        if not isinstance(goal, Mapping):
            raise ValueError("every guide.goals entry must be a mapping")
        recs = goal.get("recommended")
        if not isinstance(recs, Sequence) or isinstance(recs, str):
            raise ValueError(f"goal {goal.get('id')!r}: recommended must be a sequence")
        for dt_val in recs:
            dev = by_dt.get(str(dt_val))
            if dev is None or dev.get("public_status") != "works_today":
                raise ValueError(
                    f"goal {goal.get('id')!r}: only works_today devices may be recommended "
                    f"(got {dt_val!r})"
                )

    mailto = str(guide.get("missing_device_mailto", ""))
    if not mailto.startswith(f"mailto:{DEVICE_REQUEST_MAILTO}") or "\n" in mailto or "\r" in mailto:
        raise ValueError("guide.missing_device_mailto must use the confirmed mailto address")

    ios_note = guide.get("ios_ble_workaround_note")
    if not isinstance(ios_note, str) or "neither endorsed nor verified by Fluctara" not in ios_note:
        raise ValueError(
            "guide.ios_ble_workaround_note must state explicit non-endorsement by Fluctara"
        )


def render_static_loop_buttons(loops: Sequence[Mapping[str, object]]) -> str:
    """Render static ``#loop-<id>`` anchor buttons inside ``#loop-list``."""
    parts: list[str] = []
    for loop in loops:
        lid = escape(str(loop["id"]), quote=True)
        name = escape(str(loop["name"]), quote=False)
        badge = escape(str(loop["badge"]), quote=False)
        parts.append(
            f'<button type="button" class="loop-btn" id="loop-{lid}" '
            f'data-loop-id="{lid}" aria-pressed="false">'
            f'<span class="loop-btn-title">{name}</span>'
            f'<span class="loop-btn-sub">{badge}</span></button>'
        )
    return "".join(parts)


def render_compatibility_and_goals_html(guide: Mapping[str, object]) -> str:
    """Render browser compatibility matrix FIRST, followed by 'Which device do I need?'."""
    compat = guide["compatibility"]
    goals = guide["goals"]
    assert isinstance(compat, Sequence) and isinstance(goals, Sequence)

    rows_html: list[str] = []
    for row in compat:
        assert isinstance(row, Mapping)
        impl = int(str(row["implemented_devices"]))
        total = int(str(row["catalog_devices"]))
        cnt = f"{impl}/{total}" if total else "Runtime"
        rows_html.append(
            "<tr>"
            f'<th scope="row">{escape(str(row["label"]), quote=False)}</th>'
            f"<td>{escape(str(row['chromium_desktop']), quote=False)}</td>"
            f"<td>{escape(str(row['chrome_android']), quote=False)}</td>"
            f"<td>{escape(str(row['safari_ios']), quote=False)}</td>"
            f"<td>{escape(str(row['firefox']), quote=False)}</td>"
            f"<td>{escape(cnt, quote=False)} · {escape(str(row['note']), quote=False)}</td>"
            "</tr>"
        )

    goal_btns: list[str] = []
    for idx, goal in enumerate(goals):
        assert isinstance(goal, Mapping)
        gid = escape(str(goal["id"]), quote=True)
        title = escape(str(goal["title"]), quote=False)
        pressed = "true" if idx == 0 else "false"
        goal_btns.append(
            f'<button type="button" class="seg-btn goal-btn" data-goal="{gid}" '
            f'aria-pressed="{pressed}">{title}</button>'
        )

    lines = (
        '<section class="guide-band" id="compatibility" aria-labelledby="compat-heading">'
        '<h2 id="compat-heading">Browser &amp; platform compatibility (check before buying)</h2>'
        '<p class="guide-lede">Web Bluetooth, Web Serial, WebUSB, and WebHID do not run in Safari'
        " or iOS WebKit. Local BrainFlow and LSL require a desktop host on the same LAN.</p>"
        '<div class="table-wrap" tabindex="0" role="group" aria-labelledby="compat-heading">'
        '<table class="sensory-table compat-table">'
        '<caption class="sr-only">Browser and platform transport compatibility</caption>'
        '<thead><tr><th scope="col">Transport</th><th scope="col">Chromium</th>'
        '<th scope="col">Android</th><th scope="col">Safari/iOS</th>'
        '<th scope="col">Firefox</th><th scope="col">Catalogue &amp; use</th>'
        f"</tr></thead><tbody>{''.join(rows_html)}</tbody></table></div></section>",
        '<section class="guide-band" id="device-guide" aria-labelledby="goal-heading">'
        '<h2 id="goal-heading">Which device do I need?</h2>'
        '<p class="guide-lede">Choose a goal to see available adapters and planned devices.</p>'
        '<div class="goal-tabs" id="goal-tabs" role="group" aria-label="Sensing goal">'
        f"{''.join(goal_btns)}</div>"
        '<div class="goal-results" id="goal-results" aria-live="polite">'
        '<p class="dir-empty">Enable JavaScript for interactive goal filters, or inspect '
        '<a href="/sensory/devices/">the complete inventory</a>.</p></div></section>',
    )
    return "\n".join(lines)


def render_catalogue_controls_and_research_html(guide: Mapping[str, object]) -> str:
    """Render search + 7 facets, qualification ladder key, 'For researchers', and CTA."""
    directory = guide["device_directory"]
    assert isinstance(directory, Sequence)
    total_devices = len(directory)
    advanced = any(
        item["qualification"]["rung"] > 1 for item in directory if isinstance(item, Mapping)
    )
    ladder_note = (
        "Implemented adapters start at rung 1. Each device shows the evidence available for it."
        if advanced
        else (
            "Every implemented adapter sits at rung 1 today; published qualification records "
            "advance the ladder automatically."
        )
    )
    ladder_items = "".join(
        f'<li class="rung-key"><span>{idx}</span> {escape(label, quote=False)}</li>'
        for idx, (_, label) in enumerate(QUALIFICATION_RUNGS, start=1)
    )
    mailto_req = escape(str(guide["missing_device_mailto"]), quote=True)
    mailto_res = escape(str(guide["research_mailto"]), quote=True)

    lines = (
        '<section class="guide-band" id="device-directory" aria-labelledby="dir-heading">',
        '<div class="table-section-head"><h2 id="dir-heading">Device Guide &amp; Qualification'
        " Ladder</h2>"
        f'<span class="count-status" id="dir-count" aria-live="polite">'
        f"Showing {total_devices} of {total_devices} catalogued devices</span></div>",
        f'<ol class="ladder-key" aria-label="Qualification ladder">{ladder_items}</ol>',
        f'<p class="guide-lede">{ladder_note}</p>',
        '<div class="facet-bar" id="catalogue-controls">',
        '<label class="facet-search-wrap" for="guide-search"><span class="sr-only">Search'
        '</span><input type="search" id="guide-search" class="facet-search" '
        'placeholder="Search device, manufacturer, modality, or loop…"></label>',
        '<div class="facet-grid">',
        '<label class="ff"><span>Modality</span><select id="facet-modality">'
        '<option value="all">All</option></select></label>',
        '<label class="ff"><span>Body site</span><select id="facet-site">'
        '<option value="all">All</option></select></label>',
        '<label class="ff"><span>Manufacturer</span><select id="facet-manufacturer">'
        '<option value="all">All</option></select></label>',
        '<label class="ff"><span>Transport</span><select id="facet-transport">'
        '<option value="all">All</option></select></label>',
        '<label class="ff"><span>Platform</span><select id="facet-platform">'
        '<option value="all">All</option></select></label>',
        '<label class="ff"><span>Status</span><select id="facet-status">'
        '<option value="all">All</option><option value="works_today">'
        f"{STATUS_LABELS['works_today']['label']}</option>"
        '<option value="simulated">Simulated</option><option value="planned">Planned</option>'
        "</select></label>",
        '<label class="ff"><span>Price</span><select id="facet-price">'
        '<option value="all">All</option></select></label>',
        '<button type="button" class="mini-btn facet-reset" id="facet-reset">Reset</button>',
        "</div></div>",
        '<div class="device-cards" id="device-cards" aria-live="polite"></div>',
        '<div class="dir-pager" id="dir-pager" hidden>'
        '<button type="button" class="mini-btn" id="dir-more-btn">Show more</button></div>',
        "</section>",
        '<section class="guide-band research-band" id="for-researchers"'
        ' aria-labelledby="res-heading">'
        '<h2 id="res-heading">For researchers &amp; manufacturers</h2>'
        '<p class="guide-lede">Open exports and signed hardware records — no medical claims.</p>'
        '<div class="research-grid">'
        '<article class="res-card"><h3>BIDS-EEG v1.9.0</h3>'
        "<p>BrainVision 1.0 export, HMAC-SHA256 pseudonymisation, fail-closed "
        "<code>bids-validator</code>, and <code>derivatives/fluctara-telemetry/</code>.</p>"
        "</article>"
        '<article class="res-card"><h3>LSL in &amp; out</h3>'
        "<p>Clock-corrected LAN LSL inlets plus <code>FluctaraStimulus</code> and "
        "<code>FluctaraMetrics</code> outlets.</p></article>"
        '<article class="res-card"><h3>Qualification records</h3>'
        "<p>Devices advance on the 4-rung ladder only when signed timing and integrity records "
        "are published.</p></article>"
        '<article class="res-card"><h3>Labs &amp; makers</h3>'
        "<p>Co-validate protocols or lend evaluation hardware.</p>"
        f'<p><a class="cta-link" href="{mailto_res}">Contact research</a></p></article></div>'
        '<div class="missing-cta" id="missing-device">'
        "<div><h3>Missing your device?</h3>"
        "<p>Tell us which sensor or actuator you use to help prioritise integrations.</p></div>"
        f'<a class="cta-btn" href="{mailto_req}">Request a device via email</a>'
        "</div></section>",
    )
    return "\n".join(lines)
