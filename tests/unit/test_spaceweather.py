# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Spaceweather
"""Multi-angle sophisticated tests for SpaceWeatherSimulator, REST endpoints, and pipeline wiring.

Tests cover:
- Engine physics (Schumann-Kp coupling, Forbush effect, diurnal modulation)
- Dataclass field completeness and invariant ranges
- Cache semantics (TTL, invalidation, identity)
- Storm level classification (all 5 thresholds + boundary values)
- Recommendation logic (frequency selection, note generation, score computation)
- REST API endpoints (current, history, correlations, alerts, hrv-correlation, recommendations)
- Pipeline wiring (protocol override on geomagnetic storm, telemetry inclusion)
"""

from __future__ import annotations

import time
from dataclasses import asdict, fields
from typing import Any

import pytest

from fluctara.spaceweather.simulator import (
    KpIndex,
    SchumannResonance,
    SolarWind,
    SpaceWeatherSimulator,
    SpaceWeatherSnapshot,
)

# ─── Engine: field completeness ───


class TestSnapshotFields:
    """Snapshot dataclass fields and types."""

    def test_snapshot_has_all_dataclass_fields(self) -> None:
        """A snapshot has exactly the documented fields."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        field_names = {f.name for f in fields(SpaceWeatherSnapshot)}
        assert field_names == {
            "kp",
            "solar_wind",
            "schumann",
            "cosmic_ray_flux",
            "geomagnetic_activity",
            "recommendations",
            "data_source",
        }
        for name in field_names:
            assert getattr(snap, name) is not None, f"{name} should not be None"

    def test_kp_index_fields(self) -> None:
        """The Kp index has a float value and a timestamp."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        assert isinstance(snap.kp.value, float)
        assert isinstance(snap.kp.timestamp, float)
        assert snap.kp.timestamp > 0

    def test_solar_wind_fields(self) -> None:
        """Solar wind has speed, density, temperature and a timestamp."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        assert isinstance(snap.solar_wind.speed_km_s, float)
        assert isinstance(snap.solar_wind.density_cm3, float)
        assert isinstance(snap.solar_wind.temperature_k, (int, float))
        assert snap.solar_wind.timestamp > 0

    def test_schumann_fields(self) -> None:
        """The Schumann record has frequency, amplitude, quality and a timestamp."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        assert isinstance(snap.schumann.primary_hz, float)
        assert isinstance(snap.schumann.amplitude, float)
        assert isinstance(snap.schumann.quality, float)
        assert snap.schumann.timestamp > 0


# ─── Engine: physics invariants ───


class TestPhysicsInvariants:
    """Generated values stay inside physical bounds."""

    def test_kp_bounded_0_to_9(self) -> None:
        """Kp stays within 0–9."""
        eng = SpaceWeatherSimulator()
        for _ in range(50):
            eng._cache = None  # force regeneration
            snap = eng.get_current()
            assert 0 <= snap.kp.value <= 9, f"Kp={snap.kp.value} out of [0,9]"

    def test_schumann_near_783_hz(self) -> None:
        """Sátori et al. 2005: fundamental ~7.83 Hz, Kp modulation < 0.1 Hz."""
        eng = SpaceWeatherSimulator()
        for _ in range(20):
            eng._cache = None
            snap = eng.get_current()
            assert 7.5 <= snap.schumann.primary_hz <= 8.2, (
                f"Schumann={snap.schumann.primary_hz} Hz outside expected range"
            )

    def test_schumann_amplitude_positive(self) -> None:
        """Schumann amplitude is positive."""
        eng = SpaceWeatherSimulator()
        for _ in range(20):
            eng._cache = None
            snap = eng.get_current()
            assert snap.schumann.amplitude > 0

    def test_schumann_quality_decreases_with_kp(self) -> None:
        """Quality = max(0.1, 1.0 - 0.1 * kp), so higher kp → lower quality."""
        eng = SpaceWeatherSimulator()
        q_low = eng._estimate_schumann(1.0).quality
        q_high = eng._estimate_schumann(8.0).quality
        assert q_low > q_high

    def test_cosmic_ray_forbush_effect(self) -> None:
        """Higher Kp/wind → lower cosmic ray flux (Forbush decrease)."""
        eng = SpaceWeatherSimulator()
        flux_quiet = eng._estimate_cosmic_rays(1.0, 350.0)
        flux_storm = eng._estimate_cosmic_rays(8.0, 600.0)
        assert flux_quiet > flux_storm, "Forbush effect: storm should suppress flux"

    def test_solar_wind_speed_positive(self) -> None:
        """Solar wind speed and density are positive."""
        eng = SpaceWeatherSimulator()
        for _ in range(20):
            eng._cache = None
            snap = eng.get_current()
            assert snap.solar_wind.speed_km_s > 0
            assert snap.solar_wind.density_cm3 > 0


