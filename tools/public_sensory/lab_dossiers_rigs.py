# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification dossiers, rig builder, and somatic/safety payload builders
"""Build bench qualification dossiers, multi-sensor rig manifests, and safety bounds."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.contracts.measure_qualification import MEASURE_QUALIFICATION_SCHEMA_V1
from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from tools.public_sensory.lab_catalog import (
    BENCH_GATES_BY_CATEGORY,
    MECHANORECEPTORS,
    RIG_CATALOG_DEVICES,
    RIG_PRESETS,
    RIG_SELECTION_LIMIT,
    RUNTIME_RIG_COMPONENTS,
    SAFETY_BOUNDARIES,
)
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    QUALIFICATION_RECORDS,
    SHARED_EEG_MODELS,
    TRANSPORT_LABELS,
    QualificationRecord,
)
from tools.public_sensory_guide import (
    device_platforms,
    loop_source_sites,
    resolve_qualification,
)
from tools.public_sensory_qualification import CLOUD_IMPORTS
from tools.public_sensory_qualification import is_safe_record_url as is_safe_record_url


def build_qualification_dossiers(
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, dict[str, object]]:
    """Build per-device bench qualification dossiers synced with ``QUALIFICATION_RECORDS``."""

    dossiers: dict[str, dict[str, object]] = {}
    for dt, info in catalog.items():
        qual = resolve_qualification(info, records)
        rec = records.get(dt) if dt not in CLOUD_IMPORTS else None
        gates = dict(BENCH_GATES_BY_CATEGORY[info.category.value])
        is_verified = qual["rung"] == 4
        measured: dict[str, object] | None = None
        if is_verified and rec is not None:
            measured = {
                "latency_p50_ms": rec.latency_p50_ms,
                "latency_p99_ms": rec.latency_p99_ms,
                "jitter_ms": rec.jitter_ms,
                "packet_loss_pct": rec.packet_loss_pct,
                "tested_environment": rec.tested_environment,
                "firmware_version": rec.firmware_version,
                "evidence_sha256": rec.evidence_sha256,
                "record_url": rec.record_url,
            }
            bench_state = "verified"
            bench_label = "Hardware qualified (Rung 4/4 — verified bench record)"
            v3_stage = "Verification & analytical bench pass (clinical validation: not claimed)"
        elif (
            dt in CLOUD_IMPORTS
            and info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        ):
            bench_state = "saved_import"
            bench_label = f"{CLOUD_IMPORTS[dt]} saved records only. No live signal."
            v3_stage = "Protocol replay does not verify hardware or clinical use."
            gates = {}
        elif info.integration is IntegrationStatus.SIMULATED:
            bench_state = "synthetic_reference"
            bench_label = "Synthetic loopback fixture (never promoted to physical hardware)"
            v3_stage = "Software verification fixture only"
        elif info.integration is not IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
            if dt is DeviceType.EMOTIBIT:
                bench_state = "connection_disabled"
                bench_label = "Live connection disabled (Rung 0/4). Recorded playback available."
                v3_stage = "Live verification awaits a BrainFlow driver update"
            else:
                bench_state = "adapter_not_built"
                bench_label = "Adapter not built yet (Rung 0/4 — planned)"
                v3_stage = "Not evaluated (adapter precedes bench harness)"
        elif qual["rung"] == 3:
            bench_state = "record_published"
            bench_label = "Record published (Rung 3/4)"
            v3_stage = "Hardware qualification pending"
        elif qual["rung"] == 2:
            bench_state = "unit_received"
            bench_label = "Physical unit received (Rung 2/4)"
            v3_stage = "Awaiting a published bench record"
        else:
            bench_state = "awaiting_physical_unit"
            bench_label = "Pending physical bench unit (Rung 1/4 — Adapter implemented)"
            v3_stage = "V3 Verification pending physical hardware replay"

        dossiers[dt.value] = {
            "device_type": dt.value,
            "display_name": info.display_name,
            "schema": MEASURE_QUALIFICATION_SCHEMA_V1,
            "rung": qual["rung"],
            "rung_label": qual["label"],
            "verified": is_verified,
            "bench_state": bench_state,
            "bench_status_label": bench_label,
            "v3_stage": v3_stage,
            "acceptance_gates": gates,
            "measured": measured,
            "v3_citation": (
                "Goldsack et al. (2020), Verification, analytical validation, and clinical "
                "validation (V3), npj Digital Medicine 3:55, DOI 10.1038/s41746-020-0260-4."
            ),
        }
    return dossiers


def bids_file_for_category(category: DeviceCategory) -> str:
    """Return the canonical BIDS v1.9.0 output filename template for one device category."""

    if category is DeviceCategory.EEG:
        return "sub-01_ses-01_task-fluctara_eeg.edf (+ _channels.tsv)"
    if category is DeviceCategory.FNIRS:
        return "sub-01_ses-01_task-fluctara_nirs.snirf"
    if category is DeviceCategory.HR:
        return "sub-01_ses-01_task-fluctara_recording-cardiac_physio.tsv.gz"
    if category is DeviceCategory.BIOFEEDBACK:
        return "sub-01_ses-01_task-fluctara_recording-eda-ppg_physio.tsv.gz"
    if category is DeviceCategory.HAPTIC:
        return "sub-01_ses-01_task-fluctara_events.tsv"
    return "sub-01_ses-01_task-fluctara_recording-context_physio.tsv.gz"


def build_rig_loop_rules(
    loops: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    """Project each pathway to rig endpoints and required checks."""
    return [
        {
            "id": str(lp["id"]),
            "name": str(lp["name"]),
            "source_site": str(lp["from"]),
            "target_site": str(lp["to"]),
            "secondary_source_site": lp.get("secondary_from"),
            "secondary_target_site": lp.get("secondary_to"),
            "requires_wired_audio": str(lp.get("routing_tier")) == "tier1_sub_cycle_phase_lock",
            "requires_somatic_screen": str(lp["to"]) == "body-tactile",
        }
        for lp in loops
    ]


def _sites_by_device(
    interfaces: Sequence[Mapping[str, object]],
) -> dict[str, list[tuple[str, str]]]:
    """Collect distinct site names in the order shown on the map."""
    sites_by_device: dict[str, list[tuple[str, str]]] = {}
    for iface in interfaces:
        site_id = str(iface["id"])
        site_name = str(iface["site"])
        devices = iface.get("devices")
        if not isinstance(devices, Sequence) or isinstance(devices, str):
            continue
        for dev in devices:
            if not isinstance(dev, Mapping):
                continue
            dt_val = dev.get("device_type")
            if isinstance(dt_val, str) and dt_val:
                pairs = sites_by_device.setdefault(dt_val, [])
                if (site_id, site_name) not in pairs:
                    pairs.append((site_id, site_name))
    return sites_by_device


def build_rig_items(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]] | None = None,
) -> list[dict[str, object]]:
    """Project selectable components from the supplied map or the authored site bindings."""

    if interfaces is None:
        sites_by_device: dict[str, list[tuple[str, str]]] = {}
        for spec in INTERFACE_SPECS:
            for device in spec.catalog_devices:
                sites_by_device.setdefault(device.value, []).append((spec.id, spec.site))
    else:
        sites_by_device = _sites_by_device(interfaces)
    items: list[dict[str, object]] = []
    for dt in RIG_CATALOG_DEVICES:
        info = catalog[dt]
        pairs = sites_by_device.get(dt.value, [])
        sites = [site for site, _ in pairs]
        enabled = loop_source_sites(dt, sites)
        if dt in SHARED_EEG_MODELS:
            pairs = [pair for pair in pairs if pair[0] in enabled]
        pub_status = (
            "works_today"
            if info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            else "planned"
        )
        t_labels = list(
            dict.fromkeys(
                TRANSPORT_LABELS.get(path.transport.value, path.transport.value)
                for path in info.paths
            )
        )
        plats = device_platforms(info)
        if dt in {DeviceType.CALLIBRI_EMG, DeviceType.GFORCE_PRO, DeviceType.GFORCE_DUAL}:
            bids_file = "sub-01_ses-01_task-fluctara_recording-emg_physio.tsv.gz"
        elif dt is DeviceType.ANT_NEURO_EE_410:
            bids_file = bids_file_for_category(DeviceCategory.EEG)
        elif dt is DeviceType.CALLIBRI_ECG:
            bids_file = "sub-01_ses-01_task-fluctara_recording-ecg_physio.tsv.gz"
        else:
            bids_file = bids_file_for_category(info.category)
        items.append(
            {
                "id": dt.value,
                "label": info.display_name,
                "source": "catalog",
                "role": info.category.value,
                "site_ids": [p[0] for p in pairs],
                "site_labels": [p[1] for p in pairs],
                "public_status": pub_status,
                "transports": t_labels,
                "platforms": plats,
                "loop_site_ids": enabled,
                "bids_file": bids_file,
                "a2dp_wireless": False,
            }
        )

    items.extend(rt.to_dict() for rt in RUNTIME_RIG_COMPONENTS)
    return items


def build_rig_builder_payload(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Build selectable components, independent starter presets and illustrative file names."""

    return {
        "max_selection": RIG_SELECTION_LIMIT,
        "items": build_rig_items(catalog, interfaces),
        "presets": deepcopy(list(RIG_PRESETS)),
        "loop_rules": build_rig_loop_rules(loops),
        "bids_standard": "BIDS v1.9.0 + LSL (Lab Streaming Layer)",
    }


def build_haptics_and_safety_payload() -> dict[str, object]:
    """Build cited somatic mechanoreceptor bands and fail-closed safety supervisor boundaries."""

    return {
        "visual_max_brightness": MAXIMUM_VISUAL_BRIGHTNESS,
        "mechanoreceptors": [dict(item) for item in MECHANORECEPTORS],
        "safety_boundaries": [dict(item) for item in SAFETY_BOUNDARIES],
    }
