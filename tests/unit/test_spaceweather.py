# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Spaceweather
"""Space-weather observations, their use in the session orchestrator, and the CGM routes.

Tests cover:
- The observation model: NOAA storm levels including G5, activity classes, JSON form
- Orchestrator wiring: measured conditions are recorded, never used to choose a protocol
- The CGM routes and report builder used by the session pipeline
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.spaceweather.observation import (
    BASIS,
    NOT_MEASURED,
    KpIndex,
    SolarWind,
    SpaceWeatherObservation,
    geomagnetic_activity,
)
from fluctara.spaceweather.provider import SpaceWeatherProvider

# ─── Observation model ───


class TestObservationModel:
    """Storm levels, activity classes and the shared JSON form."""

    @pytest.mark.parametrize(
        ("kp", "level"),
        [
            (0.0, None),
            (4.67, None),
            (5.0, "G1"),
            (6.0, "G2"),
            (7.0, "G3"),
            (8.67, "G4"),
            (9.0, "G5"),
        ],
    )
    def test_storm_level_follows_the_noaa_g_scale(self, kp: float, level: str | None) -> None:
        """G1 starts at Kp 5 and G5 is reached only at Kp 9."""
        assert KpIndex(kp, 0.0).storm_level == level

    @pytest.mark.parametrize(
        ("kp", "activity"),
        [
            (0.0, "quiet"),
            (2.99, "quiet"),
            (3.0, "unsettled"),
            (4.0, "active"),
            (5.0, "storm"),
            (9.0, "storm"),
        ],
    )
    def test_activity_classes(self, kp: float, activity: str) -> None:
        """Kp below 3 is quiet, 3 unsettled, 4 active, 5 and above a storm."""
        assert geomagnetic_activity(kp) == activity

    def test_unavailable_observation_serialises_without_values(self) -> None:
        """An absence carries its reason, the unmeasured quantities and the basis."""
        observation = SpaceWeatherObservation.unavailable("feed off")
        assert observation.geomagnetic_activity is None
        assert observation.to_dict() == {
            "data_source": "unavailable",
            "kp": None,
            "solar_wind": None,
            "geomagnetic_activity": None,
            "unavailable_reason": "feed off",
            "not_measured": NOT_MEASURED,
            "basis": BASIS,
        }

    def test_not_measured_is_a_copy(self) -> None:
        """Changing one serialised form cannot alter the module constant."""
        body = SpaceWeatherObservation.unavailable("x").to_dict()
        body["not_measured"]["extra"] = "y"
        assert "extra" not in NOT_MEASURED


class _Feed:
    """A feed returning one fixed reading, or none."""

    def __init__(self, kp: float | None) -> None:
        """Serve a reading at ``kp``, or nothing when ``kp`` is ``None``."""
        self._kp = kp

    def fetch(self) -> Any:
        """Return the reading."""
        from fluctara.spaceweather.noaa_feed import LiveReadings

        if self._kp is None:
            return None
        now = time.time()
        return LiveReadings(KpIndex(self._kp, now), SolarWind(420.0, 3.0, 1e5, now, "SOLAR1"))


# ─── Pipeline wiring: orchestrator integration ───


class TestPipelineWiring:
    """Session orchestrator slots for space weather and CGM."""

    def test_spaceweather_slot_in_orchestrator(self) -> None:
        """The orchestrator starts without space weather."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        assert orch._spaceweather is None
        assert orch._spaceweather_conditions() is None

    def test_cgm_slot_in_orchestrator(self) -> None:
        """The orchestrator starts without a CGM builder."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        assert hasattr(orch, "_cgm")
        assert orch._cgm is None

    def test_configure_accepts_spaceweather(self) -> None:
        """The orchestrator accepts a space-weather provider."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        provider = SpaceWeatherProvider(feed=_Feed(3.0))
        orch = SessionOrchestrator()
        orch.configure(spaceweather=provider)
        assert orch._spaceweather is provider

    def test_configure_accepts_cgm(self) -> None:
        """The orchestrator accepts a CGM builder."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
        from fluctara.sessions.orchestrator import SessionOrchestrator

        cgm = CGMReportBuilder()
        orch = SessionOrchestrator()
        orch.configure(cgm=cgm)
        assert orch._cgm is cgm

    @pytest.mark.parametrize("kp", [2.0, 9.0])
    def test_measured_storms_do_not_choose_the_protocol(self, kp: float) -> None:
        """A quiet sky and a G5 storm leave protocol selection to the goal."""
        from fluctara.sessions.models import SessionGoal, StartSessionRequest
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch.configure(spaceweather=SpaceWeatherProvider(feed=_Feed(kp)))
        orch._config = StartSessionRequest(
            goal=SessionGoal.RELAX, protocol_id=None, device_type="synthetic_eeg"
        )
        orch._select_protocol()
        assert orch._protocol_id != "grounding_earth"

    def test_conditions_record_measurement_or_nothing(self) -> None:
        """A measurement is recorded with its source; without one nothing is recorded."""
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch.configure(spaceweather=SpaceWeatherProvider(feed=_Feed(5.33)))
        assert orch._spaceweather_conditions() == {
            "kp": 5.33,
            "geomagnetic_activity": "storm",
            "data_source": "noaa_swpc",
        }
        orch.configure(spaceweather=SpaceWeatherProvider(feed=_Feed(None)))
        assert orch._spaceweather_conditions() is None

    def test_telemetry_includes_spaceweather_key(self) -> None:
        """Telemetry carries supplied space weather."""
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        orch._session_id = "test"
        tel = orch._make_telemetry(SessionState.ENTRAINING, spaceweather={"kp": 3.0})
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


# ─── REST API: CGM endpoints ───
# Uses `client` fixture from conftest.py (authenticated TestClient)


class TestCGMAPI:
    """CGM routes used by the session pipeline."""

    def test_adaptation_returns_glucose_data(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """A supplied reading gets the adaptation rule's full answer."""
        path = "/api/v1/cgm/adaptation"
        sample = {"glucose_mg_dl": 120, "trend": "stable"}
        denied = client.post(path, json=sample)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("test_user")
        r = client.post(path, json=sample)
        assert r.status_code == 200
        d = r.json()
        assert d["current_glucose_mg_dl"] == 120
        assert d["source"] == "caller_supplied"
        assert d["protocol_action"] == "continue"
        assert "current_glucose_mg_dl" in d
        assert "trend" in d
        assert "protocol_action" in d
        assert "basis" in d
        assert d["trend"] in {"rising", "falling", "stable"}
        assert d["glucose_range"] in {"below_range", "above_range", "in_range"}
        assert d["protocol_action"] in {"pause", "shift_alpha", "continue"}

    def test_demo_readings_returns_24h(self, client: TestClient) -> None:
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

    def test_summary_with_demo_readings(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The demonstration day can be summarised."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("test_user")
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

    def test_hourly_profile_with_demo_readings(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The demonstration day has an average for every hour."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("test_user")
        h = client.post("/api/v1/cgm/hourly", json={"readings": readings})
        assert h.status_code == 200
        d = h.json()
        # Should have entries for all 24 hours
        assert len(d) == 24
        for hour_str, avg in d.items():
            assert 0 <= int(hour_str) <= 23
            assert isinstance(avg, float)

    def test_export_csv_format(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """The demonstration day exports a header and 96 rows."""
        r = client.post("/api/v1/cgm/demo-readings")
        readings = r.json()["readings"]
        grant_biometrics("test_user")
        c = client.post("/api/v1/cgm/export/csv", json={"readings": readings})
        assert c.status_code == 200
        lines = c.text.strip().split("\n")
        assert lines[0] == "timestamp,value_mg_dl,device"
        assert len(lines) == 97  # header + 96 readings
        for line, reading in zip(lines[1:], readings, strict=True):
            timestamp, value, device = line.split(",")
            assert timestamp == reading["timestamp"]
            assert float(value) == reading["value_mg_dl"]
            assert device == reading["device"]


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
        """The account's orchestrator is wired with the space-weather provider."""
        from fluctara.sessions.registry import orchestrator_for, reset

        reset()
        orch = orchestrator_for("account-a")
        assert isinstance(orch._spaceweather, SpaceWeatherProvider)
        reset()

    def test_orchestrator_wires_cgm(self) -> None:
        """The account's orchestrator is wired with the CGM report builder."""
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
        from fluctara.sessions.registry import orchestrator_for, reset

        reset()
        orch = orchestrator_for("account-a")
        assert isinstance(orch._cgm, CGMReportBuilder)
        reset()

    def test_every_subsystem_slot_exists(self) -> None:
        """Every subsystem slot exists on a new orchestrator."""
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
            "_voiceai",
            "_spaceweather",
            "_cgm",
        }
        for slot in expected:
            assert hasattr(orch, slot), f"Missing slot: {slot}"