# ─── Engine: caching ───


class TestCaching:
    """Snapshot caching and expiry."""

    def test_cache_returns_same_object(self) -> None:
        """A second read within the TTL returns the cached snapshot."""
        eng = SpaceWeatherSimulator()
        s1 = eng.get_current()
        s2 = eng.get_current()
        assert s1 is s2

    def test_cache_invalidation_after_ttl(self) -> None:
        """A read after the TTL returns a new snapshot."""
        eng = SpaceWeatherSimulator()
        s1 = eng.get_current()
        eng._cache_time = time.monotonic() - eng.CACHE_TTL - 1
        s2 = eng.get_current()
        assert s1 is not s2

    def test_asdict_roundtrip(self) -> None:
        """A snapshot converts to a nested dict of floats."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        d = asdict(snap)
        assert isinstance(d, dict)
        assert isinstance(d["kp"]["value"], float)
        assert isinstance(d["solar_wind"]["speed_km_s"], float)


# ─── Storm level classification ───


class TestStormClassification:
    """Kp storm levels and activity classes."""

    @pytest.mark.parametrize(
        "kp,expected",
        [
            (0.5, None),
            (2.0, None),
            (4.9, None),
            (5.0, "G1-Minor"),
            (5.5, "G1-Minor"),
            (6.0, "G2-Moderate"),
            (6.9, "G2-Moderate"),
            (7.0, "G3-Strong"),
            (7.9, "G3-Strong"),
            (8.0, "G4-Severe"),
            (9.0, "G4-Severe"),
        ],
    )
    def test_storm_level_thresholds(self, kp: float, expected: str | None) -> None:
        """Each Kp maps to its storm level."""
        idx = KpIndex(value=kp, timestamp=time.time())
        assert idx.storm_level == expected

    @pytest.mark.parametrize(
        "kp,expected",
        [
            (0.5, "quiet"),
            (2.9, "quiet"),
            (3.0, "unsettled"),
            (3.9, "unsettled"),
            (4.0, "active"),
            (4.9, "active"),
            (5.0, "storm"),
            (6.9, "storm"),
            (7.0, "severe_storm"),
            (9.0, "severe_storm"),
        ],
    )
    def test_activity_classification(self, kp: float, expected: str) -> None:
        """Each Kp maps to its activity class."""
        eng = SpaceWeatherSimulator()
        assert eng._classify_activity(kp) == expected


# ─── Recommendation logic ───


class TestRecommendations:
    """Frequency recommendations built from a snapshot."""

    def test_recommendation_keys(self) -> None:
        """Recommendations carry every documented key."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        recs = eng._build_recommendations(snap.kp, snap.schumann, snap.solar_wind)
        assert "optimal_score" in recs
        assert "recommended_frequencies" in recs
        assert "schumann_quality" in recs
        assert "notes" in recs
        assert "confidence" in recs

    def test_optimal_score_bounded(self) -> None:
        """The optimal score stays within 0–1."""
        eng = SpaceWeatherSimulator()
        snap = eng.get_current()
        recs = eng._build_recommendations(snap.kp, snap.schumann, snap.solar_wind)
        assert 0.0 <= recs["optimal_score"] <= 1.0

    def test_always_includes_schumann_fundamental(self) -> None:
        """7.83 Hz is always recommended."""
        eng = SpaceWeatherSimulator()
        kp = KpIndex(value=1.0, timestamp=time.time())
        sch = SchumannResonance(primary_hz=7.83, amplitude=0.9, quality=0.9, timestamp=time.time())
        wind = SolarWind(
            speed_km_s=400.0, density_cm3=5.0, temperature_k=120000, timestamp=time.time()
        )
        recs = eng._build_recommendations(kp, sch, wind)
        assert 7.83 in recs["recommended_frequencies"]

    def test_storm_note_generated_at_high_kp(self) -> None:
        """A storm Kp adds a storm note."""
        eng = SpaceWeatherSimulator()
        kp = KpIndex(value=6.0, timestamp=time.time())
        sch = SchumannResonance(primary_hz=7.84, amplitude=0.8, quality=0.4, timestamp=time.time())
        wind = SolarWind(
            speed_km_s=450.0, density_cm3=5.0, temperature_k=120000, timestamp=time.time()
        )
        recs = eng._build_recommendations(kp, sch, wind)
        notes_text = " ".join(recs["notes"])
        assert "storm" in notes_text.lower() or "grounding" in notes_text.lower()

    def test_low_schumann_amplitude_note(self) -> None:
        """A weak Schumann amplitude adds a note."""
        eng = SpaceWeatherSimulator()
        kp = KpIndex(value=2.0, timestamp=time.time())
        sch = SchumannResonance(primary_hz=7.83, amplitude=0.3, quality=0.8, timestamp=time.time())
        wind = SolarWind(
            speed_km_s=400.0, density_cm3=5.0, temperature_k=120000, timestamp=time.time()
        )
        recs = eng._build_recommendations(kp, sch, wind)
        notes_text = " ".join(recs["notes"])
        assert "amplitude" in notes_text.lower() or "extend" in notes_text.lower()

    def test_extra_harmonics_at_low_kp(self) -> None:
        """A quiet Kp adds Schumann harmonics."""
        eng = SpaceWeatherSimulator()
        kp = KpIndex(value=1.0, timestamp=time.time())
        sch = SchumannResonance(primary_hz=7.83, amplitude=0.5, quality=0.9, timestamp=time.time())
        wind = SolarWind(
            speed_km_s=400.0, density_cm3=5.0, temperature_k=120000, timestamp=time.time()
        )
        recs = eng._build_recommendations(kp, sch, wind)
        # Low Kp should include higher harmonics 14.1, 20.3
        assert 14.1 in recs["recommended_frequencies"]
        assert 20.3 in recs["recommended_frequencies"]


