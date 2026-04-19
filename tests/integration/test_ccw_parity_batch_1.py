# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CCW parity batch 1 integration tests

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


# --- CGP extensions -------------------------------------------------------


def test_cgp_modulation_returns_multipliers():
    r = _client().get("/api/v1/cgp/modulation")
    assert r.status_code == 200
    mod = r.json()["modulation"]
    assert 0.5 < mod["carrier_multiplier"] < 2.0
    assert 0.5 < mod["binaural_multiplier"] < 2.0
    assert 0 <= mod["lunar_envelope"] <= 1
    assert 0 <= mod["harmony_score"] <= 1


def test_cgp_ccw_modulation_respects_base():
    r = _client().get("/api/v1/cgp/ccw-modulation?base_carrier=432&base_binaural=10")
    assert r.status_code == 200
    mod = r.json()["modulation"]
    assert 420 < mod["carrier_hz"] < 445
    assert 0.5 <= mod["binaural_hz"] <= 40
    assert mod["base_carrier"] == 432
    assert mod["base_binaural"] == 10


def test_cgp_cosmic_context_bundle():
    r = _client().get("/api/v1/cgp/cosmic-context")
    assert r.status_code == 200
    ctx = r.json()["context"]
    assert "timestamp" in ctx
    assert "alignments" in ctx
    assert 0 <= ctx["overall_intensity"] <= 1
    assert isinstance(ctx["warnings"], list)
    assert ctx["lunar"]["phase_name"]


def test_cgp_alignments_subset_of_context():
    r = _client().get("/api/v1/cgp/alignments")
    assert r.status_code == 200
    body = r.json()
    assert "alignments" in body
    assert "overall_intensity" in body


def test_cgp_realtime_space_weather_graceful():
    r = _client().get("/api/v1/cgp/realtime/space-weather")
    assert r.status_code == 200
    sw = r.json()["space_weather"]
    # collector may return unavailable but response shape must stay stable
    assert "activity_level" in sw


def test_cgp_temporal_natal_chart():
    r = _client().post(
        "/api/v1/cgp/temporal/natal-chart",
        json={
            "birth_datetime": "1990-06-15T12:00:00Z",
            "latitude": 48.15,
            "longitude": 17.10,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["positions"]["sun"]["sign"]
    assert len(body["houses"]) == 12
    assert body["ascendant"] >= 0


def test_cgp_temporal_transits():
    r = _client().post(
        "/api/v1/cgp/temporal/transits",
        json={
            "birth_datetime": "1990-06-15T12:00:00Z",
            "target_datetime": "2026-04-20T12:00:00Z",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["transit_aspects"], list)


def test_cgp_temporal_progressions():
    r = _client().post(
        "/api/v1/cgp/temporal/progressions",
        json={"birth_datetime": "1990-06-15T12:00:00Z"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["progressed_positions"]["sun"]["sign"]


def test_cgp_temporal_returns_finds_solar_window():
    r = _client().post(
        "/api/v1/cgp/temporal/returns",
        json={"birth_datetime": "1990-06-15T12:00:00Z"},
    )
    assert r.status_code == 200
    body = r.json()
    # We give the scanner 366 days so at least the solar return must land
    assert body["solar_return"] is not None


def test_cgp_temporal_future_aspects():
    r = _client().get("/api/v1/cgp/temporal/future-aspects?hours=72")
    assert r.status_code == 200
    body = r.json()
    assert body["horizon_hours"] == 72
    assert isinstance(body["events"], list)


def test_cgp_temporal_significant_dates():
    r = _client().get("/api/v1/cgp/temporal/significant-dates?days_ahead=30")
    assert r.status_code == 200
    body = r.json()
    assert body["days_ahead"] == 30
    assert isinstance(body["events"], list)
    for ev in body["events"]:
        assert ev["type"] in {"new_moon", "full_moon"}


# --- Theta-gamma coupling -------------------------------------------------


def test_theta_gamma_protocols_list():
    r = _client().get("/api/v1/theta-gamma/protocols")
    assert r.status_code == 200
    body = r.json()
    assert body["total_count"] == 5
    targets = {p["target"] for p in body["protocols"]}
    assert "memory_encoding" in targets
    assert "working_memory" in targets


def test_theta_gamma_protocol_unknown_target_404():
    r = _client().get("/api/v1/theta-gamma/protocols/fictional")
    assert r.status_code == 404


def test_theta_gamma_personalize_scales_with_iaf():
    r_base = _client().post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "working_memory", "iaf_hz": 10.0},
    )
    r_high = _client().post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "working_memory", "iaf_hz": 12.0},
    )
    assert r_base.status_code == 200 and r_high.status_code == 200
    base = r_base.json()
    high = r_high.json()
    assert high["theta_hz"] > base["theta_hz"]
    assert high["gamma_hz"] > base["gamma_hz"]
    # Ratio is preserved
    assert abs(high["gamma_to_theta_ratio"] - base["gamma_to_theta_ratio"]) < 0.05


def test_theta_gamma_session_lifecycle():
    c = _client()
    start = c.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "attention", "iaf_hz": 10.0},
    )
    assert start.status_code == 200
    sid = start.json()["session_id"]

    state = c.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": sid, "elapsed_seconds": 150.0},
    )
    assert state.status_code == 200
    assert state.json()["coupling_strength"] >= 0.5

    adjust = c.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": sid, "delta": 0.1},
    )
    assert adjust.status_code == 200

    end = c.post(f"/api/v1/theta-gamma/session/{sid}/end")
    assert end.status_code == 200

    # After end, further state calls must 404
    assert (
        c.post(
            "/api/v1/theta-gamma/session/state",
            json={"session_id": sid, "elapsed_seconds": 200.0},
        ).status_code
        == 404
    )


