# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the interactive /sensory/ laboratory payload
"""Verify 100% statement and branch coverage and truthfulness refusals in ``public_sensory.lab``."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

import pytest
from tools.public_sensory import build_lab_payload, validate_lab_payload
from tools.public_sensory.lab_catalog import LAB_SCHEMA_VERSION
from tools.public_sensory.lab_dossiers_rigs import (
    build_qualification_dossiers,
    build_rig_builder_payload,
)
from tools.public_sensory_content import INTERFACE_SPECS, LOOP_SPECS, QualificationRecord
from tools.public_sensory_site import build_snapshot

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory, DeviceType

_VALID_SHA256 = "a" * 64


def _fresh_lab() -> dict[str, Any]:
    """Return a deep mutable copy of the canonical lab snapshot payload."""

    snap = build_snapshot()
    raw = snap["lab"]
    assert isinstance(raw, Mapping)
    return copy.deepcopy(dict(raw))


def test_build_lab_payload_truthfulness_and_verified_qualification_upgrade() -> None:
    """Default payload stays honest at rung 1; a verified record cleanly upgrades to rung 4."""

    snap = build_snapshot()
    interfaces = snap["interfaces"]
    loops = snap["loops"]
    assert isinstance(interfaces, list) and isinstance(loops, list)

    default_lab = build_lab_payload(DEVICE_CATALOG, interfaces, loops)
    assert default_lab["schema"] == LAB_SCHEMA_VERSION
    dossiers = default_lab["qualification_dossiers"]
    assert isinstance(dossiers, Mapping)
    assert set(dossiers.keys()) == {dt.value for dt in DEVICE_CATALOG}
    polar = dossiers[DeviceType.POLAR_H10.value]
    assert isinstance(polar, Mapping)
    assert polar["verified"] is False
    assert polar["measured"] is None
    assert polar["bench_state"] == "awaiting_physical_unit"

    synth = dossiers[DeviceType.SYNTHETIC_EEG.value]
    assert isinstance(synth, Mapping) and synth["bench_state"] == "synthetic_reference"
    planned = dossiers[DeviceType.MENDI_FNIRS.value]
    assert isinstance(planned, Mapping) and planned["bench_state"] == "adapter_not_built"
    assert dossiers["pieeg"]["bench_state"] == "adapter_not_built"
    rig = default_lab["rig_builder"]
    assert isinstance(rig, Mapping)
    eego = [item for item in rig["items"] if item["id"].startswith("ant_neuro_ee_")]
    assert len(eego) == 14
    for amplifier in eego:
        assert dossiers[amplifier["id"]]["bench_state"] == "adapter_not_built"
        assert amplifier["loop_site_ids"] == []
        assert "eeg.edf" in amplifier["bids_file"]
    emotibit = next(item for item in rig["items"] if item["id"] == "emotibit")
    assert emotibit["public_status"] == "planned"
    assert emotibit["site_ids"] == ["wrist-emotibit"]
    assert emotibit["loop_site_ids"] == []
    assert all("emotibit" not in preset["items"] for preset in rig["presets"])
    held = dossiers["emotibit"]
    assert held["bench_state"] == "connection_disabled"
    assert held["verified"] is False and held["measured"] is None
    assert "playback" in held["bench_status_label"]
    pieeg = next(item for item in rig["items"] if item["id"] == "pieeg")
    assert pieeg["public_status"] == "planned"
    assert pieeg["platforms"] == ["Raspberry Pi (planned)"]
    assert pieeg["site_ids"] == ["scalp-eeg"]
    assert pieeg["loop_site_ids"] == []
    for model in ("gforce_pro", "gforce_dual"):
        assert dossiers[model]["bench_state"] == "adapter_not_built"
        item = next(row for row in rig["items"] if row["id"] == model)
        assert item["public_status"] == "planned"
        assert item["platforms"] == ["Windows (planned)"]
        assert item["site_ids"] == ["surface-emg"]
        assert item["loop_site_ids"] == []
        assert "recording-emg" in item["bids_file"]

    records = {
        DeviceType.POLAR_H10: QualificationRecord(
            unit_received_date="2026-12-04",
            record_url="/reliability/#polar-h10",
            qualified=True,
            latency_p50_ms=22.4,
            latency_p99_ms=34.8,
            jitter_ms=1.9,
            packet_loss_pct=0.04,
            tested_environment="Chromium 153 / Linux 6.12",
            firmware_version="3.1.1",
            evidence_sha256=_VALID_SHA256,
        ),
        DeviceType.MUSE_2: QualificationRecord(unit_received_date="2026-12-04"),
    }
    # A physical timing record must never qualify an account import.
    for kind in (
        DeviceType.OURA_RING,
        DeviceType.WHOOP_BAND,
        DeviceType.WITHINGS,
        DeviceType.FITBIT,
    ):
        records[kind] = records[DeviceType.POLAR_H10]
    upgraded = build_lab_payload(DEVICE_CATALOG, interfaces, loops, records=records)
    up_dossiers = upgraded["qualification_dossiers"]
    assert isinstance(up_dossiers, Mapping)
    for key in ("oura_ring", "whoop_band", "withings", "fitbit"):
        imported = up_dossiers[key]
        assert imported["rung"] == 2
        assert imported["bench_state"] == "saved_import"
        assert not imported["verified"]
        assert imported["measured"] is None
        assert imported["acceptance_gates"] == {}
    up_polar = up_dossiers[DeviceType.POLAR_H10.value]
    assert isinstance(up_polar, Mapping)
    assert up_polar["verified"] is True
    assert up_polar["bench_state"] == "verified"
    measured = up_polar["measured"]
    assert isinstance(measured, Mapping)
    assert measured["evidence_sha256"] == _VALID_SHA256
    assert measured["latency_p99_ms"] == 34.8

    up_muse = up_dossiers[DeviceType.MUSE_2.value]
    assert isinstance(up_muse, Mapping)
    assert up_muse["verified"] is False
    assert up_muse["rung"] == 2

    assert up_muse["bench_state"] == "unit_received"

    direct = build_qualification_dossiers(DEVICE_CATALOG, records=records)
    assert direct == up_dossiers


def test_rig_builder_handles_malformed_interface_rows_and_all_categories() -> None:
    """Rig builder skips non-mapping device entries and maps every BIDS device category."""

    mixed_interfaces: list[Mapping[str, object]] = [
        {"id": "skip-str", "site": "Skip", "devices": "not-a-list"},
        {
            "id": "chest-ecg",
            "site": "Chest ECG",
            "devices": [
                "non-mapping-entry",
                {"device_type": ""},
                {"device_type": DeviceType.POLAR_H10.value},
                {"device_type": DeviceType.POLAR_H10.value},
            ],
        },
    ]
    rig = build_rig_builder_payload(
        DEVICE_CATALOG,
        mixed_interfaces,
        [lp.to_dict() for lp in LOOP_SPECS],
    )
    items = rig["items"]
    assert isinstance(items, list)
    by_id = {str(it["id"]): it for it in items}
    assert by_id["polar_h10"]["site_ids"] == ["chest-ecg"]
    assert "nirs.snirf" in str(by_id["mendi_fnirs"]["bids_file"])
    assert "eeg.edf" in str(by_id["openbci_cyton"]["bids_file"])
    assert "eda-ppg" in str(by_id["emotibit"]["bids_file"])
    assert "events.tsv" in str(by_id["apollo_neuro"]["bids_file"])
    assert "context_physio" in str(by_id["oura_ring"]["bids_file"])
    assert by_id["oura_ring"]["loop_site_ids"] == []
    assert "recording-emg" in by_id["callibri_emg"]["bids_file"]
    assert "recording-ecg" in by_id["callibri_ecg"]["bids_file"]
    assert len(INTERFACE_SPECS) == 20
    assert DeviceCategory.EEG.value == "eeg"


def test_validate_lab_payload_refuses_corrupted_simulator_and_cranial_views() -> None:
    """Validator refuses bad schema, simulator limits, and cranial modality/impedance drift."""

    bad_schema = _fresh_lab()
    bad_schema["schema"] = "wrong"
    with pytest.raises(ValueError, match="lab.schema"):
        validate_lab_payload(bad_schema, catalog=DEVICE_CATALOG)

    bad_sim_type = _fresh_lab()
    bad_sim_type["loop_simulator"] = "not-a-mapping"
    with pytest.raises(ValueError, match="lab.loop_simulator must be a mapping"):
        validate_lab_payload(bad_sim_type, catalog=DEVICE_CATALOG)

    bad_sim_disc = _fresh_lab()
    bad_sim_disc["loop_simulator"]["disclaimer"] = "Live clinical telemetry"
    with pytest.raises(ValueError, match="non-live synthetic disclaimer"):
        validate_lab_payload(bad_sim_disc, catalog=DEVICE_CATALOG)

    bad_sim_lat = _fresh_lab()
    bad_sim_lat["loop_simulator"]["tier1_max_latency_ms"] = 80
    with pytest.raises(ValueError, match="tier1_max_latency_ms must equal 40"):
        validate_lab_payload(bad_sim_lat, catalog=DEVICE_CATALOG)

    bad_sim_a2dp = _fresh_lab()
    bad_sim_a2dp["loop_simulator"]["a2dp_latency_ms"] = 20
    with pytest.raises(ValueError, match="a2dp_latency_ms must exceed"):
        validate_lab_payload(bad_sim_a2dp, catalog=DEVICE_CATALOG)

    bad_cranial = _fresh_lab()
    bad_cranial["cranial_views"] = "not-a-mapping"
    with pytest.raises(ValueError, match="lab.cranial_views must be a mapping"):
        validate_lab_payload(bad_cranial, catalog=DEVICE_CATALOG)

    bad_modes_type = _fresh_lab()
    bad_modes_type["cranial_views"]["modes"] = "eeg_10_20"
    with pytest.raises(ValueError, match="lab.cranial_views.modes must be a sequence"):
        validate_lab_payload(bad_modes_type, catalog=DEVICE_CATALOG)

    bad_modes = _fresh_lab()
    bad_modes["cranial_views"]["modes"] = [{"id": "eeg_10_20"}]
    with pytest.raises(ValueError, match="lab.cranial_views.modes drifted"):
        validate_lab_payload(bad_modes, catalog=DEVICE_CATALOG)

    bad_fnirs_status = _fresh_lab()
    bad_fnirs_status["cranial_views"]["fnirs_optodes"]["status"] = "works_today"
    with pytest.raises(ValueError, match="honestly carry planned status"):
        validate_lab_payload(bad_fnirs_status, catalog=DEVICE_CATALOG)

    bad_inear_cites = _fresh_lab()
    bad_inear_cites["cranial_views"]["in_ear_eeg"]["citations"] = []
    with pytest.raises(ValueError, match="must carry primary citations"):
        validate_lab_payload(bad_inear_cites, catalog=DEVICE_CATALOG)

    bad_imp_type = _fresh_lab()
    bad_imp_type["cranial_views"]["impedance_presets"] = "off"
    with pytest.raises(ValueError, match="impedance_presets must be a sequence"):
        validate_lab_payload(bad_imp_type, catalog=DEVICE_CATALOG)

    bad_imp_ids = _fresh_lab()
    bad_imp_ids["cranial_views"]["impedance_presets"] = [{"id": "off"}]
    with pytest.raises(ValueError, match="impedance_presets drifted"):
        validate_lab_payload(bad_imp_ids, catalog=DEVICE_CATALOG)


def test_validate_lab_payload_refuses_forged_dossiers_rig_and_safety_drift() -> None:
    """Validator refuses forged bench metrics, bad rig presets, and missing safety boundaries."""

    bad_dossiers_type = _fresh_lab()
    bad_dossiers_type["qualification_dossiers"] = []
    with pytest.raises(ValueError, match="qualification_dossiers must be a mapping"):
        validate_lab_payload(bad_dossiers_type, catalog=DEVICE_CATALOG)

    bad_dossiers_keys = _fresh_lab()
    bad_dossiers_keys["qualification_dossiers"].pop(DeviceType.POLAR_H10.value)
    with pytest.raises(ValueError, match="must cover every DEVICE_CATALOG entry"):
        validate_lab_payload(bad_dossiers_keys, catalog=DEVICE_CATALOG)

    bad_dossier_entry = _fresh_lab()
    bad_dossier_entry["qualification_dossiers"][DeviceType.POLAR_H10.value] = "bad"
    with pytest.raises(ValueError, match="must be a mapping"):
        validate_lab_payload(bad_dossier_entry, catalog=DEVICE_CATALOG)

    forged_measured = _fresh_lab()
    forged_measured["qualification_dossiers"][DeviceType.POLAR_H10.value]["measured"] = {
        "latency_p99_ms": 12.0
    }
    with pytest.raises(ValueError, match="must not fabricate measured bench metrics"):
        validate_lab_payload(forged_measured, catalog=DEVICE_CATALOG)

    forged_verified = _fresh_lab()
    forged_verified["qualification_dossiers"][DeviceType.POLAR_H10.value]["verified"] = True
    with pytest.raises(ValueError, match="cannot claim verified hardware qualification"):
        validate_lab_payload(forged_verified, catalog=DEVICE_CATALOG)

    valid_rec = {
        DeviceType.POLAR_H10: QualificationRecord(
            unit_received_date="2026-12-04",
            record_url="https://fluctara.com/reliability/#polar",
            qualified=True,
            evidence_sha256=_VALID_SHA256,
        )
    }
    bad_verified_missing_measured = _fresh_lab()
    bad_verified_missing_measured["qualification_dossiers"][DeviceType.POLAR_H10.value][
        "verified"
    ] = True
    with pytest.raises(ValueError, match="verified record missing measured data"):
        validate_lab_payload(
            bad_verified_missing_measured,
            catalog=DEVICE_CATALOG,
            records=valid_rec,
        )

    bad_verified_digest = _fresh_lab()
    bad_verified_digest["qualification_dossiers"][DeviceType.POLAR_H10.value]["verified"] = True
    bad_verified_digest["qualification_dossiers"][DeviceType.POLAR_H10.value]["measured"] = {
        "evidence_sha256": "not-a-sha256",
        "record_url": "http://insecure.example/x",
    }
    with pytest.raises(ValueError, match="64-hex SHA-256 digest"):
        validate_lab_payload(
            bad_verified_digest,
            catalog=DEVICE_CATALOG,
            records=valid_rec,
        )

    bad_rig_type = _fresh_lab()
    bad_rig_type["rig_builder"] = "bad"
    with pytest.raises(ValueError, match="lab.rig_builder must be a mapping"):
        validate_lab_payload(bad_rig_type, catalog=DEVICE_CATALOG)

    bad_rig_items = _fresh_lab()
    bad_rig_items["rig_builder"]["items"] = []
    with pytest.raises(ValueError, match="lab.rig_builder.items must be a non-empty sequence"):
        validate_lab_payload(bad_rig_items, catalog=DEVICE_CATALOG)

    bad_rig_item_entry = _fresh_lab()
    bad_rig_item_entry["rig_builder"]["items"][0] = "not-a-mapping"
    with pytest.raises(ValueError, match="every lab.rig_builder.items entry must be a mapping"):
        validate_lab_payload(bad_rig_item_entry, catalog=DEVICE_CATALOG)

    bad_rig_status = _fresh_lab()
    for item in bad_rig_status["rig_builder"]["items"]:
        if item["id"] == DeviceType.MENDI_FNIRS.value:
            item["public_status"] = "works_today"
    with pytest.raises(ValueError, match="public_status drifted from catalog"):
        validate_lab_payload(bad_rig_status, catalog=DEVICE_CATALOG)

    bad_presets_len = _fresh_lab()
    bad_presets_len["rig_builder"]["presets"] = []
    with pytest.raises(ValueError, match="must define at least 3 presets"):
        validate_lab_payload(bad_presets_len, catalog=DEVICE_CATALOG)

    bad_preset_entry = _fresh_lab()
    bad_preset_entry["rig_builder"]["presets"][0] = "bad"
    with pytest.raises(ValueError, match="every lab.rig_builder.presets entry must be a mapping"):
        validate_lab_payload(bad_preset_entry, catalog=DEVICE_CATALOG)

    bad_preset_items = _fresh_lab()
    bad_preset_items["rig_builder"]["presets"][0]["items"] = []
    with pytest.raises(ValueError, match="every rig preset must list item IDs"):
        validate_lab_payload(bad_preset_items, catalog=DEVICE_CATALOG)

    bad_preset_ref = _fresh_lab()
    bad_preset_ref["rig_builder"]["presets"][0]["items"] = ["nonexistent_device"]
    with pytest.raises(ValueError, match="references unknown item"):
        validate_lab_payload(bad_preset_ref, catalog=DEVICE_CATALOG)

    bad_safety_type = _fresh_lab()
    bad_safety_type["haptics_and_safety"] = "bad"
    with pytest.raises(ValueError, match="haptics_and_safety must be a mapping"):
        validate_lab_payload(bad_safety_type, catalog=DEVICE_CATALOG)

    bad_brightness = _fresh_lab()
    bad_brightness["haptics_and_safety"]["visual_max_brightness"] = 1.0
    with pytest.raises(ValueError, match="visual_max_brightness drifted"):
        validate_lab_payload(bad_brightness, catalog=DEVICE_CATALOG)

    bad_receptors = _fresh_lab()
    bad_receptors["haptics_and_safety"]["mechanoreceptors"] = []
    with pytest.raises(ValueError, match="mechanoreceptors must list at least 4 bands"):
        validate_lab_payload(bad_receptors, catalog=DEVICE_CATALOG)

    bad_receptor_cite = _fresh_lab()
    bad_receptor_cite["haptics_and_safety"]["mechanoreceptors"][0]["citation"] = "   "
    with pytest.raises(ValueError, match="requires a primary citation"):
        validate_lab_payload(bad_receptor_cite, catalog=DEVICE_CATALOG)

    bad_boundaries_len = _fresh_lab()
    bad_boundaries_len["haptics_and_safety"]["safety_boundaries"] = []
    with pytest.raises(ValueError, match="safety_boundaries must list at least 6 rules"):
        validate_lab_payload(bad_boundaries_len, catalog=DEVICE_CATALOG)

    bad_mdr = _fresh_lab()
    for rule in bad_mdr["haptics_and_safety"]["safety_boundaries"]:
        rule["mechanism"] = "No exclusion tokens here."
    with pytest.raises(ValueError, match="missing non-invasive exclusion token"):
        validate_lab_payload(bad_mdr, catalog=DEVICE_CATALOG)


@pytest.mark.parametrize(
    ("route", "field", "replacement"),
    [
        ("breath-pacer", "secondary_source_site", None),
        ("rsa-01hz", "secondary_target_site", "eyes-visual"),
        ("rsa-01hz", "requires_somatic_screen", False),
        ("sws-plas", "requires_wired_audio", False),
        ("sws-plas", "requires_wired_audio", 1),
        ("sws-plas", "id", "theta-gamma"),
        ("server-macro", "source_site", "ears-audio"),
        ("breath-pacer", "target_site", "chest-ecg"),
    ],
)
def test_lab_rig_rules_follow_the_published_pathways(
    route: str, field: str, replacement: object
) -> None:
    """A rig may neither redirect a pathway nor silently drop an interlock."""
    lab = _fresh_lab()
    rules = lab["rig_builder"]["loop_rules"]
    rule = next(row for row in rules if row["id"] == route)
    rule[field] = replacement
    with pytest.raises(ValueError, match="rig_builder.loop_rules"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("max_latency_ms", 41),
        ("max_latency_ms", 40.0),
        ("routing_tier", "tier2_macro_control"),
        ("refuses_a2dp", False),
        ("refuses_a2dp", 1),
        ("id", "rsa-01hz"),
    ],
)
def test_lab_simulator_follows_the_published_pathways(field: str, replacement: object) -> None:
    """The diagram and simulator must use the same routing tier and timing policy."""
    lab = _fresh_lab()
    lab["loop_simulator"]["loops"]["sws-plas"][field] = replacement
    with pytest.raises(ValueError, match="loop_simulator.loops"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


def test_lab_route_sets_must_be_complete_and_order_independent() -> None:
    """Check all route IDs by name, even after a harmless display reordering."""
    lab = _fresh_lab()
    rig = lab["rig_builder"]
    sim = lab["loop_simulator"]
    rig["loop_rules"].reverse()
    validate_lab_payload(lab, catalog=DEVICE_CATALOG)
    invalid_rules: tuple[object, ...] = (
        None,
        {},
        rig["loop_rules"][1:],
        [None] + rig["loop_rules"][1:],
    )
    for broken in invalid_rules:
        with pytest.raises(ValueError, match="rig_builder.loop_rules"):
            validate_lab_payload(
                {**lab, "rig_builder": {**rig, "loop_rules": broken}}, catalog=DEVICE_CATALOG
            )
    del sim["loops"]["theta-gamma"]
    with pytest.raises(ValueError, match="loop_simulator.loops"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)
    sim["loops"] = []
    with pytest.raises(ValueError, match="loop_simulator.loops"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("evidence_sha256", "b" * 64),
        ("record_url", "/reliability/#different-record"),
        ("latency_p99_ms", 12.0),
        ("packet_loss_pct", False),
        ("firmware_version", "new"),
    ],
)
def test_verified_lab_measurements_must_match_the_source(field: str, value: object) -> None:
    """Well-formed but unrelated evidence must not appear in a verified summary."""
    snap = build_snapshot()
    sites = snap["interfaces"]
    loops = snap["loops"]
    assert isinstance(sites, list) and isinstance(loops, list)
    records = {
        DeviceType.POLAR_H10: QualificationRecord(
            unit_received_date="2026-12-04",
            record_url="/reliability/#test-record",
            qualified=True,
            evidence_sha256=_VALID_SHA256,
            latency_p99_ms=34.8,
            packet_loss_pct=0.0,
            firmware_version="fixture",
        )
    }
    lab = build_lab_payload(DEVICE_CATALOG, sites, loops, records=records)
    dossiers = lab["qualification_dossiers"]
    assert isinstance(dossiers, dict)
    dossiers["polar_h10"]["measured"][field] = value
    with pytest.raises(ValueError, match="must match"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG, records=records)


@pytest.mark.parametrize(
    ("field", "value"),
    [("rung", 4), ("rung", True), ("verified", 0), ("bench_state", "verified")],
)
def test_dossier_cannot_bypass_record_checks_with_partial_status(field: str, value: object) -> None:
    """The displayed ladder, verification flag and bench state come from the same record."""
    lab = _fresh_lab()
    lab["qualification_dossiers"]["polar_h10"][field] = value
    with pytest.raises(ValueError, match="must match"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


def test_dossiers_distinguish_receipts_from_published_records() -> None:
    """After receipt, a pending dossier should describe the next evidence step."""
    records = {
        DeviceType.MUSE_2: QualificationRecord(unit_received_date="2026-12-04"),
        DeviceType.POLAR_H10: QualificationRecord(record_url="/reliability/#test"),
    }
    dossiers = build_qualification_dossiers(DEVICE_CATALOG, records)
    for name, state in (("muse_2", "unit_received"), ("polar_h10", "record_published")):
        row = dossiers[name]
        assert row["bench_state"] == state
        assert "Pending physical bench unit" not in str(row["bench_status_label"])
        assert row["verified"] is False and row["measured"] is None


def test_rig_covers_each_published_endpoint_and_offers_both_breath_inputs() -> None:
    """Every illustrated branch has an eligible component, including local phase detection."""
    rig = _fresh_lab()["rig_builder"]
    eligible: dict[str, set[str]] = {}
    for item in rig["items"]:
        if item["public_status"] == "works_today":
            for site in item.get("loop_site_ids", item["site_ids"]):
                eligible.setdefault(site, set()).add(item["id"])
    for rule in rig["loop_rules"]:
        for key in ("source_site", "secondary_source_site", "target_site", "secondary_target_site"):
            if rule[key] is not None:
                assert eligible.get(rule[key]), (rule["id"], key)
    assert eligible["mouth-breath"] == {"acoustic_breath"}
    assert eligible["chest-breath"] == {"resp_belt_serial"}
    assert eligible["chest-ecg"] == {"polar_h10"}
    inputs = [row for row in rig["items"] if row["role"] == "breath_input"]
    assert len({row["bids_file"] for row in inputs}) == 2
    mic = next(row for row in inputs if row["id"] == "acoustic_breath")
    assert "recording-breathphase_physio.tsv.gz" in mic["bids_file"]


@pytest.mark.parametrize(
    ("component", "key", "replacement"),
    [
        ("ears_bt_a2dp", "a2dp_wireless", False),
        ("ears_wired_dac", "a2dp_wireless", 0),
        ("ears_bt_a2dp", "role", "audio_wired"),
        ("tactile_4ch", "public_status", "planned"),
        ("resp_belt_serial", "site_ids", ["mouth-breath"]),
        ("callibri_ecg", "loop_site_ids", ["chest-ecg"]),
        ("emotibit", "source", "runtime"),
        ("polar_h10", "site_labels", ["Scalp"]),
        ("screen_visual", "id", "resp_belt_serial"),
        ("screen_visual", "id", ["screen_visual"]),
    ],
)
def test_rig_inventory_must_agree_with_its_source(
    component: str, key: str, replacement: object
) -> None:
    """A renamed or redirected component must not satisfy a gate by changing its label or role."""
    lab = _fresh_lab()
    row = next(entry for entry in lab["rig_builder"]["items"] if entry["id"] == component)
    row[key] = replacement
    with pytest.raises(ValueError, match="rig_builder.items"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


def test_rig_inventory_and_defaults_are_complete_and_independent() -> None:
    """Editing a returned combination cannot rewrite a future snapshot or its validation."""
    data = build_snapshot()
    lab = data["lab"]
    assert isinstance(lab, dict)
    rig = lab["rig_builder"]
    selected = rig["presets"][0]["items"]
    original = selected.copy()
    try:
        selected.append(selected[0])
        assert _fresh_lab()["rig_builder"]["presets"][0]["items"] == original
        with pytest.raises(ValueError, match="rig_builder.presets"):
            validate_lab_payload(lab, catalog=DEVICE_CATALOG)
    finally:
        selected[:] = original
    rig["items"] = [row for row in rig["items"] if row["id"] != "ears_bt_a2dp"]
    with pytest.raises(ValueError, match="rig_builder.items"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)


@pytest.mark.parametrize("limit", [True, 0, 6.0, 7])
def test_lab_rig_refuses_a_changed_selection_limit(limit: object) -> None:
    """The check includes JSON number types that compare equal in Python."""
    lab = _fresh_lab()
    lab["rig_builder"]["max_selection"] = limit
    with pytest.raises(ValueError, match="max_selection"):
        validate_lab_payload(lab, catalog=DEVICE_CATALOG)
