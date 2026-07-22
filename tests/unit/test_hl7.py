# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test HL7
"""Tests for HL7 v2.5 message generation.

Covers the MSH/PID/OBR/OBX segment builders (default and explicit control/order
IDs and observation times), the numeric-vs-string OBX value typing, the HL7
escape of separator-injection in patient names and observation values, the full
ORU^R01 assembly, and ``session_to_observations`` across the fully-populated,
partially-populated and all-empty inputs. The escape helper and the timestamp
and numeric helpers are exercised directly at their boundaries.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fluctara.clinical.hl7 import (
    Observation,
    PatientInfo,
    _escape,
    _is_numeric,
    _ts,
    build_msh,
    build_obr,
    build_obx,
    build_oru_r01,
    build_pid,
    session_to_observations,
)


class TestMSH:
    def test_msh_segment_defaults(self) -> None:
        msh = build_msh(sending_app="FLUCTARA", message_type="ORU^R01")
        assert msh.startswith("MSH|")
        assert "FLUCTARA" in msh
        assert "ORU^R01" in msh
        assert "2.5" in msh

    def test_msh_explicit_control_id_is_used(self) -> None:
        # An explicit control_id bypasses the timestamp default.
        msh = build_msh(control_id="CTRL-123")
        assert "CTRL-123" in msh


class TestPID:
    def test_pid_segment(self) -> None:
        patient = PatientInfo("P001", "Doe", "John", "19800115", "M")
        pid = build_pid(patient)
        assert "PID|" in pid
        assert "Doe^John" in pid
        assert "19800115" in pid

    def test_pid_escapes_separator_injection(self) -> None:
        # A name carrying HL7 separators must not forge new fields/components.
        pid = build_pid(PatientInfo("P001", "Smith|Jr", "A^B&C"))
        clean = build_pid(PatientInfo("P001", "Doe", "John"))
        # The injected "|" is escaped, so the segment keeps the same field count.
        assert len(pid.split("|")) == len(clean.split("|"))
        assert "Smith\\F\\Jr^A\\S\\B\\T\\C" in pid
        assert "Smith|Jr" not in pid  # the raw separator is gone


class TestOBR:
    def test_obr_segment_with_explicit_order_and_time(self) -> None:
        obr = build_obr(
            "ORDER-9",
            procedure_code="ENTRAINMENT",
            observation_time=datetime(2026, 7, 11, 8, 30, 0, tzinfo=UTC),
        )
        assert obr.startswith("OBR|")
        assert "ORDER-9" in obr
        assert "20260711083000" in obr


class TestOBX:
    def test_obx_numeric(self) -> None:
        obx = build_obx(Observation("EVS_AVG", "EVS Average", "82.5", "%"))
        assert "OBX|" in obx
        assert "NM" in obx  # numeric type
        assert "82.5" in obx

    def test_obx_string(self) -> None:
        obx = build_obx(Observation("PROTOCOL", "Protocol ID", "gamma_40hz"))
        assert "ST" in obx  # string type

    def test_obx_escapes_value_injection(self) -> None:
        obx = build_obx(Observation("X", "Disp", "val|with^seps"))
        clean = build_obx(Observation("X", "Disp", "clean"))
        assert len(obx.split("|")) == len(clean.split("|"))
        assert "\\F\\" in obx and "\\S\\" in obx


class TestORU:
    def test_full_oru_message(self) -> None:
        patient = PatientInfo("P001", "Smith", "Jane")
        observations = session_to_observations(
            evs_avg=75.3,
            evs_peak=92.0,
            evs_grade="B",
            duration_min=30.0,
            protocol_id="deep_relaxation",
        )
        msg = build_oru_r01(patient, observations)
        assert msg.count("\r") >= 4  # MSH + PID + OBR + at least 1 OBX
        assert "MSH|" in msg
        assert "PID|" in msg
        assert "OBR|" in msg
        assert "OBX|" in msg

    def test_oru_explicit_order_id(self) -> None:
        msg = build_oru_r01(PatientInfo("P002", "Roe", "Rex"), [], order_id="ORD-77")
        assert "ORD-77" in msg


class TestSessionToObservations:
    def test_full_set(self) -> None:
        obs = session_to_observations(
            evs_avg=80.0,
            evs_peak=95.0,
            evs_grade="A",
            duration_min=45.0,
            protocol_id="gamma_40hz",
            hrv_rmssd=42.3,
        )
        assert len(obs) == 6
        codes = [o.code for o in obs]
        assert "EVS_AVG" in codes
        assert "HRV_RMSSD" in codes

    def test_all_none_yields_empty(self) -> None:
        # Every optional metric absent → no observations (each guard's skip side).
        assert session_to_observations(None, None, None, None, None) == []

    def test_partial_subset(self) -> None:
        obs = session_to_observations(
            evs_avg=70.0,
            evs_peak=None,
            evs_grade="",
            duration_min=None,
            protocol_id="focus",
        )
        codes = [o.code for o in obs]
        assert codes == ["EVS_AVG", "PROTOCOL"]


class TestHelpers:
    def test_escape_replaces_escape_char_first(self) -> None:
        # The escape char is replaced before the others so it is not double-escaped.
        assert _escape("a\\b") == "a\\E\\b"
        assert _escape("a|b^c&d~e") == "a\\F\\b\\S\\c\\T\\d\\R\\e"

    def test_ts_formats_explicit_datetime(self) -> None:
        assert _ts(datetime(2026, 7, 11, 8, 30, 15, tzinfo=UTC)) == "20260711083015"

    def test_is_numeric(self) -> None:
        assert _is_numeric("82.5") is True
        assert _is_numeric("gamma") is False
