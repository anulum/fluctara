# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Phase W
"""Phase W tests: GENUS battery expansion, adaptive protocols, EDF+/BIDS export, HL7."""

from __future__ import annotations

from datetime import UTC, datetime

from fluctara.clinical.cognitive_battery import CognitiveBattery, TestType
from fluctara.clinical.hl7 import (
    Observation,
    PatientInfo,
    build_msh,
    build_obx,
    build_oru_r01,
    build_pid,
    session_to_observations,
)
from fluctara.clinicalvalidation.export import (
    BIDSMetadata,
    ConsentLedger,
    EDFHeader,
    EDFSignal,
)
from fluctara.protocols.adaptive import (
    AdaptiveProtocolEngine,
    OptimizationGoal,
    SessionRecord,
)

# --- GENUS battery: new tests ---


class TestStroop:
    def test_normal_performance(self):
        bat = CognitiveBattery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=30.0)
        assert r.test_type == TestType.STROOP
        # 10s interference < 12s mean → above average
        assert r.normalized_score > 50.0
        assert "excellent" in r.interpretation or "good" in r.interpretation

    def test_high_interference(self):
        bat = CognitiveBattery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=45.0)
        # 25s interference, well above 12s mean
        assert r.normalized_score < 50.0

    def test_errors_reduce_score(self):
        bat = CognitiveBattery()
        r1 = bat.score_stroop("u1", 20.0, 30.0, errors=0)
        r2 = bat.score_stroop("u2", 20.0, 30.0, errors=5)
        assert r2.normalized_score < r1.normalized_score


class TestNBack:
    def test_good_performance(self):
        bat = CognitiveBattery()
        r = bat.score_n_back("u1", hits=18, misses=2, false_alarms=1, n_level=2)
        assert r.test_type == TestType.N_BACK
        assert r.normalized_score > 50.0
        assert "2-back" in r.interpretation

    def test_chance_performance(self):
        bat = CognitiveBattery()
        r = bat.score_n_back("u1", hits=10, misses=10, false_alarms=10)
        assert r.normalized_score < 50.0

    def test_raw_is_d_prime(self):
        bat = CognitiveBattery()
        r = bat.score_n_back("u1", hits=20, misses=0, false_alarms=0)
        assert r.raw_score > 3.0  # d' should be high


class TestClockDrawing:
    def test_perfect_score(self):
        bat = CognitiveBattery()
        r = bat.score_clock_drawing("u1", True, True, True, True, True, True)
        assert r.test_type == TestType.CLOCK_DRAWING
        assert r.raw_score == 6.0
        assert r.normalized_score == 100.0
        assert r.interpretation == "normal"

    def test_impaired(self):
        bat = CognitiveBattery()
        r = bat.score_clock_drawing("u1", True, True, False, False, True, False)
        assert r.raw_score == 3.0
        assert "mild impairment" in r.interpretation


class TestADASCog:
    def test_normal_cognition(self):
        bat = CognitiveBattery()
        r = bat.score_adas_cog("u1", 1, 0, 0, 1, 0, 0, 1)
        assert r.test_type == TestType.ADAS_COG
        assert r.raw_score == 3.0
        assert "normal" in r.interpretation

    def test_severe(self):
        bat = CognitiveBattery()
        r = bat.score_adas_cog("u1", 10, 8, 5, 7, 6, 8, 10)
        assert r.raw_score == 54.0
        assert "severe" in r.interpretation

    def test_inverted_normalization(self):
        bat = CognitiveBattery()
        r = bat.score_adas_cog("u1", 0, 0, 0, 0, 0, 0, 0)
        assert r.normalized_score == 100.0


class TestCDRSB:
    def test_no_impairment(self):
        bat = CognitiveBattery()
        r = bat.score_cdr_sb("u1", 0, 0, 0, 0, 0, 0)
        assert r.raw_score == 0.0
        assert r.interpretation == "no impairment"

    def test_mild(self):
        bat = CognitiveBattery()
        r = bat.score_cdr_sb("u1", 1.0, 1.0, 1.0, 1.0, 1.0, 0.5)
        assert r.raw_score == 5.5
        assert "mild" in r.interpretation


# --- Adaptive Protocol Engine ---


