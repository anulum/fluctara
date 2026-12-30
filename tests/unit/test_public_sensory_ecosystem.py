# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for descriptive universal hardware ecosystem loader and schema
"""Verify Draft 2020-12 schema conformance, 100% coverage, and fail-closed honesty."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from tools.public_sensory import build_ecosystem_payload, validate_ecosystem_payload
from tools.public_sensory.ecosystem_dataset import (
    DEFAULT_ECOSYSTEM_DATA_PATH,
    DEFAULT_ECOSYSTEM_SCHEMA_PATH,
    ECOSYSTEM_SCHEMA_VERSION,
    EXPECTED_ACCESS_TIER_IDS,
    EXPECTED_ACTUATION_MODALITY_COUNT,
    EXPECTED_SEGMENT_COUNT,
    EXPECTED_SENSING_MODALITY_COUNT,
    MIN_MANUFACTURER_COUNT,
    load_ecosystem_dataset,
)
from tools.public_sensory_content import INTERFACE_SPECS, MANUFACTURER_LINKS

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceInfo, DeviceType, IntegrationStatus


def test_ecosystem_dataset_and_payload_validate_against_draft_2020_12_schema() -> None:
    """Curated JSON and projected payload match Draft 2020-12 schema and catalogue truth."""

    schema = json.loads(DEFAULT_ECOSYSTEM_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)

    dataset = load_ecosystem_dataset(DEFAULT_ECOSYSTEM_DATA_PATH)
    curated_schema = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/curatedDataset",
    }
    Draft202012Validator(curated_schema).validate(dataset)

    payload = build_ecosystem_payload()
    Draft202012Validator(schema).validate(payload)

    assert payload["schema"] == ECOSYSTEM_SCHEMA_VERSION
    assert "two_wall_governance" not in payload
    counts = cast(dict[str, Any], payload["summary_counts"])
    mfrs = cast(list[dict[str, Any]], payload["manufacturers"])
    assert counts["total_manufacturers"] == len(mfrs) == 154
    assert counts["total_manufacturers"] >= MIN_MANUFACTURER_COUNT
    assert counts["total_segments"] == EXPECTED_SEGMENT_COUNT
    assert counts["sensing_modalities"] == EXPECTED_SENSING_MODALITY_COUNT
    assert counts["actuation_modalities"] == EXPECTED_ACTUATION_MODALITY_COUNT
    assert counts["in_sensory_scope"] + counts["excluded_boundary"] == len(mfrs)
    assert counts["excluded_boundary"] == 35
    assert sum(counts["by_access_tier"].values()) == len(mfrs)

    linked = {dt for entry in mfrs for dt in entry["catalog_device_types"]}
    assert {dt.value for dt in MANUFACTURER_LINKS} <= linked

    for entry in mfrs:
        if entry["access_tier"] == "works_today":
            has_adapter = any(
                DEVICE_CATALOG[DeviceType(dt)].integration
                is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
                for dt in entry["catalog_device_types"]
            )
            assert has_adapter or entry.get("runtime_capability") in {
                "webhid_runtime",
                "webaudio_runtime",
            }


def test_decoder_without_browser_controls_does_not_offer_live_measurements() -> None:
    """The directory and the ECG guide must describe the same limit as the catalogue."""
    payload = build_ecosystem_payload()
    rows = cast(list[dict[str, Any]], payload["manufacturers"])
    vendor = next(row for row in rows if row["id"] == "movesense")
    assert vendor["catalog_device_types"] == ["movesense_hr2", "movesense_flash"]
    assert vendor["access_tier"] == "planned_sdk_oauth"
    assert "GSP browser pairing is unavailable" in vendor["qualification_note"]
    modalities = cast(list[dict[str, Any]], payload["sensing_modalities"])
    ecg = next(row for row in modalities if row["site_id"] == "chest-ecg")
    assert "Movesense HR2 and Flash have a decoder only" in ecg["boundary_note"]


def test_saved_imports_advertise_only_supported_readings() -> None:
    """Connectors import selected records without streaming raw sensor data."""
    rows = cast(list[dict[str, Any]], build_ecosystem_payload()["manufacturers"])
    for vendor, kind, readings in (
        ("oura-health", "oura_ring", {"Heart rate", "Steps", "Sleep duration", "Breathing rate"}),
        (
            "whoop",
            "whoop_band",
            {
                "Resting heart rate",
                "HRV (RMSSD)",
                "Sleep duration",
                "Breathing rate",
                "Workout duration",
            },
        ),
        (
            "withings",
            "withings",
            {"Body mass", "Heart rate", "Steps", "Sleep duration", "Sleep score", "Breathing rate"},
        ),
    ):
        row = next(item for item in rows if item["id"] == vendor)
        assert row["catalog_device_types"] == [kind]
        assert row["site_ids"] == ["wrist-wearables"]
        assert row["transports"] == ["Cloud OAuth"]
        assert row["access_tier"] == "works_today"
        assert set(row["modalities"]) == readings
        assert "No live stream" in row["qualification_note"]
        assert "unverified" in row["qualification_note"]


def test_fitbit_import_is_separate_from_local_sensor_streams() -> None:
    """Google Health provides historical records without a live Fitbit transport."""
    payload = build_ecosystem_payload()
    rows = cast(list[dict[str, Any]], payload["manufacturers"])
    fitbit = next(row for row in rows if row["id"] == "google-fitbit")
    assert fitbit["catalog_device_types"] == ["fitbit"]
    assert fitbit["site_ids"] == ["wrist-wearables"]
    assert fitbit["access_tier"] == "works_today"
    assert fitbit["transports"] == ["Cloud OAuth"]
    assert set(fitbit["modalities"]) == {"Heart rate", "HRV (RMSSD)", "Sleep duration", "Steps"}
    assert "No live stream" in fitbit["qualification_note"]
    assert not DEVICE_CATALOG[DeviceType.FITBIT].server_connectable


def test_emotibit_recordings_do_not_advertise_live_sensors() -> None:
    """Other adapters remain available independently of EmotiBit playback."""
    payload = build_ecosystem_payload()
    rows = cast(list[dict[str, Any]], payload["manufacturers"])
    board = next(row for row in rows if row["id"] == "emotibit")
    assert board["access_tier"] == "planned_sdk_oauth"
    assert "playback" in board["qualification_note"]
    assert not DEVICE_CATALOG[DeviceType.EMOTIBIT].server_connectable
    modalities = cast(list[dict[str, Any]], payload["sensing_modalities"])
    by_id = {row["id"]: row for row in modalities}
    assert "Polar Verity Sense" in by_id["peripheral-ppg-mod"]["boundary_note"]
    for key in (
        "peripheral-ppg-mod",
        "imu-kinematics-mod",
        "palmar-eda-mod",
        "thermal-metabolic-mod",
    ):
        assert by_id[key]["status"] == "works_today"
        assert "disabled" in by_id[key]["boundary_note"]


def test_local_board_manufacturers_and_sensor_sites_match_each_adapter() -> None:
    """Check individual board modes independently of the manufacturer's broader product line."""
    payload = build_ecosystem_payload()
    rows = cast(list[dict[str, Any]], payload["manufacturers"])
    shared_inputs = {"scalp-eeg", "surface-emg", "chest-ecg"}
    muse_sites = {"scalp-eeg", "head-imu"}
    expected = {
        DeviceType.NEUROPAWN_KNIGHT: ("neuropawn", {"scalp-eeg"}),
        DeviceType.NEUROPAWN_KNIGHT_IMU: ("neuropawn", {"scalp-eeg"}),
        DeviceType.ENOPHONE: ("enophone-mindset", {"scalp-eeg"}),
        DeviceType.CALLIBRI_EEG: ("brainbit", {"scalp-eeg"}),
        DeviceType.CALLIBRI_EMG: ("brainbit", {"surface-emg"}),
        DeviceType.CALLIBRI_ECG: ("brainbit", {"chest-ecg"}),
        DeviceType.MENTALAB_EXPLORE_4: ("mentalab", shared_inputs),
        DeviceType.MENTALAB_EXPLORE_8: ("mentalab", shared_inputs),
        DeviceType.MENTALAB_EXPLORE_PLUS_8: ("mentalab", shared_inputs),
        DeviceType.MENTALAB_EXPLORE_PLUS_32: ("mentalab", shared_inputs),
        DeviceType.FREEEEG32: ("freeeeg32-neuroidss", shared_inputs),
        DeviceType.FREEEEG128: ("freeeeg32-neuroidss", shared_inputs),
        DeviceType.IRONBCI_32: ("pieeg", shared_inputs),
        DeviceType.MUSE_2016: ("interaxon-muse", muse_sites),
        DeviceType.MUSE_2016_BLED: ("interaxon-muse", muse_sites),
        DeviceType.MUSE_S_BLED: ("interaxon-muse", muse_sites),
        DeviceType.MUSE_2_BLED: ("interaxon-muse", muse_sites),
    }
    for device, (vendor_id, site_ids) in expected.items():
        matches = [row for row in rows if device.value in row["catalog_device_types"]]
        assert [row["id"] for row in matches] == [vendor_id]
        assert matches[0]["access_tier"] == "works_today"
        info = DEVICE_CATALOG[device]
        assert info.brainflow_connectable
        assert info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        assert {site.id for site in INTERFACE_SPECS if device in site.catalog_devices} == site_ids
        assert site_ids <= set(matches[0]["site_ids"])

    # IronBCI32 accounts for the vendor's adapter. PiEEG-8 is still blocked.
    vendors = [row for row in rows if "pieeg" in row["catalog_device_types"]]
    assert [row["id"] for row in vendors] == ["pieeg"]
    assert "loses EEG polarity" in vendors[0]["qualification_note"]
    assert not DEVICE_CATALOG[DeviceType.PIEEG].server_connectable
    sites = [s.id for s in INTERFACE_SPECS if DeviceType.PIEEG in s.catalog_devices]
    assert sites == ["scalp-eeg"]

    eego = next(row for row in rows if row["id"] == "ant-neuro")
    models = {device for device in DeviceType if device.value.startswith("ant_neuro_ee_")}
    assert len(models) == 14
    assert set(eego["catalog_device_types"]) == {device.value for device in models}
    assert eego["access_tier"] == "planned_sdk_oauth"
    assert eego["site_ids"] == ["scalp-eeg"]
    for model in models:
        assert not DEVICE_CATALOG[model].server_connectable
        assigned_sites = [site.id for site in INTERFACE_SPECS if model in site.catalog_devices]
        assert assigned_sites == ["scalp-eeg"]

    vendor = next(row for row in rows if row["id"] == "oymotion")
    assert vendor["access_tier"] == "planned_sdk_oauth"
    assert vendor["site_ids"] == ["surface-emg", "scalp-eeg", "chest-ecg"]
    assert vendor["modalities"] == ["Surface EMG", "EEG", "ECG"]
    assert set(vendor["catalog_device_types"]) == {
        "gforce_pro",
        "gforce_dual",
        "synchroni_trio",
        "synchroni_octo",
        "ob5000max",
        "synchroni_neo",
        "synchroni_uno",
        "ob3000",
    }
    for info in DEVICE_CATALOG.values():
        if 58 <= info.board_id <= 63:
            assert info.brainflow_replayable and not info.server_connectable
            assigned = {
                site.id for site in INTERFACE_SPECS if info.device_type in site.catalog_devices
            }
            assert assigned == (
                {"scalp-eeg", "chest-ecg"} if info.board_id in (58, 59, 63) else {"scalp-eeg"}
            )
    for model in (DeviceType.GFORCE_PRO, DeviceType.GFORCE_DUAL):
        assert not DEVICE_CATALOG[model].server_connectable
        sites = [s.id for s in INTERFACE_SPECS if model in s.catalog_devices]
        assert sites == ["surface-emg"]

    modalities = cast(list[dict[str, Any]], payload["sensing_modalities"])
    semg = next(mod for mod in modalities if mod["id"] == "semg-mod")
    assert semg["site_id"] == "surface-emg"
    assert semg["status"] == "works_today"


