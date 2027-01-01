# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensor and audio limits
"""Check what the Atlas sends to the browser against the underlying decisions."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest
from tools.public_sensory_site import build_snapshot, render_data_js

from fluctara.devices.cardiorespiratory.capnography import (
    CAPNOGRAPHY_DEVICE_PROFILES,
    HYPOCAPNIA_ETCO2_THRESHOLD_MMHG,
    evaluate_hypocapnia_guard,
)
from fluctara.devices.sensor_projector import MIN_ACTIVE_QUALITY, TIER1_MAX_PHASE_UNCERTAINTY_RAD


@pytest.fixture(scope="module")
def atlas() -> dict[str, Any]:
    """Decode the public script, including the catalogue and the loop animation data."""
    script = render_data_js(build_snapshot())
    data, _ = json.JSONDecoder().raw_decode(
        script.split("window.FLUCTARA_BODY_MAP = Object.freeze(", 1)[1]
    )
    assert isinstance(data, dict)
    return data


def test_supplied_readings_only_produce_advice_below_the_default(atlas: dict[str, Any]) -> None:
    """The comparison is strict and configurable, even for values that round to 30."""
    sites = {r["id"]: r for r in atlas["insets"]["regional_sites"]}
    nose = sites["nose-capnography"]
    threshold = HYPOCAPNIA_ETCO2_THRESHOLD_MMHG
    assert threshold == 30
    assert f"below the default threshold of {threshold:g} mmHg" in nose["summary"]
    assert "advisory limit" in nose["summary"]
    assert "does not control a device or prevent hyperventilation" in nose["summary"]
    assert "not a clinical capnograph or medical alarm" in nose["note"]

    below = math.nextafter(threshold, 0.0)
    low = evaluate_hypocapnia_guard(below, 8.0)
    assert low.guard_triggered and low.effective_bpm < low.requested_bpm
    assert not evaluate_hypocapnia_guard(threshold, 8.0).guard_triggered
    assert not evaluate_hypocapnia_guard(math.nextafter(threshold, math.inf), 8.0).guard_triggered
    assert not evaluate_hypocapnia_guard(below, 8.0, threshold_mmhg=below).guard_triggered
    assert evaluate_hypocapnia_guard(below, 3.0).effective_bpm == 3.0


def test_research_routes_and_ingredients(atlas: dict[str, Any]) -> None:
    """A calculation does not imply a working device or qualify an electrode solution."""
    sites = {r["id"]: r for r in atlas["insets"]["regional_sites"]}
    sensing = {m["site_id"]: m for m in atlas["ecosystem"]["sensing_modalities"]}
    nose = sites["nose-capnography"]
    capno = sensing[nose["id"]]
    assert capno["status"] == nose["status"] == "planned"
    assert "does not control a device" in capno["boundary_note"]
    assert {d["public_status"] for d in nose["devices"]} == {"planned"}
    assert {d["integration"] for d in nose["devices"]} == {"not_integrated"}
    assert {p.qualification_status for p in CAPNOGRAPHY_DEVICE_PROFILES} == {"NOT_INTEGRATED"}

    details = " ".join(d["detail"] for d in sites["hand-palmar-eda"]["devices"])
    assert "0.5% NaCl" in details and "isotonic" not in details.lower()


def test_simulated_signal_quality_and_timing_are_distinct(atlas: dict[str, Any]) -> None:
    """The example quality cutoff and interval between bursts are not engine limits."""
    demo = atlas["lab"]["loop_simulator"]
    assert demo["min_active_quality"] == MIN_ACTIVE_QUALITY
    assert demo["quality_admit_threshold"] > MIN_ACTIVE_QUALITY
    assert f"{demo['quality_admit_threshold']:.0%}" in demo["disclaimer"]
    assert demo["tier1_max_phase_uncertainty_rad"] == round(TIER1_MAX_PHASE_UNCERTAINTY_RAD, 4)
    loops = {loop["id"]: loop for loop in atlas["loops"]}
    for mode in ("sws-plas", "theta-gamma"):
        assert loops[mode]["max_latency_ms"] == demo["tier1_max_latency_ms"] == 40
        assert "Sensor to ear ≤ 40 ms" in loops[mode]["gate"]
        assert demo["loops"][mode]["refuses_a2dp"]
    assert "acoustic loopback < 40 ms when used" in loops["sws-plas"]["gate"]
    rhythm = atlas["loop_choreography"]["rhythm"]["sws-plas"]
    assert f"{rhythm['pulses']['latency_ms']} ms after the decision" in rhythm["caption"]
    assert f"{rhythm['pulses']['burst_gap_ms']} ms later" in rhythm["caption"]