# ─── Pipeline wiring: orchestrator integration ───


class TestPipelineWiring:
    """Session orchestrator slots for space weather and CGM."""

    def test_spaceweather_slot_in_orchestrator(self) -> None:
        """The orchestrator starts without space weather."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        assert hasattr(orch, "_spaceweather")
        assert orch._spaceweather is None

    def test_cgm_slot_in_orchestrator(self) -> None:
        """The orchestrator starts without a CGM builder."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        assert hasattr(orch, "_cgm")
        assert orch._cgm is None

    def test_configure_accepts_spaceweather(self) -> None:
        """The orchestrator accepts a space weather source."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        eng = SpaceWeatherSimulator()
        orch = SessionOrchestrator()
        orch.configure(spaceweather=eng)
        assert orch._spaceweather is eng

    def test_configure_accepts_cgm(self) -> None:
        """The orchestrator accepts a CGM builder."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
        from fluctara.sessions.orchestrator import SessionOrchestrator

        cgm = CGMReportBuilder()
        orch = SessionOrchestrator()
        orch.configure(cgm=cgm)
        assert orch._cgm is cgm

    def test_storm_overrides_protocol_selection(self) -> None:
        """Kp >= 5 should force grounding_earth protocol."""
        from fluctara.sessions.models import SessionGoal, StartSessionRequest
        from fluctara.sessions.orchestrator import SessionOrchestrator

        eng = SpaceWeatherSimulator()
        # Force a storm condition
        storm_kp = KpIndex(value=6.0, timestamp=time.time())
        storm_wind = SolarWind(
            speed_km_s=500, density_cm3=8, temperature_k=200000, timestamp=time.time()
        )
        storm_sch = SchumannResonance(
            primary_hz=7.85, amplitude=0.6, quality=0.4, timestamp=time.time()
        )
        eng._cache = SpaceWeatherSnapshot(
            kp=storm_kp,
            solar_wind=storm_wind,
            schumann=storm_sch,
            cosmic_ray_flux=0.5,
            geomagnetic_activity="storm",
            recommendations=eng._build_recommendations(storm_kp, storm_sch, storm_wind),
        )
        eng._cache_time = time.monotonic()

        orch = SessionOrchestrator()
        orch.configure(spaceweather=eng)
        orch._config = StartSessionRequest(
            goal=SessionGoal.RELAX,
            protocol_id=None,
            device_type="synthetic_eeg",
        )
        orch._select_protocol()
        assert orch._protocol_id == "grounding_earth"

    def test_quiet_conditions_dont_override(self) -> None:
        """Kp < 5 should NOT force grounding protocol."""
        from fluctara.sessions.models import SessionGoal, StartSessionRequest
        from fluctara.sessions.orchestrator import SessionOrchestrator

        eng = SpaceWeatherSimulator()
        quiet_kp = KpIndex(value=2.0, timestamp=time.time())
        wind = SolarWind(speed_km_s=350, density_cm3=4, temperature_k=100000, timestamp=time.time())
        sch = SchumannResonance(primary_hz=7.83, amplitude=0.9, quality=0.9, timestamp=time.time())
        eng._cache = SpaceWeatherSnapshot(
            kp=quiet_kp,
            solar_wind=wind,
            schumann=sch,
            cosmic_ray_flux=0.8,
            geomagnetic_activity="quiet",
            recommendations=eng._build_recommendations(quiet_kp, sch, wind),
        )
        eng._cache_time = time.monotonic()

        orch = SessionOrchestrator()
        orch.configure(spaceweather=eng)
        orch._config = StartSessionRequest(
            goal=SessionGoal.FOCUS,
            protocol_id=None,
            device_type="synthetic_eeg",
        )
        orch._select_protocol()
        assert orch._protocol_id != "grounding_earth"

    def test_telemetry_includes_spaceweather_key(self) -> None:
        """Telemetry carries supplied space weather."""
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch._session_id = "test"
        tel = orch._make_telemetry(
            SessionState.ENTRAINING,
            spaceweather={"kp": 3.0, "schumann_hz": 7.83},
        )
        assert "spaceweather" in tel
        assert tel["spaceweather"]["kp"] == 3.0

    def test_telemetry_includes_cgm_key(self) -> None:
        """Telemetry carries supplied CGM adaptation."""
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch._session_id = "test"
        tel = orch._make_telemetry(
            SessionState.ENTRAINING,
            cgm={"mean_glucose": 105.0, "action": "continue"},
        )
        assert "cgm" in tel
        assert tel["cgm"]["action"] == "continue"

    def test_telemetry_omits_none_spaceweather(self) -> None:
        """Telemetry omits absent space weather and CGM."""
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch._session_id = "test"
        tel = orch._make_telemetry(SessionState.ENTRAINING)
        assert "spaceweather" not in tel
        assert "cgm" not in tel


