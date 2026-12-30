# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the Addendum 4A sensory device guide module
"""Verify compatibility matrix, goal recommendations, qualification ladder, and research role."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from tools.public_sensory import build_lab_payload
from tools.public_sensory_content import (
    LOOP_SPECS,
    QualificationRecord,
)
from tools.public_sensory_guide import (
    DEVICE_REQUEST_HREF,
    DEVICE_REQUEST_MAILTO,
    GOAL_SPECS,
    IOS_BLE_WORKAROUND_NOTE,
    QUALIFICATION_RUNGS,
    build_compatibility_rows,
    build_device_directory,
    build_goals_payload,
    build_guide_payload,
    render_catalogue_controls_and_research_html,
    render_compatibility_and_goals_html,
    render_static_loop_buttons,
    resolve_qualification,
    validate_guide_payload,
)
from tools.public_sensory_site import (
    SensorySiteError,
    build_snapshot,
    render_html,
    validate_rendered_html,
    validate_snapshot,
)

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus

SENSORY_HTML = Path("docs/site/sensory/index.html")


def test_qualification_ladder_advances_data_driven_across_all_four_rungs() -> None:
    """Every implemented device starts at rung 1 today and upgrades cleanly from records."""
    assert len(QUALIFICATION_RUNGS) == 4
    polar = DEVICE_CATALOG[DeviceType.POLAR_H10]
    sim = DEVICE_CATALOG[DeviceType.SYNTHETIC_EEG]
    planned = DEVICE_CATALOG[DeviceType.GARMIN]

    # Default empty records: implemented -> rung 1, simulated & planned -> rung 0.
    r1 = resolve_qualification(polar, {})
    assert r1["rung"] == 1 and r1["stage_id"] == "adapter_implemented"
    assert resolve_qualification(sim, {})["stage_id"] == "simulated"
    assert resolve_qualification(planned, {})["stage_id"] == "not_integrated"

    # Rung 2: unit received.
    r2 = resolve_qualification(
        polar,
        {DeviceType.POLAR_H10: QualificationRecord(unit_received_date="2026-12-10")},
    )
    assert r2["rung"] == 2 and r2["stage_id"] == "unit_received"
    assert r2["unit_received_date"] == "2026-12-10"

    # Rung 3: record published (not yet signed off as qualified).
    r3 = resolve_qualification(
        polar,
        {
            DeviceType.POLAR_H10: QualificationRecord(
                unit_received_date="2026-12-10",
                record_url="/evidence/polar-h10/",
                qualified=False,
            )
        },
    )
    assert r3["rung"] == 3 and r3["stage_id"] == "record_published"

    # Rung 4: hardware qualified with published record.
    r4 = resolve_qualification(
        polar,
        {
            DeviceType.POLAR_H10: QualificationRecord(
                unit_received_date="2026-12-10",
                record_url="/evidence/polar-h10/",
                evidence_sha256="a" * 64,
                qualified=True,
            )
        },
    )
    assert r4["rung"] == 4 and r4["stage_id"] == "hardware_qualified"


@pytest.mark.parametrize(
    ("url", "digest", "expected"),
    [
        ("/reliability/#fixture", None, 3),
        ("/reliability/#fixture", "a" * 63, 3),
        ("/reliability/#fixture", "a" * 64 + "\n", 3),
        ("/reliability/#fixture", "a" * 64, 4),
        ("https://fluctara.com/reliability/#fixture", "1" * 64, 4),
        ("http://example.invalid/record", "1" * 64, 2),
        ("//example.invalid/record", "1" * 64, 2),
        ("https://", "1" * 64, 2),
        ("https://[invalid", "1" * 64, 2),
        (" /reliability/", "1" * 64, 2),
    ],
)
def test_guide_and_lab_require_the_same_evidence(
    url: str, digest: str | None, expected: int
) -> None:
    """A qualification flag alone cannot turn a published link into a verified record."""
    snapshot = build_snapshot()
    sites = snapshot["interfaces"]
    loops = snapshot["loops"]
    assert isinstance(sites, list) and isinstance(loops, list)
    records = {
        DeviceType.POLAR_H10: QualificationRecord(
            unit_received_date="2026-12-10",
            record_url=url,
            qualified=True,
            evidence_sha256=digest,
        )
    }
    guide = build_guide_payload(DEVICE_CATALOG, sites, loops, records=records)
    lab = build_lab_payload(DEVICE_CATALOG, sites, loops, records=records)
    directory = guide["device_directory"]
    dossiers = lab["qualification_dossiers"]
    assert isinstance(directory, list) and isinstance(dossiers, dict)
    row = next(item for item in directory if item["device_type"] == "polar_h10")
    qualification = row["qualification"]
    dossier = dossiers["polar_h10"]
    assert qualification["rung"] == dossier["rung"] == expected
    assert qualification["record_url"] == (url if expected >= 3 else None)
    assert dossier["verified"] is (expected == 4)
    assert (dossier["measured"] is not None) is (expected == 4)
    validate_guide_payload(guide, DEVICE_CATALOG, records=records)
    assert (
        "Every implemented adapter sits at rung 1"
        not in render_catalogue_controls_and_research_html(guide)
    )


def test_export_refuses_a_guide_promotion_without_a_record() -> None:
    """An edited directory row cannot upgrade a physical claim in the public map."""
    snapshot = build_snapshot()
    guide = snapshot["guide"]
    assert isinstance(guide, dict)
    directory = guide["device_directory"]
    row = next(item for item in directory if item["device_type"] == "synthetic_eeg")
    row["qualification"].update(rung=4, stage_id="hardware_qualified")
    with pytest.raises(SensorySiteError, match="qualification"):
        validate_snapshot(snapshot)


def test_compatibility_matrix_and_goals_recommend_only_working_devices() -> None:
    """Browser compatibility rows reflect catalogue counts and goals never recommend planned."""
    rows = build_compatibility_rows(DEVICE_CATALOG)
    by_transport = {str(r["transport"]): r for r in rows}
    assert by_transport["web_bluetooth"]["safari_ios"] == "No"
    assert by_transport["web_bluetooth"]["chromium_desktop"] == "Yes"
    assert by_transport["web_serial"]["firefox"] == "Desktop 151+"
    assert by_transport["web_hid"]["catalog_devices"] == 0
    assert int(str(by_transport["brainflow_local"]["implemented_devices"])) >= 6

    snapshot = build_snapshot()
    guide = snapshot["guide"]
    assert isinstance(guide, Mapping)
    directory = guide["device_directory"]
    goals = guide["goals"]
    assert isinstance(directory, Sequence) and isinstance(goals, Sequence)
    assert len(directory) == len(DEVICE_CATALOG)
    assert len(goals) == len(GOAL_SPECS)

    by_dt = {str(d["device_type"]): d for d in directory if isinstance(d, Mapping)}
    for goal in goals:
        assert isinstance(goal, Mapping)
        recs = goal["recommended"]
        planned = goal["planned"]
        assert isinstance(recs, Sequence) and isinstance(planned, Sequence)
        for dt_val in recs:
            assert by_dt[str(dt_val)]["public_status"] == "works_today"
            assert DEVICE_CATALOG[DeviceType(str(dt_val))].integration is (
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            )
        for dt_val in planned:
            assert by_dt[str(dt_val)]["public_status"] == "planned"

    emotibit = by_dt["emotibit"]
    assert emotibit["site_ids"] == ["wrist-emotibit"]
    assert emotibit["platforms"] == ["Local desktop host (live connection disabled)"]
    assert emotibit["integration"] == "not_integrated"
    assert emotibit["public_status"] == "planned"
    assert emotibit["loops"] == []
    assert emotibit["qualification"]["rung"] == 0
    assert "disabled" in emotibit["qualification"]["label"]
    local_note = by_transport["brainflow_local"]["note"]
    assert isinstance(local_note, str)
    assert "EmotiBit" not in local_note
    assert all("emotibit" not in goal["recommended"] for goal in goals)
    skin = next(goal for goal in goals if goal["id"] == "skin-temp-eda")
    assert "emotibit" in skin["planned"]
    assert "shimmer3_gsr_plus" in skin["recommended"]

    assert "fresh Google OAuth consent" in by_dt["fitbit"]["detail"]
    breathing = next(g for g in goals if g["id"] == "hrv-breath")
    for kind, provider in (
        ("fitbit", "Google Health"),
        ("oura_ring", "Oura"),
        ("whoop_band", "WHOOP"),
        ("withings", "Withings"),
    ):
        imported = by_dt[kind]
        assert imported["site_ids"] == ["wrist-wearables"]
        assert imported["transports"] == ["cloud_oauth"]
        assert imported["platforms"] == [f"{provider} (cloud import)"]
        assert imported["public_status"] == "works_today"
        assert imported["integration"] == "adapter_implemented_unqualified"
        assert imported["qualification"]["rung"] == 1
        assert "No live device stream" in imported["detail"]
        assert imported["loops"] == []
        for goal in (skin, breathing):
            assert goal["id"] not in imported["goals"]
            assert kind not in goal["recommended"]
            assert kind not in goal["planned"]
    for kind in ("polar_h10", "polar_verity"):
        assert by_dt[kind]["platforms"] == [
            "Chromium desktop",
            "Chrome Android",
            "Polar AccessLink (saved records only)",
        ]
    assert by_dt["garmin"]["platforms"] == ["Planned (cloud OAuth)"]
    assert by_dt["garmin"]["public_status"] == "planned"
    assert by_transport["web_bluetooth"]["implemented_devices"] == 8
    for kind in ("movesense_hr2", "movesense_flash"):
        entry = by_dt[kind]
        assert entry["public_status"] == "planned"
        assert entry["platforms"] == ["Web Bluetooth (planned)"]
        assert entry["loops"] == []
        assert entry["qualification"]["stage_id"] == "not_integrated"
        assert "GSP browser pairing is unavailable" in entry["detail"]
        assert "Python decoder only" in entry["manufacturer"]["model_note"]
        assert all(kind not in goal["recommended"] for goal in goals)

    for model, channels, placement in (("gforce_pro", 8, "Arm"), ("gforce_dual", 2, "Wrist")):
        item = by_dt[model]
        assert item["modality_label"] == "Surface EMG"
        assert item["site_ids"] == ["surface-emg"]
        assert item["platforms"] == ["Windows (planned)"]
        assert item["loops"] == []
        assert item["qualification"]["stage_id"] == "not_integrated"
        note = item["manufacturer"]["model_note"]
        assert placement in note and f"{channels} surface EMG channels" in note
        assert "Recording and playback are unavailable" in note
    for name in (
        "synchroni_trio",
        "synchroni_octo",
        "ob5000max",
        "synchroni_neo",
        "synchroni_uno",
        "ob3000",
    ):
        entry = by_dt[name]
        assert entry["public_status"] == "planned"
        assert entry["loops"] == []
        assert entry["platforms"] == ["Local desktop host (file replay only)"]
        assert entry["site_ids"] == (
            ["scalp-eeg", "chest-ecg"]
            if name in {"synchroni_trio", "synchroni_octo", "ob3000"}
            else ["scalp-eeg"]
        )
        assert "Live connection disabled" in entry["detail"]
    pieeg = by_dt["pieeg"]
    assert pieeg["site_ids"] == ["scalp-eeg"]
    assert pieeg["platforms"] == ["Raspberry Pi (planned)"]
    assert pieeg["loops"] == []
    assert pieeg["qualification"]["stage_id"] == "not_integrated"
    research = next(g for g in goals if g["id"] == "eeg-research")
    eego = {key for key in by_dt if key.startswith("ant_neuro_ee_")}
    assert len(eego) == 14
    assert eego <= set(research["planned"])
    assert eego.isdisjoint(research["recommended"])
    for key in eego:
        item = by_dt[key]
        assert item["site_ids"] == ["scalp-eeg"]
        assert item["platforms"] == ["Windows (planned)", "Linux (planned)"]
        assert item["loops"] == []
        assert item["qualification"]["stage_id"] == "not_integrated"
        assert "volts or ohms" in item["manufacturer"]["model_note"]
    assert "eight bipolar" in by_dt["ant_neuro_ee_410"]["manufacturer"]["model_note"]
    assert "pieeg" in research["planned"]
    assert "pieeg" not in research["recommended"]

    # Device -> loop linkage includes SWS PLAS for EEG and 0.1 Hz RSA for Polar H10.
    polar_loops = [str(lp["id"]) for lp in by_dt["polar_h10"]["loops"]]
    assert "rsa-01hz" in polar_loops and "server-macro" in polar_loops
    cyton_loops = [str(lp["id"]) for lp in by_dt["openbci_cyton"]["loops"]]
    assert "sws-plas" in cyton_loops and "theta-gamma" in cyton_loops

    # Synthetic devices map cleanly as synthetic with no goal recommendations.
    assert by_dt["synthetic_eeg"]["manufacturer_name"] == "Synthetic (test signal)"
    assert by_dt["generic_ble_hr"]["manufacturer_name"] == "Open protocol (vendor-neutral)"
    assert by_dt["synthetic_eeg"]["goals"] == []
    # Even if a non-working synthetic entry carried a goal tag, it is never recommended or planned.
    synth_goals = build_goals_payload(
        [{"device_type": "synthetic_eeg", "public_status": "synthetic", "goals": ["eeg-research"]}]
    )
    assert all(g["recommended"] == [] and g["planned"] == [] for g in synth_goals)


def test_device_directory_handles_actuation_output_loop_role() -> None:
    """Devices mapped to a loop target site receive the 'Acts output' loop role."""
    snapshot = build_snapshot()
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    custom_loops = [
        {
            "id": "tactile-loop",
            "name": "Tactile Out",
            "from": "chest-ecg",
            "to": "wrist-apollo",
            "gate": "Gate: somatic check",
        }
    ]
    directory = build_device_directory(DEVICE_CATALOG, interfaces, custom_loops)
    by_dt = {str(d["device_type"]): d for d in directory}
    apollo_loops = by_dt["apollo_neuro"]["loops"]
    assert isinstance(apollo_loops, Sequence)
    assert apollo_loops[0]["role"] == "Acts output"


def test_guide_validation_and_static_anchors_refuse_every_violation() -> None:
    """Validator refuses non-working recommendations, drift, bad mailto, and missing anchors."""
    snapshot = build_snapshot()
    guide = snapshot["guide"]
    assert isinstance(guide, Mapping)

    with pytest.raises(SensorySiteError, match="guide must be a mapping"):
        validate_snapshot({**snapshot, "guide": "broken"})

    with pytest.raises(ValueError, match="device_directory must be a sequence"):
        validate_guide_payload({**guide, "device_directory": "bad"}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="every guide.device_directory entry"):
        validate_guide_payload({**guide, "device_directory": ["not-a-map"]}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="does not match DEVICE_CATALOG"):
        validate_guide_payload({**guide, "device_directory": []}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="guide.goals must be a non-empty sequence"):
        validate_guide_payload({**guide, "goals": []}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="every guide.goals entry"):
        validate_guide_payload({**guide, "goals": ["bad"]}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="recommended must be a sequence"):
        validate_guide_payload(
            {**guide, "goals": [{"id": "g1", "recommended": "polar_h10"}]},
            DEVICE_CATALOG,
        )

    bad_goal_rec = {
        **guide,
        "goals": [{"id": "hrv-breath", "recommended": ["garmin"], "planned": []}],
    }
    with pytest.raises(SensorySiteError, match="only works_today devices may be recommended"):
        validate_snapshot({**snapshot, "guide": bad_goal_rec})

    with pytest.raises(ValueError, match="confirmed mailto address"):
        validate_guide_payload(
            {**guide, "missing_device_mailto": "mailto:invented@example.invalid"},
            DEVICE_CATALOG,
        )

    assert guide["ios_ble_workaround_note"] == IOS_BLE_WORKAROUND_NOTE
    assert "Bluefy" in IOS_BLE_WORKAROUND_NOTE and "WebBLE" in IOS_BLE_WORKAROUND_NOTE
    assert "neither endorsed nor verified by Fluctara" in IOS_BLE_WORKAROUND_NOTE
    assert "server macro pacing" in IOS_BLE_WORKAROUND_NOTE
    assert "http://" not in IOS_BLE_WORKAROUND_NOTE and "https://" not in IOS_BLE_WORKAROUND_NOTE

    with pytest.raises(ValueError, match="explicit non-endorsement"):
        validate_guide_payload({**guide, "ios_ble_workaround_note": "Use Bluefy."}, DEVICE_CATALOG)

    # Static HTML contains every #<device-type>, #loop-<id>, compatibility, researchers, mailto.
    html = render_html(snapshot)
    assert DEVICE_REQUEST_HREF in html
    assert DEVICE_REQUEST_MAILTO in html
    assert html.index('id="compatibility"') < html.index('id="device-guide"')
    assert 'id="for-researchers"' in html and "BIDS-EEG v1.9.0" in html
    for dt in DEVICE_CATALOG:
        assert f'id="{dt.value}"' in html
    for loop in LOOP_SPECS:
        assert f'id="loop-{loop.id}"' in html

    # Missing static device anchor or loop anchor must be refused.
    without_dev_anchor = html.replace('id="polar_h10"', 'data-removed="polar_h10"', 1)
    with pytest.raises(SensorySiteError, match="missing static device anchor #polar_h10"):
        validate_rendered_html(without_dev_anchor)

    without_loop_anchor = html.replace('id="loop-sws-plas"', 'data-removed="loop-sws-plas"', 1)
    with pytest.raises(SensorySiteError, match="missing static loop anchor #loop-sws-plas"):
        validate_rendered_html(without_loop_anchor)

    # Direct renderer checks.
    assert "loop-sws-plas" in render_static_loop_buttons([lp.to_dict() for lp in LOOP_SPECS])
    assert "Which device do I need?" in render_compatibility_and_goals_html(guide)
    assert "Missing your device?" in render_catalogue_controls_and_research_html(guide)

    # Empty interfaces skip branch when catalogue entries are omitted.
    partial_guide = build_guide_payload(DEVICE_CATALOG, [], [lp.to_dict() for lp in LOOP_SPECS])
    assert partial_guide["device_directory"] == []


def test_shared_inputs_do_not_enable_interval_feedback() -> None:
    """An optional ECG voltage assignment supplies no beat interval evidence."""
    from tools.public_sensory_site import build_snapshot

    snapshot = build_snapshot()
    guide = snapshot["guide"]
    assert isinstance(guide, dict)
    models = {entry["device_type"]: entry for entry in guide["device_directory"]}
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, list)
    sites = {site["id"]: site for site in interfaces}
    assert sites["eyes-gaze"]["status_counts"] == {"works_today": 4, "simulated": 0, "planned": 1}
    for model in (
        "openbci_cyton",
        "openbci_cyton_daisy",
        "openbci_ganglion",
        "openbci_ganglion_native",
    ):
        item = models[model]
        assert item["primary_site_id"] == "scalp-eeg"
        assert set(item["site_ids"]) == {"scalp-eeg", "eyes-gaze", "chest-ecg", "surface-emg"}
        assert {loop["id"] for loop in item["loops"]} == {"sws-plas", "theta-gamma"}
        if model == "openbci_ganglion_native":
            assert item["transports"] == ["brainflow_local"]
        else:
            assert len(item["transports"]) > 1
        for site_id in item["site_ids"]:
            (entry,) = (d for d in sites[site_id]["devices"] if d["device_type"] == model)
            if site_id == "scalp-eeg":
                assert entry["transports"] == item["transports"]
            else:
                assert entry["secondary_modality"] is True
                assert entry["transports"] == ["brainflow_local"]
                assert "Browser" not in entry["detail"]
    for model in (
        "mentalab_explore_4",
        "mentalab_explore_8",
        "mentalab_explore_plus_8",
        "mentalab_explore_plus_32",
        "freeeeg32",
        "freeeeg128",
        "ironbci_32",
    ):
        item = models[model]
        assert item["site_ids"] == ["scalp-eeg", "chest-ecg", "surface-emg"]
        assert item["primary_site_id"] == "scalp-eeg"
        assert {loop["id"] for loop in item["loops"]} == {"sws-plas", "theta-gamma"}
    for model in (
        "mentalab_explore_4",
        "mentalab_explore_8",
        "mentalab_explore_plus_8",
        "mentalab_explore_plus_32",
        "freeeeg32",
        "freeeeg128",
        "callibri_eeg",
        "callibri_ecg",
        "callibri_emg",
        "ironbci_32",
        "pieeg",
    ):
        assert models[model]["price_class"] == "unknown"
    for model in ("neuropawn_knight", "neuropawn_knight_imu"):
        assert models[model]["site_ids"] == ["scalp-eeg"]
        assert models[model]["price_class"] == "unknown"
    assert models["callibri_ecg"]["loops"] == []
    assert models["callibri_emg"]["loops"] == []
    for model in ("muse_2016", "muse_2016_bled", "muse_s_bled", "muse_2_bled"):
        assert set(models[model]["site_ids"]) == {"scalp-eeg", "head-imu"}
        assert models[model]["transports"] == ["brainflow_local"]
