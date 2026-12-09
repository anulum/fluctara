# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Temporal Immersive
"""Tests for the temporal analyzer and immersive suite."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np
import pytest

import fluctara.immersive.suite as suite_module
from fluctara.immersive.immersive_audio import NoiseColour
from fluctara.immersive.suite import ImmersiveSuite, NoiseColor
from fluctara.temporal.analyzer import TemporalAnalyzer

# --- TemporalAnalyzer ---


def test_temporal_ingest_and_buffer_size() -> None:
    eng = TemporalAnalyzer()
    assert eng.buffer_size("hrv") == 0
    for i in range(100):
        eng.ingest("hrv", float(i), timestamp=float(i))
    assert eng.buffer_size("hrv") == 100


def test_temporal_detect_trend_rising() -> None:
    eng = TemporalAnalyzer()
    for i in range(50):
        eng.ingest("signal", float(i) * 2.0, timestamp=float(i))
    trend = eng.detect_trend("signal")
    assert trend["direction"] == "rising"
    assert trend["slope"] > 0


def test_temporal_detect_trend_falling() -> None:
    eng = TemporalAnalyzer()
    for i in range(50):
        eng.ingest("signal", 100.0 - float(i) * 2.0, timestamp=float(i))
    trend = eng.detect_trend("signal")
    assert trend["direction"] == "falling"


def test_temporal_detect_trend_stable() -> None:
    eng = TemporalAnalyzer()
    for i in range(50):
        eng.ingest("signal", 50.0, timestamp=float(i))
    trend = eng.detect_trend("signal")
    assert trend["direction"] == "stable"


def test_temporal_detect_trend_insufficient_data() -> None:
    eng = TemporalAnalyzer()
    for i in range(5):
        eng.ingest("signal", float(i))
    trend = eng.detect_trend("signal")
    assert trend["direction"] == "stable"
    assert trend["strength"] == 0.0


def test_temporal_detect_cycles() -> None:
    eng = TemporalAnalyzer()
    sr = 10.0
    for i in range(200):
        t = i / sr
        value = np.sin(2 * np.pi * 0.5 * t) + np.sin(2 * np.pi * 1.0 * t) * 0.5
        eng.ingest("osc", float(value), timestamp=t)
    cycles = eng.detect_cycles("osc")
    assert len(cycles) >= 1


def test_temporal_detect_cycles_insufficient() -> None:
    eng = TemporalAnalyzer()
    for i in range(10):
        eng.ingest("short", float(i))
    assert eng.detect_cycles("short") == []


def test_temporal_predict() -> None:
    eng = TemporalAnalyzer()
    for i in range(100):
        eng.ingest("pred", float(i) * 0.5 + np.sin(i * 0.1), timestamp=float(i))
    result = eng.predict("pred", horizon_s=10.0, n_points=20)
    assert len(result["values"]) == 20
    assert 0 < result["confidence"] < 1.0


def test_temporal_predict_insufficient() -> None:
    eng = TemporalAnalyzer()
    for i in range(10):
        eng.ingest("short", float(i))
    result = eng.predict("short", horizon_s=5.0)
    assert result["values"] == []
    assert result["confidence"] == 0.0


def test_temporal_correlate() -> None:
    eng = TemporalAnalyzer()
    for i in range(100):
        eng.ingest("a", float(np.sin(i * 0.1)), timestamp=float(i))
        eng.ingest("b", float(np.sin(i * 0.1 + 0.5)), timestamp=float(i))
    results = eng.correlate(["a", "b"])
    assert len(results) >= 1
    assert abs(results[0]["coefficient"]) > 0.3


def test_temporal_correlate_insufficient() -> None:
    eng = TemporalAnalyzer()
    for i in range(10):
        eng.ingest("x", float(i))
        eng.ingest("y", float(i))
    assert eng.correlate(["x", "y"]) == []


def test_temporal_match_templates() -> None:
    eng = TemporalAnalyzer()
    # Feed circadian-like pattern
    for i in range(200):
        eng.ingest("circ", float(np.sin(2 * np.pi * i / 100)), timestamp=float(i))
    matches = eng.match_templates("circ", threshold=0.5)
    assert len(matches) >= 1
    templates_found = {m["template"] for m in matches}
    assert "circadian" in templates_found or "entrainment" in templates_found


def test_temporal_match_templates_insufficient() -> None:
    eng = TemporalAnalyzer()
    for i in range(10):
        eng.ingest("short", float(i))
    assert eng.match_templates("short") == []


def test_temporal_get_events_near() -> None:
    eng = TemporalAnalyzer()
    date = datetime(2020, 3, 15)
    events = eng.get_events_near(date, window_days=30)
    assert any(e["id"] == "PAN_2020" for e in events)


def test_temporal_get_events_anniversary() -> None:
    eng = TemporalAnalyzer()
    date = datetime(2025, 9, 15)
    events = eng.get_events_near(date, window_days=5)
    anniversaries = [e for e in events if e.get("anniversary")]
    assert any(e["id"] == "EC_2008" for e in anniversaries)


# --- ImmersiveSuite ---


def test_immersive_generate_noise_pink() -> None:
    eng = ImmersiveSuite(sample_rate=8000)
    result = eng.generate_noise("pink", duration_s=1.0, amplitude=0.5)
    assert result["color"] == "pink"
    assert result["samples"] == 8000
    assert result["peak"] <= 0.5 + 0.01


def test_immersive_generate_noise_white() -> None:
    eng = ImmersiveSuite(sample_rate=8000)
    result = eng.generate_noise("white", duration_s=0.5)
    assert result["samples"] == 4000


def test_immersive_generate_noise_brown() -> None:
    eng = ImmersiveSuite(sample_rate=8000)
    result = eng.generate_noise("brown", duration_s=0.5)
    assert result["color"] == "brown"


def test_immersive_generate_noise_blue() -> None:
    eng = ImmersiveSuite(sample_rate=8000)
    result = eng.generate_noise("blue", duration_s=0.5)
    assert result["color"] == "blue"


def test_immersive_compute_spatial_center() -> None:
    eng = ImmersiveSuite()
    s = eng.compute_spatial(azimuth=0.0)
    assert abs(s["itd_us"]) < 1.0
    assert abs(s["ild_db"]) < 1.0


def test_immersive_compute_spatial_left() -> None:
    eng = ImmersiveSuite()
    s = eng.compute_spatial(azimuth=90.0)
    assert s["itd_us"] > 0
    assert s["gain_l"] < s["gain_r"]


def test_immersive_compute_spatial_distance() -> None:
    eng = ImmersiveSuite()
    near = eng.compute_spatial(azimuth=0.0, distance=1.0)
    far = eng.compute_spatial(azimuth=0.0, distance=5.0)
    assert near["gain_l"] > far["gain_l"]


def test_immersive_list_journeys() -> None:
    eng = ImmersiveSuite()
    journeys = eng.list_journeys()
    assert len(journeys) == 4
    themes = {j["theme"] for j in journeys}
    assert "ocean" in themes and "forest" in themes


def test_immersive_get_journey() -> None:
    eng = ImmersiveSuite()
    journeys = eng.list_journeys()
    jid = journeys[0]["journey_id"]
    j = eng.get_journey(jid)
    assert j is not None
    assert j["journey_id"] == jid
    assert eng.get_journey("fake") is None


def test_immersive_start_and_stop_session() -> None:
    eng = ImmersiveSuite()
    session = eng.start_session()
    assert session.session_id
    assert session.started_at
    assert session.ended_at is None

    stopped = eng.stop_session(session.session_id)
    assert stopped is not None
    assert stopped.ended_at is not None


def test_immersive_stop_unknown_session_returns_none() -> None:
    eng = ImmersiveSuite()
    assert eng.stop_session("does-not-exist") is None


def test_immersive_list_sessions() -> None:
    eng = ImmersiveSuite()
    eng.start_session()
    eng.start_session()
    sessions = eng.list_sessions()
    assert len(sessions) == 2


def test_immersive_list_sessions_owner_ids_filter() -> None:
    eng = ImmersiveSuite()
    a = eng.start_session().session_id
    b = eng.start_session().session_id
    eng.start_session()  # a third, not in the filter
    mine = eng.list_sessions(owner_ids={a, b})
    assert {s["session_id"] for s in mine} == {a, b}
    # an empty ownership set yields nothing, not everything
    assert eng.list_sessions(owner_ids=set()) == []


def test_immersive_get_noise_types() -> None:
    eng = ImmersiveSuite()
    types = eng.get_noise_types()
    assert len(types) == len(NoiseColor)
    colors = {t["color"] for t in types}
    assert "pink" in colors and "brown" in colors


def test_immersive_generate_noise_shapes_every_catalogued_colour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each catalogued colour is shaped by the renderer's own layer for that colour.

    Violet and grey used to fall through to white noise while the catalogue
    advertised them; the statistics then described white noise under their name.
    """
    shaped: list[NoiseColour] = []
    real_layer = suite_module.noise_layer

    def spy(colour: NoiseColour, *args: Any) -> Any:
        shaped.append(colour)
        return real_layer(colour, *args)

    monkeypatch.setattr(suite_module, "noise_layer", spy)
    eng = ImmersiveSuite(sample_rate=32000)
    for entry in eng.get_noise_types():
        out = eng.generate_noise(entry["color"], duration_s=0.05, amplitude=0.2)
        assert out["color"] == entry["color"]
        assert out["samples"] == 1600
        assert out["peak"] == pytest.approx(0.2)
    assert shaped == list(NoiseColour)


def test_immersive_noise_catalogue_matches_the_renderer() -> None:
    """The suite's colours are exactly the renderer's."""
    assert [c.value for c in NoiseColor] == [c.value for c in NoiseColour]


def test_immersive_generate_noise_refuses_an_unknown_colour() -> None:
    """An unknown colour is refused, not rendered as white noise under its name."""
    with pytest.raises(ValueError, match="purple"):
        ImmersiveSuite().generate_noise("purple", duration_s=0.05)


def test_immersive_generate_noise_of_no_samples_is_silent() -> None:
    """A duration shorter than one sample yields empty, silent statistics."""
    out = ImmersiveSuite(sample_rate=32000).generate_noise("pink", duration_s=1e-6)
    assert out["samples"] == 0
    assert out["rms"] == 0.0 and out["peak"] == 0.0


def test_immersive_noise_catalogue_makes_no_health_claims() -> None:
    """The descriptions describe spectra, not therapeutic effects."""
    claims = ("relief", "adhd", "focus", "sleep", "tinnitus", "headache", "alertness", "relax")
    for entry in ImmersiveSuite().get_noise_types():
        text = entry["description"].lower()
        assert not any(word in text for word in claims), entry