# ─── REST API: spaceweather endpoints ───
# Uses `client` fixture from conftest.py (authenticated TestClient)


class TestSpaceWeatherAPI:
    """Space weather routes."""

    def test_current_returns_kp_schumann_wind(self, client: Any) -> None:
        """Current space weather has Kp, Schumann and solar wind."""
        r = client.get("/api/v1/spaceweather/current")
        assert r.status_code == 200
        d = r.json()
        assert "kp" in d
        assert "solar_wind" in d
        assert "schumann" in d
        assert d["kp"]["value"] >= 0
        assert d["schumann"]["primary_hz"] > 7.0

    def test_history_returns_list(self, client: Any) -> None:
        """History returns a list for the requested days."""
        r = client.get("/api/v1/spaceweather/history?days=7")
        assert r.status_code == 200
        d = r.json()
        assert "history" in d
        assert isinstance(d["history"], list)
        assert d["days"] == 7
        assert d["count"] >= 1  # at least synthetic entry

    def test_history_respects_days_param(self, client: Any) -> None:
        """History echoes the requested days."""
        r7 = client.get("/api/v1/spaceweather/history?days=7")
        r30 = client.get("/api/v1/spaceweather/history?days=30")
        assert r7.status_code == 200
        assert r30.status_code == 200
        assert r30.json()["days"] == 30

    def test_correlations_returns_user_data(self, client: Any) -> None:
        """Correlations are returned for the token's account within −1 to 1."""
        r = client.get("/api/v1/spaceweather/correlations")
        assert r.status_code == 200
        d = r.json()
        assert d["user_id"] == "test_user"
        assert "kp_hrv_correlation" in d
        assert "schumann_hrv_correlation" in d
        assert "cosmic_ray_correlation" in d
        assert -1.0 <= d["kp_hrv_correlation"] <= 1.0

    def test_recommendations_user_specific(self, client: Any) -> None:
        """Recommendations name the token's account."""
        r = client.get("/api/v1/spaceweather/recommendations")
        assert r.status_code == 200
        d = r.json()
        assert d["user_id"] == "test_user"
        assert "optimal_score" in d
        assert "recommended_frequencies" in d

    def test_recommendations_generic(self, client: Any) -> None:
        """Recommendations carry the score, frequencies and account."""
        r = client.get("/api/v1/spaceweather/recommendations")
        assert r.status_code == 200
        d = r.json()
        assert "optimal_score" in d
        assert "recommended_frequencies" in d
        # user_id now always present from auth
        assert "user_id" in d

    def test_alerts_evaluate_returns_alerts_list(self, client: Any) -> None:
        """Alert evaluation returns a counted list."""
        r = client.post("/api/v1/spaceweather/alerts/evaluate")
        assert r.status_code == 200
        d = r.json()
        assert "alert_count" in d
        assert "alerts" in d
        assert isinstance(d["alerts"], list)
        assert d["alert_count"] == len(d["alerts"])
        for alert in d["alerts"]:
            assert "level" in alert
            assert "type" in alert
            assert "message" in alert
            assert alert["level"] in {"warning", "info"}

    def test_hrv_correlation_returns_impact(self, client: Any) -> None:
        """The HRV correlation returns an impact estimate and interpretation."""
        r = client.get("/api/v1/spaceweather/alerts/hrv-correlation")
        assert r.status_code == 200
        d = r.json()
        assert "hrv_impact_estimate" in d
        assert "interpretation" in d
        assert "schumann_quality" in d
        assert d["interpretation"] in {"positive", "negative", "neutral"}
        assert "note" in d  # must include experimental disclaimer


