# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Spaceweather Extended
"""Extended multi-angle tests: edge cases, boundary conditions, statistical properties,
API validation, and integration paths for SpaceWeather + CGM modules.

Complements test_spaceweather.py with:
- Statistical distribution checks (Kp Gaussian, Schumann diurnal)
- Boundary value analysis for all API parameters
- Error resilience and graceful degradation
- Cross-module integration (SW→Orchestrator→Finalize chain)
- CGM summary edge cases (all-below, all-above, urgent thresholds)
- History accumulation semantics
"""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any

import pytest

from fluctara.spaceweather.engine import (
    KpIndex,
    SchumannResonance,
    SolarWind,
    SpaceWeatherEngine,
    SpaceWeatherSnapshot,
)


# ─── Statistical distribution ───

class TestStatisticalProperties:
    """Verify simulated data has plausible distributions over many samples."""

    def test_kp_mean_near_gaussian_centre(self) -> None:
        """Kp simulated as gauss(2.5, 0.8) — mean of 100 samples should be ~2.5."""
        eng = SpaceWeatherEngine()
        values = []
        for _ in range(100):
            eng._cache = None
            snap = eng.get_current()
            values.append(snap.kp.value)
        mean = sum(values) / len(values)
        assert 1.5 <= mean <= 3.5, f"Kp mean={mean}, expected ~2.5"

    def test_solar_wind_mean_near_400(self) -> None:
        eng = SpaceWeatherEngine()
        values = []
        for _ in range(100):
            eng._cache = None
            snap = eng.get_current()
            values.append(snap.solar_wind.speed_km_s)
        mean = sum(values) / len(values)
        assert 300 <= mean <= 500, f"Wind mean={mean}, expected ~400"

    def test_schumann_standard_deviation_small(self) -> None:
        """Schumann should cluster tightly around 7.83 Hz."""
        eng = SpaceWeatherEngine()
        values = []
        for _ in range(50):
            eng._cache = None
            snap = eng.get_current()
            values.append(snap.schumann.primary_hz)
        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        assert variance < 0.02, f"Schumann variance={variance}, should be < 0.02"


# ─── Boundary values ───

class TestBoundaryValues:
    def test_kp_at_zero(self) -> None:
        idx = KpIndex(value=0.0, timestamp=time.time())
        assert idx.storm_level is None

    def test_kp_at_exactly_5(self) -> None:
        idx = KpIndex(value=5.0, timestamp=time.time())
        assert idx.storm_level == "G1-Minor"

    def test_kp_at_exactly_6(self) -> None:
        idx = KpIndex(value=6.0, timestamp=time.time())
        assert idx.storm_level == "G2-Moderate"

    def test_kp_at_exactly_7(self) -> None:
        idx = KpIndex(value=7.0, timestamp=time.time())
        assert idx.storm_level == "G3-Strong"

    def test_kp_at_exactly_8(self) -> None:
        idx = KpIndex(value=8.0, timestamp=time.time())
        assert idx.storm_level == "G4-Severe"

    def test_kp_at_9(self) -> None:
        idx = KpIndex(value=9.0, timestamp=time.time())
        assert idx.storm_level == "G4-Severe"

    def test_schumann_quality_at_zero_kp(self) -> None:
        eng = SpaceWeatherEngine()
        sch = eng._estimate_schumann(0.0)
        assert sch.quality >= 0.9

    def test_schumann_quality_at_max_kp(self) -> None:
        eng = SpaceWeatherEngine()
        sch = eng._estimate_schumann(9.0)
        assert sch.quality == 0.1

    def test_cosmic_ray_flux_at_zero_kp_slow_wind(self) -> None:
        eng = SpaceWeatherEngine()
        flux = eng._estimate_cosmic_rays(0.0, 300.0)
        assert flux >= 0.9

    def test_cosmic_ray_flux_at_max_kp_fast_wind(self) -> None:
        eng = SpaceWeatherEngine()
        flux = eng._estimate_cosmic_rays(9.0, 700.0)
        assert flux >= 0.1  # clamped


# ─── Recommendation edge cases ───

