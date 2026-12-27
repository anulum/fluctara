# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Interactive sensory laboratory payload assembly and validation
"""Assemble and validate the ``fluctara.sensory-lab.v1`` interactive laboratory payload."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import DeviceInfo, DeviceType
from tools.public_sensory.lab_catalog import (
    LAB_SCHEMA_VERSION,
    RIG_PRESETS,
    RIG_SELECTION_LIMIT,
    TIER1_MAX_LATENCY_MS,
)
from tools.public_sensory.lab_dossiers_rigs import (
    build_haptics_and_safety_payload,
    build_qualification_dossiers,
    build_rig_builder_payload,
    build_rig_items,
    build_rig_loop_rules,
)
from tools.public_sensory.lab_views import (
    build_cranial_views_payload,
    build_loop_simulator_payload,
    build_simulator_routes,
)
from tools.public_sensory_content import LOOP_SPECS, QUALIFICATION_RECORDS, QualificationRecord


def build_lab_payload(
    catalog: Mapping[DeviceType, DeviceInfo],
    interfaces: Sequence[Mapping[str, object]],
    loops: Sequence[Mapping[str, object]],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
) -> dict[str, object]:
    """Assemble and validate the complete interactive laboratory snapshot payload."""

    payload: dict[str, object] = {
        "schema": LAB_SCHEMA_VERSION,
        "loop_simulator": build_loop_simulator_payload(loops),
        "cranial_views": build_cranial_views_payload(),
        "qualification_dossiers": build_qualification_dossiers(catalog, records),
        "rig_builder": build_rig_builder_payload(catalog, interfaces, loops),
        "haptics_and_safety": build_haptics_and_safety_payload(),
    }
    validate_lab_payload(
        payload, catalog=catalog, records=records, loops=loops, interfaces=interfaces
    )
    return payload


def _validate_dossiers_section(
    dossiers: object,
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord],
) -> None:
    """Refuse missing dossiers or unverified hardware qualification claims."""

    if not isinstance(dossiers, Mapping):
        raise ValueError("lab.qualification_dossiers must be a mapping")
    expected = build_qualification_dossiers(catalog, records)
    if dossiers.keys() != expected.keys():
        raise ValueError("lab.qualification_dossiers must cover every DEVICE_CATALOG entry")

    for key, source in expected.items():
        entry = dossiers[key]
        if not isinstance(entry, Mapping):
            raise ValueError(f"lab.qualification_dossiers[{key!r}] must be a mapping")
        _validate_bench_measurements(key, entry, source)
        if not _same_fields(entry, source):
            raise ValueError(f"lab dossier {key!r} must match its evidence")


def _validate_bench_measurements(
    key: str, entry: Mapping[str, object], source: Mapping[str, object]
) -> None:
    """Reject benchmarks copied from another record or claimed before qualification."""
    measured = entry.get("measured")
    if entry.get("verified") is True:
        if source["verified"] is not True:
            raise ValueError(
                f"lab dossier {key!r} cannot claim verified hardware qualification "
                "without a qualified QualificationRecord"
            )
        if not isinstance(measured, Mapping):
            raise ValueError(f"lab dossier {key!r} verified record missing measured data")
        original = source["measured"]
        if not isinstance(original, Mapping) or not _same_fields(measured, original):
            raise ValueError(
                f"lab dossier {key!r} must match the record's 64-hex SHA-256 digest, "
                "record_url and measurements"
            )
    elif measured is not None:
        raise ValueError(
            f"lab dossier {key!r} must not fabricate measured bench metrics before rung 4"
        )


def _same_fields(actual: object, expected: Mapping[str, object]) -> bool:
    """Compare JSON fields and distinguish a boolean from an integer of equal value."""
    return (
        isinstance(actual, Mapping)
        and actual == expected
        and all(type(actual[key]) is type(value) for key, value in expected.items())
    )


def _validate_rig_routes(rules: object, loops: Sequence[Mapping[str, object]]) -> None:
    """Require one rule per loop and preserve secondary sites and interlocks."""
    expected = {str(row["id"]): row for row in build_rig_loop_rules(loops)}
    if not isinstance(rules, list) or len(rules) != len(expected):
        raise ValueError("lab.rig_builder.loop_rules must contain one rule per loop")
    for rule in rules:
        key = rule.get("id") if isinstance(rule, Mapping) else None
        if (
            not isinstance(key, str)
            or key not in expected
            or not _same_fields(rule, expected.pop(key))
        ):
            raise ValueError(f"lab.rig_builder.loop_rules drifted for {key!r}")


def _validate_simulator_routes(routes: object, loops: Sequence[Mapping[str, object]]) -> None:
    """Reject missing loops, stale limits and transport policy drift."""
    expected = build_simulator_routes(loops)
    if not isinstance(routes, Mapping) or routes.keys() != expected.keys():
        raise ValueError("lab.loop_simulator.loops must contain all published loop IDs")
    for key, route in expected.items():
        if not _same_fields(routes[key], route):
            raise ValueError(f"lab.loop_simulator.loops drifted for {key!r}")


def _validate_rig(
    lab: Mapping[str, object],
    catalog: Mapping[DeviceType, DeviceInfo],
    loops: Sequence[Mapping[str, object]],
    interfaces: Sequence[Mapping[str, object]] | None,
) -> None:
    """Validate rig builder items and check every preset against the inventory."""

    rig = lab.get("rig_builder")
    if not isinstance(rig, Mapping):
        raise ValueError("lab.rig_builder must be a mapping")
    limit = rig.get("max_selection")
    if type(limit) is not int or limit != RIG_SELECTION_LIMIT:
        raise ValueError("lab.rig_builder.max_selection drifted from the selection limit")
    _validate_rig_routes(rig.get("loop_rules"), loops)
    inventory = {str(row["id"]): row for row in build_rig_items(catalog, interfaces)}
    _validate_rig_items(rig.get("items"), inventory)
    _validate_presets(rig.get("presets"), set(inventory))


def _validate_rig_items(items: object, inventory: Mapping[str, Mapping[str, object]]) -> None:
    """Check the eligibility, role and bindings of every advertised component exactly once."""
    if not isinstance(items, Sequence) or isinstance(items, str) or not items:
        raise ValueError("lab.rig_builder.items must be a non-empty sequence")
    remaining = dict(inventory)
    for item in items:
        if not isinstance(item, Mapping):
            raise ValueError("every lab.rig_builder.items entry must be a mapping")
        iid = item.get("id")
        if not isinstance(iid, str) or iid not in remaining:
            raise ValueError(f"lab.rig_builder.items has an unknown or duplicate ID {iid!r}")
        expected = remaining.pop(iid)
        if item.get("public_status") != expected["public_status"]:
            raise ValueError(
                f"lab.rig_builder.items[{iid!r}] public_status drifted from {expected['source']}"
            )
        if not _same_fields(item, expected):
            raise ValueError(f"lab.rig_builder.items[{iid!r}] must match its source")
    if remaining:
        raise ValueError(f"lab.rig_builder.items missing components {sorted(remaining)}")


def _validate_presets(presets: object, item_ids: set[str]) -> None:
    """Require a complete set of named device combinations."""
    if not isinstance(presets, Sequence) or isinstance(presets, str) or len(presets) < 3:
        raise ValueError("lab.rig_builder.presets must define at least 3 presets")
    for preset in presets:
        if not isinstance(preset, Mapping):
            raise ValueError("every lab.rig_builder.presets entry must be a mapping")
        p_items = preset.get("items")
        if not isinstance(p_items, Sequence) or isinstance(p_items, str) or not p_items:
            raise ValueError("every rig preset must list item IDs")
        for ref in p_items:
            if str(ref) not in item_ids:
                raise ValueError(f"rig preset references unknown item {ref!r}")
    if presets != list(RIG_PRESETS):
        raise ValueError("lab.rig_builder.presets must match the published combinations")


def _validate_safety(lab: Mapping[str, object]) -> None:
    """Require cited receptor ranges, visual limits and explicit exclusions."""
    safety = lab.get("haptics_and_safety")
    if not isinstance(safety, Mapping):
        raise ValueError("lab.haptics_and_safety must be a mapping")
    if safety.get("visual_max_brightness") != MAXIMUM_VISUAL_BRIGHTNESS:
        raise ValueError("lab.haptics_and_safety.visual_max_brightness drifted from contract")
    receptors = safety.get("mechanoreceptors")
    if not isinstance(receptors, Sequence) or isinstance(receptors, str) or len(receptors) < 4:
        raise ValueError("lab.haptics_and_safety.mechanoreceptors must list at least 4 bands")
    for band in receptors:
        if not isinstance(band, Mapping) or not str(band.get("citation", "")).strip():
            raise ValueError("every mechanoreceptor band requires a primary citation")
    boundaries = safety.get("safety_boundaries")
    if not isinstance(boundaries, Sequence) or isinstance(boundaries, str) or len(boundaries) < 6:
        raise ValueError("lab.haptics_and_safety.safety_boundaries must list at least 6 rules")
    joined = " ".join(str(b.get("mechanism", "")) for b in boundaries if isinstance(b, Mapping))
    for token in ("tDCS", "tACS", "TMS", "taVNS", "EU MDR"):
        if token not in joined:
            raise ValueError(
                f"lab safety boundaries missing non-invasive exclusion token {token!r}"
            )


def _validate_cranial_views(cranial: object) -> None:
    """Keep investigational views separate from the supported EEG montage."""
    if not isinstance(cranial, Mapping):
        raise ValueError("lab.cranial_views must be a mapping")
    modes = cranial.get("modes")
    if not isinstance(modes, Sequence) or isinstance(modes, str):
        raise ValueError("lab.cranial_views.modes must be a sequence")
    mode_ids = {str(m.get("id", "")) for m in modes if isinstance(m, Mapping)}
    if mode_ids != {"eeg_10_20", "fnirs_optodes", "in_ear_eeg"}:
        raise ValueError(f"lab.cranial_views.modes drifted: {sorted(mode_ids)}")
    for key in ("fnirs_optodes", "in_ear_eeg"):
        view = cranial.get(key)
        if not isinstance(view, Mapping) or view.get("status") != "planned":
            raise ValueError(f"lab.cranial_views.{key} must honestly carry planned status")
        cites = view.get("citations")
        if not isinstance(cites, Sequence) or isinstance(cites, str) or not cites:
            raise ValueError(f"lab.cranial_views.{key} must carry primary citations")
    imp = cranial.get("impedance_presets")
    if not isinstance(imp, Sequence) or isinstance(imp, str):
        raise ValueError("lab.cranial_views.impedance_presets must be a sequence")
    imp_ids = {str(p.get("id", "")) for p in imp if isinstance(p, Mapping)}
    if imp_ids != {"off", "good", "marginal", "leadoff"}:
        raise ValueError(f"lab.cranial_views.impedance_presets drifted: {sorted(imp_ids)}")


def validate_lab_payload(
    lab: Mapping[str, object],
    *,
    catalog: Mapping[DeviceType, DeviceInfo],
    records: Mapping[DeviceType, QualificationRecord] = QUALIFICATION_RECORDS,
    loops: Sequence[Mapping[str, object]] | None = None,
    interfaces: Sequence[Mapping[str, object]] | None = None,
) -> None:
    """Refuse malformed lab schemas, unverified bench claims, or missing citations/boundaries."""

    if lab.get("schema") != LAB_SCHEMA_VERSION:
        raise ValueError(f"lab.schema must equal {LAB_SCHEMA_VERSION!r}")

    sim = lab.get("loop_simulator")
    if not isinstance(sim, Mapping):
        raise ValueError("lab.loop_simulator must be a mapping")
    if "not live physiological" not in str(sim.get("disclaimer", "")).lower():
        raise ValueError("lab.loop_simulator must carry a non-live synthetic disclaimer")
    if sim.get("tier1_max_latency_ms") != TIER1_MAX_LATENCY_MS:
        raise ValueError("lab.loop_simulator.tier1_max_latency_ms must equal 40")
    a2dp_ms = sim.get("a2dp_latency_ms")
    if not isinstance(a2dp_ms, int) or a2dp_ms <= TIER1_MAX_LATENCY_MS:
        raise ValueError("lab.loop_simulator.a2dp_latency_ms must exceed tier1_max_latency_ms")

    if loops is None:
        loops = [spec.to_dict() for spec in LOOP_SPECS]
    _validate_simulator_routes(sim.get("loops"), loops)

    _validate_cranial_views(lab.get("cranial_views"))
    _validate_dossiers_section(lab.get("qualification_dossiers"), catalog, records)
    _validate_rig(lab, catalog, loops, interfaces)
    _validate_safety(lab)