# ─── REST API: CGM endpoints ───
# Uses `client` fixture from conftest.py (authenticated TestClient)


class TestCGMAPI:
    """CGM routes used by the session pipeline."""

    def test_adaptation_returns_glucose_data(self, client: Any) -> None:
        """A supplied reading gets the adaptation rule's full answer."""
        r = client.get("/api/v1/cgm/adaptation", params={"glucose_mg_dl": 120, "trend": "stable"})
        assert r.status_code == 200
        d = r.json()
        assert "current_glucose_mg_dl" in d
        assert "trend" in d
        assert "protocol_action" in d
        assert "severity" in d
        assert "optimal_session_window" in d
        assert d["trend"] in {"rising", "falling", "stable"}
        assert d["severity"] in {"critical", "warning", "normal"}
        assert d["protocol_action"] in {"pause", "shift_alpha", "continue"}

    def test_demo_readings_returns_24h(self, client: Any) -> None:
        """The demonstration day has 96 labelled readings."""
        r = client.post("/api/v1/cgm/demo-readings")
        assert r.status_code == 200
        d = r.json()
        assert "readings" in d
        assert "count" in d
        # 24 hours × 4 readings per hour = 96
        assert d["count"] == 96
        assert len(d["readings"]) == 96
        for reading in d["readings"]:
            assert "value_mg_dl" in reading
            assert "timestamp" in reading
            assert "device" in reading
            assert reading["device"] == "demo_cgm"
            assert 40 <= reading["value_mg_dl"] <= 310

    def test_summary_with_demo_readings(self, client: Any) -> None:
        """The demonstration day can be summarised."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        s = client.post("/api/v1/cgm/summary", json={"readings": readings})
        assert s.status_code == 200
        d = s.json()
        assert d["readings_count"] == 96
        assert "mean_mg_dl" in d
        assert "time_in_range_pct" in d
        assert "gmi" in d
        assert "cv_pct" in d
        assert 0.0 <= d["time_in_range_pct"] <= 100.0
        assert d["min_mg_dl"] <= d["mean_mg_dl"] <= d["max_mg_dl"]

    def test_hourly_profile_with_demo_readings(self, client: Any) -> None:
        """The demonstration day has an average for every hour."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        h = client.post("/api/v1/cgm/hourly", json={"readings": readings})
        assert h.status_code == 200
        d = h.json()
        # Should have entries for all 24 hours
        assert len(d) == 24
        for hour_str, avg in d.items():
            assert 0 <= int(hour_str) <= 23
            assert isinstance(avg, float)

    def test_export_csv_format(self, client: Any) -> None:
        """The demonstration day exports a header and 96 rows."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        c = client.post("/api/v1/cgm/export/csv", json={"readings": readings})
        assert c.status_code == 200
        lines = c.text.strip().split("\n")
        assert lines[0] == "timestamp,value_mg_dl,device"
        assert len(lines) == 97  # header + 96 readings


# ─── CGMReportBuilder: unit tests ───


class TestCGMReportBuilder:
    """CGM report builder statistics and export."""

    def test_summarize_empty_returns_none(self) -> None:
        """No readings give no summary."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

        eng = CGMReportBuilder()
        assert eng.summarize([]) is None

    def test_summarize_single_reading(self) -> None:
        """One in-range reading summarises to itself."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading

        eng = CGMReportBuilder()
        s = eng.summarize([GlucoseReading(100.0, "2026-03-31T12:00:00Z")])
        assert s is not None
        assert s.readings_count == 1
        assert s.mean_mg_dl == 100.0
        assert s.time_in_range_pct == 100.0

    def test_time_in_range_with_mixed_values(self) -> None:
        """Mixed readings split into below, in and above range."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading

        eng = CGMReportBuilder()
        readings = [
            GlucoseReading(60.0, "2026-03-31T01:00:00Z"),  # below
            GlucoseReading(100.0, "2026-03-31T02:00:00Z"),  # in range
            GlucoseReading(120.0, "2026-03-31T03:00:00Z"),  # in range
            GlucoseReading(200.0, "2026-03-31T04:00:00Z"),  # above
        ]
        s = eng.summarize(readings)
        assert s is not None
        assert s.time_in_range_pct == 50.0
        assert s.time_below_pct == 25.0
        assert s.time_above_pct == 25.0

    def test_gmi_formula(self) -> None:
        """GMI = 3.31 + 0.02392 × mean (validated formula)."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading

        eng = CGMReportBuilder()
        readings = [GlucoseReading(150.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(10)]
        s = eng.summarize(readings)
        assert s is not None
        expected_gmi = round(3.31 + 0.02392 * 150.0, 2)
        assert s.gmi == expected_gmi

    def test_cv_calculation(self) -> None:
        """Identical readings have zero variation."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading

        eng = CGMReportBuilder()
        # All same value → CV should be 0
        readings = [GlucoseReading(100.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(5)]
        s = eng.summarize(readings)
        assert s is not None
        assert s.cv_pct == 0.0

    def test_export_csv_matches_reading_count(self) -> None:
        """The export has one row per reading."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading

        eng = CGMReportBuilder()
        readings = [GlucoseReading(100.0 + i, f"2026-03-31T{i:02d}:00:00Z") for i in range(10)]
        csv = eng.export_csv(readings)
        lines = csv.strip().split("\n")
        assert lines[0] == "timestamp,value_mg_dl,device"
        assert len(lines) == 11  # header + 10


# ─── API orchestrator wiring ───


class TestAPIWiring:
    """API wiring of the orchestrator subsystems."""

    def test_orchestrator_wires_spaceweather(self) -> None:
        """api/v1/orchestrator.py _wire_subsystems should inject SpaceWeatherSimulator."""
        from fluctara.api.v1.orchestrator import _wire_subsystems
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        _wire_subsystems(orch)
        assert orch._spaceweather is not None
        assert isinstance(orch._spaceweather, SpaceWeatherSimulator)

    def test_orchestrator_wires_cgm(self) -> None:
        """api/v1/orchestrator.py _wire_subsystems should inject CGMReportBuilder."""
        from fluctara.api.v1.orchestrator import _wire_subsystems
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        _wire_subsystems(orch)
        assert orch._cgm is not None
        assert isinstance(orch._cgm, CGMReportBuilder)

    def test_all_19_subsystem_slots_exist(self) -> None:
        """Orchestrator must have all 19 subsystem slots."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        expected = {
            "_evs",
            "_bio",
            "_entrainment",
            "_coordinator",
            "_recommender",
            "_device_manager",
            "_session_store",
            "_outcome_tracker",
            "_lazarus",
            "_vibrana",
            "_atlas",
            "_temporal",
            "_sleep",
            "_wellnessai",
            "_predictive",
            "_voiceai",
            "_gamification",
            "_spaceweather",
            "_cgm",
        }
        for slot in expected:
            assert hasattr(orch, slot), f"Missing slot: {slot}"