def test_loader_and_validator_reject_malformed_json_seat_ids_and_structure_drift(
    tmp_path: Path,
) -> None:
    """Strict JSON loader, vendor-free seat-id guard, disclaimers, tiers, and counts fail."""

    # Strict JSON loader rejects non-JSON constants, duplicate keys, non-objects, and extra keys.
    nan_file = tmp_path / "nan.json"
    nan_file.write_text('{"schema": NaN}', encoding="utf-8")
    with pytest.raises(ValueError, match="non-JSON numeric constant"):
        load_ecosystem_dataset(nan_file)

    dup_file = tmp_path / "dup.json"
    dup_file.write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        load_ecosystem_dataset(dup_file)

    arr_file = tmp_path / "arr.json"
    arr_file.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a JSON object"):
        load_ecosystem_dataset(arr_file)

    bad_keys_file = tmp_path / "keys.json"
    bad_keys_file.write_text('{"schema": "fluctara.sensory-ecosystem.v1"}', encoding="utf-8")
    with pytest.raises(ValueError, match="dataset keys drifted"):
        load_ecosystem_dataset(bad_keys_file)

    # Non-sequence manufacturers/segments inside curated file fail closed inside build_ecosystem.
    malformed_mfrs = tmp_path / "malformed_mfrs.json"
    malformed_mfrs.write_text(
        json.dumps(
            {
                "schema": ECOSYSTEM_SCHEMA_VERSION,
                "access_tiers": [],
                "segments": "bad",
                "manufacturers": "bad",
                "sensing_modalities": [],
                "actuation_modalities": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="access_tiers drifted"):
        build_ecosystem_payload(data_path=malformed_mfrs)

    # Non-mapping or unknown-tier rows inside manufacturers fail closed cleanly during build.
    base_data = load_ecosystem_dataset()
    bad_row_data = copy.deepcopy(base_data)
    cast(list[Any], bad_row_data["manufacturers"])[0] = "not-a-dict"
    cast(list[Any], bad_row_data["manufacturers"])[1]["access_tier"] = "unknown"
    bad_row_file = tmp_path / "bad_row.json"
    bad_row_file.write_text(json.dumps(bad_row_data), encoding="utf-8")
    with pytest.raises(ValueError, match="must be a mapping"):
        build_ecosystem_payload(data_path=bad_row_file)

    base = build_ecosystem_payload()

    extra_top = copy.deepcopy(base)
    extra_top["unexpected"] = True
    with pytest.raises(ValueError, match="ecosystem keys drifted"):
        validate_ecosystem_payload(extra_top)

    bad_schema = copy.deepcopy(base)
    bad_schema["schema"] = "wrong.v0"
    with pytest.raises(ValueError, match="ecosystem.schema"):
        validate_ecosystem_payload(bad_schema)

    bad_disc = copy.deepcopy(base)
    bad_disc["disclaimer"] = "Missing required boundary text."
    with pytest.raises(ValueError, match="ecosystem.disclaimer"):
        validate_ecosystem_payload(bad_disc)

    # Reject internal planning codes, synthetic vendor-free seat IDs, and unapproved wall tokens.
    for leak_token in ("See T0.99.", "Ref seat-0123abcd.", "Wall 2 enclave."):
        leaked = copy.deepcopy(base)
        leaked["disclaimer"] = f"{base['disclaimer']} {leak_token}"
        with pytest.raises(ValueError, match="prohibited internal code"):
            validate_ecosystem_payload(leaked)

    for field, value, match in (
        ("access_tiers", "bad", "access_tiers must be a sequence"),
        ("access_tiers", [{"id": "works_today"}], "access_tiers drifted"),
        ("segments", [{"id": "only-one"}], f"all {EXPECTED_SEGMENT_COUNT} segments"),
        ("manufacturers", "bad", f"at least {MIN_MANUFACTURER_COUNT}"),
        ("manufacturers", [], f"at least {MIN_MANUFACTURER_COUNT}"),
    ):
        mutated = copy.deepcopy(base)
        mutated[field] = value
        with pytest.raises(ValueError, match=match):
            validate_ecosystem_payload(mutated)

    missing_link = copy.deepcopy(base)
    for row in cast(list[dict[str, Any]], missing_link["manufacturers"]):
        if row["id"] == "openbci":
            row["catalog_device_types"] = []
            row["runtime_capability"] = "webhid_runtime"
    with pytest.raises(ValueError, match="omits catalogued manufacturer devices"):
        validate_ecosystem_payload(missing_link)

    drifted_counts = copy.deepcopy(base)
    cast(dict[str, Any], drifted_counts["summary_counts"])["total_manufacturers"] = 999
    with pytest.raises(ValueError, match="summary_counts drifted"):
        validate_ecosystem_payload(drifted_counts)


def test_validate_ecosystem_enforces_manufacturer_truthfulness_and_exclusion_boundaries() -> None:
    """Every manufacturer validation branch and excluded-boundary refusal fires cleanly."""

    base = build_ecosystem_payload()

    def _mutate_first(fn: Any, *, target_id: str = "openbci") -> dict[str, Any]:
        copied = copy.deepcopy(base)
        mfrs = cast(list[dict[str, Any]], copied["manufacturers"])
        for idx, item in enumerate(mfrs):
            if item["id"] == target_id:
                fn(mfrs, idx)
                break
        return copied

    bad_type = _mutate_first(lambda mfrs, idx: mfrs.__setitem__(idx, "not-a-dict"))
    with pytest.raises(ValueError, match="must be a mapping"):
        validate_ecosystem_payload(bad_type)

    bad_mfr_keys = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("extra", 1))
    with pytest.raises(ValueError, match="manufacturer keys invalid"):
        validate_ecosystem_payload(bad_mfr_keys)

    dup = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("id", "polar-electro"))
    with pytest.raises(ValueError, match="duplicate or empty"):
        validate_ecosystem_payload(dup)

    bad_seg = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("segment", "unknown-seg"))
    with pytest.raises(ValueError, match="unknown segment"):
        validate_ecosystem_payload(bad_seg)

    bad_tier = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("access_tier", "vip"))
    with pytest.raises(ValueError, match="unknown access_tier"):
        validate_ecosystem_payload(bad_tier)

    no_sites = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("site_ids", []))
    with pytest.raises(ValueError, match="at least one site_id"):
        validate_ecosystem_payload(no_sites)

    bad_site = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("site_ids", ["bogus-site"]))
    with pytest.raises(ValueError, match="unknown site_id"):
        validate_ecosystem_payload(bad_site)

    no_mods = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("modalities", []))
    with pytest.raises(ValueError, match="at least one modality"):
        validate_ecosystem_payload(no_mods)

    no_note = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("qualification_note", "   "))
    with pytest.raises(ValueError, match="missing qualification_note"):
        validate_ecosystem_payload(no_note)

    fake_qual = _mutate_first(
        lambda mfrs, idx: mfrs[idx].__setitem__("qualification_note", "Hardware qualified!")
    )
    with pytest.raises(ValueError, match="unverified hardware qualification"):
        validate_ecosystem_payload(fake_qual)

    promoted_tms = _mutate_first(
        lambda mfrs, idx: mfrs[idx].__setitem__("access_tier", "open_bridge"),
        target_id="magventure",
    )
    with pytest.raises(ValueError, match="excluded_boundary"):
        validate_ecosystem_payload(promoted_tms)

    promoted_ecog = _mutate_first(
        lambda mfrs, idx: mfrs[idx].__setitem__("modalities", ["ECoG"]),
        target_id="gtec-medical",
    )
    with pytest.raises(ValueError, match="excluded_boundary"):
        validate_ecosystem_payload(promoted_ecog)

    bad_dts = _mutate_first(lambda mfrs, idx: mfrs[idx].__setitem__("catalog_device_types", "bad"))
    with pytest.raises(ValueError, match="catalog_device_types must be a sequence"):
        validate_ecosystem_payload(bad_dts)

    repeated = _mutate_first(
        lambda mfrs, idx: mfrs[idx]["catalog_device_types"].append("callibri_eeg"),
        target_id="brainbit",
    )
    with pytest.raises(ValueError, match="repeats DeviceType"):
        validate_ecosystem_payload(repeated)

    trimmed_catalog: dict[DeviceType, DeviceInfo] = {
        k: v for k, v in DEVICE_CATALOG.items() if k is not DeviceType.OPENBCI_CYTON
    }
    with pytest.raises(ValueError, match="unknown DeviceType"):
        validate_ecosystem_payload(base, catalog=trimmed_catalog)

    fake_works = _mutate_first(
        lambda mfrs, idx: mfrs[idx].__setitem__("access_tier", "works_today"),
        target_id="mendi",
    )
    with pytest.raises(ValueError, match="cannot claim works_today"):
        validate_ecosystem_payload(fake_works)

    assert len(EXPECTED_ACCESS_TIER_IDS) == 4