class TestRecommendationEdgeCases:
    def test_optimal_conditions_high_score(self) -> None:
        """Perfect Schumann + low Kp → high optimal score."""
        eng = SpaceWeatherEngine()
        kp = KpIndex(value=0.5, timestamp=time.time())
        sch = SchumannResonance(
            primary_hz=7.83, amplitude=0.95, quality=0.95, timestamp=time.time()
        )
        wind = SolarWind(
            speed_km_s=350, density_cm3=4, temperature_k=100000,
            timestamp=time.time(),
        )
        recs = eng._build_recommendations(kp, sch, wind)
        assert recs["optimal_score"] > 0.7
        assert any("optimal" in n.lower() or "deep" in n.lower() for n in recs["notes"])

    def test_worst_conditions_low_score(self) -> None:
        """Extreme storm + bad Schumann → low score."""
        eng = SpaceWeatherEngine()
        kp = KpIndex(value=9.0, timestamp=time.time())
        sch = SchumannResonance(
            primary_hz=8.3, amplitude=0.2, quality=0.1, timestamp=time.time()
        )
        wind = SolarWind(
            speed_km_s=700, density_cm3=15, temperature_k=300000,
            timestamp=time.time(),
        )
        recs = eng._build_recommendations(kp, sch, wind)
        assert recs["optimal_score"] < 0.4
        assert len(recs["notes"]) >= 1  # should have storm warning

    def test_confidence_bounded_0_to_1(self) -> None:
        eng = SpaceWeatherEngine()
        for kp_val in [0.0, 2.0, 5.0, 9.0]:
            kp = KpIndex(value=kp_val, timestamp=time.time())
            sch = SchumannResonance(
                primary_hz=7.83, amplitude=0.5, quality=0.5, timestamp=time.time()
            )
            wind = SolarWind(
                speed_km_s=400, density_cm3=5, temperature_k=120000,
                timestamp=time.time(),
            )
            recs = eng._build_recommendations(kp, sch, wind)
            assert 0.0 <= recs["confidence"] <= 1.0


# ─── API boundary validation ───

class TestAPIBoundaryValidation:
    @pytest.fixture()
    def client(self):
        from tests.conftest import make_authed_client
        return make_authed_client()

    def test_history_minimum_days(self, client) -> None:
        r = client.get("/api/v1/spaceweather/history?days=1")
        assert r.status_code == 200
        assert r.json()["days"] == 1

    def test_history_maximum_days(self, client) -> None:
        r = client.get("/api/v1/spaceweather/history?days=90")
        assert r.status_code == 200
        assert r.json()["days"] == 90

    def test_history_invalid_days_below(self, client) -> None:
        r = client.get("/api/v1/spaceweather/history?days=0")
        assert r.status_code == 422

    def test_history_invalid_days_above(self, client) -> None:
        r = client.get("/api/v1/spaceweather/history?days=100")
        assert r.status_code == 422

    def test_correlations_empty_user(self, client) -> None:
        """Even empty user_id should work — no validation on user format."""
        r = client.get("/api/v1/spaceweather/correlations/x")
        assert r.status_code == 200
        assert r.json()["user_id"] == "x"

    def test_recommendations_user_with_special_chars(self, client) -> None:
        r = client.get("/api/v1/spaceweather/recommendations/user-123-abc")
        assert r.status_code == 200
        assert r.json()["user_id"] == "user-123-abc"

    def test_alerts_evaluate_idempotent(self, client) -> None:
        """Multiple evaluate calls should produce consistent structure."""
        r1 = client.post("/api/v1/spaceweather/alerts/evaluate")
        r2 = client.post("/api/v1/spaceweather/alerts/evaluate")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert set(r1.json().keys()) == set(r2.json().keys())


# ─── CGM edge cases ───