class TestAdaptiveEngine:
    def _make_record(self, user_id: str, protocol: str, avg_ent: float, **kw) -> SessionRecord:
        return SessionRecord(
            session_id=f"s_{avg_ent}",
            user_id=user_id,
            timestamp=datetime.now(UTC),
            protocol_name=protocol,
            duration_s=1800,
            avg_entrainment=avg_ent,
            **kw,
        )

    def test_new_profile_defaults(self):
        engine = AdaptiveProtocolEngine()
        p = engine.get_profile("user1")
        assert p.response_pattern.value == "multimodal"
        assert p.sessions_analyzed == 0

    def test_record_updates_profile(self):
        engine = AdaptiveProtocolEngine()
        rec = self._make_record(
            "u1", "deep_relaxation", 75.0, modality_scores={"audio_binaural": 0.9}
        )
        engine.record_session(rec)
        p = engine.get_profile("u1")
        assert p.sessions_analyzed == 1
        assert p.modality_effectiveness["audio_binaural"] > 0.5

    def test_optimize_insufficient_data(self):
        engine = AdaptiveProtocolEngine()
        opt = engine.optimize("u1", "deep_relaxation")
        assert opt.confidence < 0.5
        assert "Insufficient" in opt.rationale[0]

    def test_optimize_with_history(self):
        engine = AdaptiveProtocolEngine()
        for i in range(5):
            rec = self._make_record(
                "u1",
                "deep_relaxation",
                60.0 + i * 5,
                parameters={"intensity": 0.5 + i * 0.05, "ramp_s": 30.0},
            )
            engine.record_session(rec)
        opt = engine.optimize("u1", "deep_relaxation")
        assert opt.confidence >= 0.5
        assert opt.predicted_effectiveness > 0

    def test_goal_deep_state_extends_ramp(self):
        engine = AdaptiveProtocolEngine()
        opt = engine.optimize("u1", "deep_relaxation", OptimizationGoal.DEEP_STATE)
        assert opt.parameters.get("ramp_s", 0) >= 30.0

    def test_recommend_modalities(self):
        engine = AdaptiveProtocolEngine()
        recs = engine.recommend_modalities("u1", "theta", max_n=3)
        assert len(recs) == 3
        assert all("modality" in r for r in recs)

    def test_alternatives_exclude_current(self):
        engine = AdaptiveProtocolEngine()
        opt = engine.optimize("u1", "gamma_40hz")
        assert "gamma_40hz" not in opt.alternatives

    def test_insights_no_history(self):
        engine = AdaptiveProtocolEngine()
        ins = engine.get_insights("u1")
        assert ins["sessions"] == 0

    def test_insights_with_history(self):
        engine = AdaptiveProtocolEngine()
        for score in [60, 70, 80]:
            engine.record_session(self._make_record("u1", "focus", float(score)))
        ins = engine.get_insights("u1")
        assert ins["sessions"] == 3
        assert ins["avg_entrainment"] == 70.0

    def test_iaf_detection(self):
        engine = AdaptiveProtocolEngine()
        rec = self._make_record("u1", "alpha", 65.0, eeg_alpha_peak=10.5)
        engine.record_session(rec)
        p = engine.get_profile("u1")
        assert p.iaf_hz == 10.5


# --- EDF+ / BIDS Export ---


class TestEDFHeader:
    def test_header_bytes_length(self):
        header = EDFHeader(
            signals=[EDFSignal(label="EEG Fp1"), EDFSignal(label="ECG")],
        )
        raw = header.build_header_bytes()
        # 256 main + 2 * 256 signals = 768
        assert len(raw) == 768

    def test_header_starts_with_version(self):
        header = EDFHeader(signals=[EDFSignal(label="EEG")])
        raw = header.build_header_bytes()
        assert raw[:8] == b"0       "

    def test_edf_plus_continuous(self):
        header = EDFHeader(signals=[EDFSignal(label="EEG")])
        raw = header.build_header_bytes()
        assert b"EDF+C" in raw

    def test_patient_id_in_header(self):
        header = EDFHeader(patient_id="TEST_PATIENT", signals=[EDFSignal(label="EEG")])
        raw = header.build_header_bytes()
        assert b"TEST_PATIENT" in raw


class TestBIDSMetadata:
    def test_json_output(self):
        meta = BIDSMetadata(
            task_name="gamma40",
            protocol_id="gamma_40hz",
            evs_grade="A",
            evs_avg=82.5,
        )
        js = meta.to_json()
        import json

        parsed = json.loads(js)
        assert parsed["TaskName"] == "gamma40"
        assert parsed["FluctuaraEVSGrade"] == "A"
        assert parsed["SamplingFrequency"] == 256.0

    def test_participants_row(self):
        meta = BIDSMetadata()
        row = meta.to_participants_row("sub-001", age=45)
        assert row["participant_id"] == "sub-001"
        assert row["age"] == 45


class TestConsentLedger:
    def test_record_and_check(self):
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v2.0")
        assert ledger.is_consented("u1") is True

    def test_withdraw(self):
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v2.0")
        assert ledger.withdraw_consent("u1") is True
        assert ledger.is_consented("u1") is False

    def test_not_consented_by_default(self):
        ledger = ConsentLedger()
        assert ledger.is_consented("unknown") is False

    def test_history(self):
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v1.0")
        ledger.record_consent("u1", "v2.0")
        assert len(ledger.get_history("u1")) == 2


# --- HL7 v2.5 ---


class TestHL7:
    def test_msh_segment(self):
        msh = build_msh(sending_app="FLUCTARA", message_type="ORU^R01")
        assert msh.startswith("MSH|")
        assert "FLUCTARA" in msh
        assert "ORU^R01" in msh
        assert "2.5" in msh

    def test_pid_segment(self):
        patient = PatientInfo("P001", "Doe", "John", "19800115", "M")
        pid = build_pid(patient)
        assert "PID|" in pid
        assert "Doe^John" in pid
        assert "19800115" in pid

    def test_obx_numeric(self):
        obs = Observation("EVS_AVG", "EVS Average", "82.5", "%")
        obx = build_obx(obs)
        assert "OBX|" in obx
        assert "NM" in obx  # numeric type
        assert "82.5" in obx

    def test_obx_string(self):
        obs = Observation("PROTOCOL", "Protocol ID", "gamma_40hz")
        obx = build_obx(obs)
        assert "ST" in obx  # string type

    def test_pid_escapes_separator_injection(self):
        # A name carrying HL7 separators must not forge new fields/components.
        pid = build_pid(PatientInfo("P001", "Smith|Jr", "A^B&C"))
        clean = build_pid(PatientInfo("P001", "Doe", "John"))
        # The injected "|" is escaped, so the segment keeps the same field count.
        assert len(pid.split("|")) == len(clean.split("|"))
        assert "Smith\\F\\Jr^A\\S\\B\\T\\C" in pid
        assert "Smith|Jr" not in pid  # the raw separator is gone

    def test_obx_escapes_value_injection(self):
        obx = build_obx(Observation("X", "Disp", "val|with^seps"))
        clean = build_obx(Observation("X", "Disp", "clean"))
        assert len(obx.split("|")) == len(clean.split("|"))
        assert "\\F\\" in obx and "\\S\\" in obx

    def test_full_oru_message(self):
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

    def test_session_to_observations(self):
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