def test_validate_ecosystem_enforces_modality_taxonomy_invariants() -> None:
    """Sensing (34) and actuation (10) validators refuse drift, bad sites, and boundary leaks."""

    base = build_ecosystem_payload()

    wrong_count = copy.deepcopy(base)
    wrong_count["sensing_modalities"] = []
    with pytest.raises(ValueError, match="must contain 34 rows"):
        validate_ecosystem_payload(wrong_count)

    non_map = copy.deepcopy(base)
    cast(list[Any], non_map["actuation_modalities"])[0] = "bad"
    with pytest.raises(ValueError, match="must be a mapping"):
        validate_ecosystem_payload(non_map)

    bad_keys = copy.deepcopy(base)
    cast(list[dict[str, Any]], bad_keys["actuation_modalities"])[0]["extra"] = 1
    with pytest.raises(ValueError, match="modality keys drifted"):
        validate_ecosystem_payload(bad_keys)

    dup_mod = copy.deepcopy(base)
    acts = cast(list[dict[str, Any]], dup_mod["actuation_modalities"])
    acts[1]["id"] = acts[0]["id"]
    with pytest.raises(ValueError, match="duplicate or empty"):
        validate_ecosystem_payload(dup_mod)

    bad_kind = copy.deepcopy(base)
    cast(list[dict[str, Any]], bad_kind["actuation_modalities"])[0]["kind"] = "sensing"
    with pytest.raises(ValueError, match="kind mismatch"):
        validate_ecosystem_payload(bad_kind)

    bad_site = copy.deepcopy(base)
    cast(list[dict[str, Any]], bad_site["sensing_modalities"])[0]["site_id"] = "nowhere"
    with pytest.raises(ValueError, match="unknown site_id"):
        validate_ecosystem_payload(bad_site)

    bad_status = copy.deepcopy(base)
    cast(list[dict[str, Any]], bad_status["sensing_modalities"])[0]["status"] = "verified"
    with pytest.raises(ValueError, match="invalid status"):
        validate_ecosystem_payload(bad_status)

    leaked_mod = copy.deepcopy(base)
    for row in cast(list[dict[str, Any]], leaked_mod["actuation_modalities"]):
        if row["id"] == "investigational-neuromod-act":
            row["status"] = "planned"
    with pytest.raises(ValueError, match="excluded_boundary"):
        validate_ecosystem_payload(leaked_mod)


def test_openbci_electrodes_do_not_imply_optical_eye_tracking() -> None:
    """Shared electrical inputs provide voltage only."""
    payload = build_ecosystem_payload()
    rows = cast(list[dict[str, Any]], payload["manufacturers"])
    board = next(row for row in rows if row["id"] == "openbci")
    assert {"eyes-gaze", "surface-emg", "scalp-eeg", "chest-ecg"} <= set(board["site_ids"])
    assert "EOG" in board["modalities"]
    modalities = cast(list[dict[str, Any]], payload["sensing_modalities"])
    by_id = {row["id"]: row for row in modalities}
    assert (
        by_id["eog-mod"]["site_id"] == by_id["binocular-eye-tracking-mod"]["site_id"] == "eyes-gaze"
    )
    assert by_id["eog-mod"]["status"] == "works_today"
    assert by_id["binocular-eye-tracking-mod"]["status"] == "planned"