class TestCGMEdgeCases:
    def test_summarize_all_below_range(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [GlucoseReading(60.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(10)]
        s = eng.summarize(readings)
        assert s is not None
        assert s.time_below_pct == 100.0
        assert s.time_in_range_pct == 0.0
        assert s.time_above_pct == 0.0

    def test_summarize_all_above_range(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [GlucoseReading(200.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(10)]
        s = eng.summarize(readings)
        assert s is not None
        assert s.time_above_pct == 100.0
        assert s.time_in_range_pct == 0.0

    def test_summarize_all_in_range(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [GlucoseReading(100.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(10)]
        s = eng.summarize(readings)
        assert s is not None
        assert s.time_in_range_pct == 100.0

    def test_summarize_urgent_low(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [GlucoseReading(50.0, f"2026-03-31T{h:02d}:00:00Z") for h in range(5)]
        s = eng.summarize(readings)
        assert s is not None
        assert s.min_mg_dl == 50.0
        assert s.time_below_pct == 100.0

    def test_summarize_min_max_correct(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [
            GlucoseReading(55.0, "2026-03-31T01:00:00Z"),
            GlucoseReading(280.0, "2026-03-31T12:00:00Z"),
        ]
        s = eng.summarize(readings)
        assert s is not None
        assert s.min_mg_dl == 55.0
        assert s.max_mg_dl == 280.0

    def test_hourly_profile_invalid_timestamps(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine, GlucoseReading
        eng = CGMReportEngine()
        readings = [GlucoseReading(100.0, "invalid_ts")]
        result = eng.hourly_profile(readings)
        # Should not crash — invalid timestamps are skipped
        assert isinstance(result, dict)
        assert len(result) == 24

    def test_export_csv_header(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine
        eng = CGMReportEngine()
        csv = eng.export_csv([])
        assert csv == "timestamp,value_mg_dl,device"


# ─── Cross-module integration: SW → Orchestrator → Finalize ───

class TestCrossModuleIntegration:
    def test_finalize_includes_spaceweather_insights(self) -> None:
        """Full orchestrator finalize should include spaceweather snapshot."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        eng = SpaceWeatherEngine()
        orch = SessionOrchestrator()
        orch.configure(spaceweather=eng)

        # Simulate a direct finalize call
        orch._state = __import__(
            "fluctara.sessions.models", fromlist=["SessionState"]
        ).SessionState.ENTRAINING
        orch._session_id = "test_sw_finalize"
        orch._start_time = time.monotonic() - 60.0
        orch._protocol_id = "test_proto"

        summary = orch._finalize(aborted=False)
        assert "insights" in summary
        assert "spaceweather" in summary["insights"]
        sw = summary["insights"]["spaceweather"]
        assert "kp" in sw
        assert "schumann_hz" in sw
        assert "geomagnetic_activity" in sw

    def test_finalize_includes_cgm_availability(self) -> None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch.configure(cgm=CGMReportEngine())

        orch._state = __import__(
            "fluctara.sessions.models", fromlist=["SessionState"]
        ).SessionState.ENTRAINING
        orch._session_id = "test_cgm_finalize"
        orch._start_time = time.monotonic() - 30.0
        orch._protocol_id = "test_proto"

        summary = orch._finalize(aborted=False)
        assert summary["insights"].get("cgm_available") is True

    def test_finalize_without_sw_cgm_has_no_keys(self) -> None:
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch._state = __import__(
            "fluctara.sessions.models", fromlist=["SessionState"]
        ).SessionState.ENTRAINING
        orch._session_id = "test_no_sw"
        orch._start_time = time.monotonic() - 10.0
        orch._protocol_id = "test_proto"

        summary = orch._finalize(aborted=False)
        assert "spaceweather" not in summary.get("insights", {})
        assert "cgm_available" not in summary.get("insights", {})


# ─── CGM API edge cases ───

class TestCGMAPIEdgeCases:
    @pytest.fixture()
    def client(self):
        from tests.conftest import make_authed_client
        return make_authed_client()

    def test_summary_empty_readings_returns_error(self, client) -> None:
        r = client.post("/api/v1/cgm/summary", json={"readings": []})
        assert r.status_code == 200
        d = r.json()
        assert "error" in d

    def test_hourly_empty_readings_returns_24h_zeros(self, client) -> None:
        r = client.post("/api/v1/cgm/hourly", json={"readings": []})
        assert r.status_code == 200
        d = r.json()
        assert len(d) == 24
        assert all(v == 0.0 for v in d.values())

    def test_adaptation_returns_valid_structure(self, client) -> None:
        r = client.get("/api/v1/cgm/adaptation")
        assert r.status_code == 200
        d = r.json()
        assert 40 <= d["current_glucose_mg_dl"] <= 200
        assert d["trend"] in {"rising", "falling", "stable"}

    def test_demo_readings_timestamp_format(self, client) -> None:
        r = client.post("/api/v1/cgm/demo-readings")
        assert r.status_code == 200
        readings = r.json()["readings"]
        for reading in readings[:5]:
            assert reading["timestamp"].startswith("2026-03-31T")
            assert reading["timestamp"].endswith("Z")