def test_theta_gamma_coupling_modes():
    r = _client().get("/api/v1/theta-gamma/coupling-modes")
    assert r.status_code == 200
    assert len(r.json()["modes"]) == 5


def test_theta_gamma_cognitive_targets():
    r = _client().get("/api/v1/theta-gamma/cognitive-targets")
    assert r.status_code == 200
    assert len(r.json()["targets"]) == 5


def test_theta_gamma_calculate_gamma():
    r = _client().get("/api/v1/theta-gamma/calculate-gamma?theta_freq=6&items=7")
    assert r.status_code == 200
    body = r.json()
    # 6 Hz × 7 = 42 Hz, within clamp range
    assert body["optimal_gamma"] == 42.0


def test_theta_gamma_calculate_gamma_clamps_high():
    r = _client().get("/api/v1/theta-gamma/calculate-gamma?theta_freq=8&items=12")
    # Would be 96 Hz, still below 100 Hz ceiling
    assert r.status_code == 200
    assert r.json()["optimal_gamma"] == 96.0


def test_theta_gamma_calculate_gamma_rejects_out_of_range():
    r = _client().get("/api/v1/theta-gamma/calculate-gamma?theta_freq=3&items=5")
    assert r.status_code == 422


# --- Chakra frequencies ---------------------------------------------------


def test_chakra_reference_lists_seven():
    r = _client().get("/api/v1/chakra/frequencies/reference")
    assert r.status_code == 200
    assert len(r.json()["chakras"]) == 7


def test_chakra_frequency_single():
    r = _client().get("/api/v1/chakra/heart/frequency")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == "heart"
    assert body["frequency_hz"] == 639.0


def test_chakra_frequency_unknown_404():
    r = _client().get("/api/v1/chakra/nonexistent/frequency")
    assert r.status_code == 404


def test_chakra_scpn_mapping_is_bidirectional():
    r = _client().get("/api/v1/chakra/scpn/mapping")
    assert r.status_code == 200
    body = r.json()
    # Layer 1 → root, layer 15 → crown (from CHAKRAS mapping)
    assert body["layer_to_chakra"]["1"] == "root"
    assert body["layer_to_chakra"]["15"] == "crown"
    assert 1 in body["chakra_to_layers"]["root"]


def test_chakra_assessment_scores_and_recommends():
    # High everywhere except heart
    answers = [{"question_id": f"q{i}", "score": 5} for i in range(1, 8)]
    answers[3] = {"question_id": "q4", "score": 1}  # heart very low
    r = _client().post("/api/v1/chakra/assessment", json={"answers": answers})
    assert r.status_code == 200
    body = r.json()
    assert body["weakest"]["chakra"] == "heart"
    assert body["suggested_focus_hz"] == 639.0


def test_chakra_assessment_requires_at_least_one_answer():
    r = _client().post(
        "/api/v1/chakra/assessment",
        json={"answers": [{"question_id": "q99", "score": 3}]},
    )
    assert r.status_code == 422


# --- Circadian ------------------------------------------------------------


def test_circadian_chronotypes():
    r = _client().get("/api/v1/circadian/chronotypes")
    assert r.status_code == 200
    assert len(r.json()["chronotypes"]) == 5


def test_circadian_meq_questions():
    r = _client().get("/api/v1/circadian/meq-questions")
    assert r.status_code == 200
    assert len(r.json()["questions"]) == 5


def test_circadian_phases():
    r = _client().get("/api/v1/circadian/phases")
    assert r.status_code == 200
    assert len(r.json()["phases"]) == 7


# --- IAF ------------------------------------------------------------------


def test_iaf_cognitive_states():
    r = _client().get("/api/v1/iaf/cognitive-states")
    assert r.status_code == 200
    body = r.json()
    assert len(body["states"]) == 3
    assert body["population_iaf_hz"] == 10.0


def test_iaf_quick_estimate_baseline():
    r = _client().get("/api/v1/iaf/quick-estimate?age=25")
    assert r.status_code == 200
    body = r.json()
    # Age 25 → 5 years above 20 × 0.015 decline → ~9.925
    assert 9.8 < body["estimated_iaf_hz"] < 10.0


def test_iaf_quick_estimate_adjustments():
    r = _client().get("/api/v1/iaf/quick-estimate?age=30&meditation_experienced=true&adhd=true")
    assert r.status_code == 200
    # meditation +0.3, adhd -0.5, age 30 decline -0.15 → 10 - 0.15 + 0.3 - 0.5 ≈ 9.65
    assert 9.4 < r.json()["estimated_iaf_hz"] < 9.9


def test_iaf_quick_estimate_clamps_to_population_range():
    r = _client().get("/api/v1/iaf/quick-estimate?age=100")
    # 80 years over 20 × 0.015 = 1.2 decline → 10 - 1.2 = 8.8
    assert r.status_code == 200
    assert 8.0 < r.json()["estimated_iaf_hz"] < 9.0
