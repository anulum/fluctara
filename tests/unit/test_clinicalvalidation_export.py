# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Validation Export
"""Tests for clinical data export.

Covers EDF+ header construction with single and multiple signals including the
version, continuity flag, patient id and per-signal field encoding, BIDS
sidecar JSON across the minimal form and every optional field (institution,
protocol, duration and EVS), the participants row with and without age, and the
consent ledger covering recording, withdrawal with the no-entries and
already-withdrawn guards, consent state, and history. Pure logic, no Rust path.
"""

from __future__ import annotations

import json

from fluctara.clinicalvalidation.export import (
    BIDSMetadata,
    ConsentLedger,
    EDFHeader,
    EDFSignal,
)


class TestEDFSignal:
    def test_defaults(self) -> None:
        sig = EDFSignal(label="EEG Fp1")
        assert sig.physical_dimension == "uV"
        assert sig.digital_min == -32768
        assert sig.samples_per_record == 256

    def test_custom_fields(self) -> None:
        sig = EDFSignal(label="ECG", physical_dimension="mV", samples_per_record=512)
        assert sig.physical_dimension == "mV"
        assert sig.samples_per_record == 512


class TestEDFHeader:
    def test_single_signal_length(self) -> None:
        header = EDFHeader(signals=[EDFSignal(label="EEG")])
        raw = header.build_header_bytes()
        assert len(raw) == 512  # 256 main + 256 signal

    def test_multi_signal_length(self) -> None:
        header = EDFHeader(signals=[EDFSignal(label="EEG Fp1"), EDFSignal(label="ECG")])
        raw = header.build_header_bytes()
        assert len(raw) == 768  # 256 main + 2 × 256

    def test_version_prefix(self) -> None:
        raw = EDFHeader(signals=[EDFSignal(label="EEG")]).build_header_bytes()
        assert raw[:8] == b"0       "

    def test_edf_plus_continuous_flag(self) -> None:
        raw = EDFHeader(signals=[EDFSignal(label="EEG")]).build_header_bytes()
        assert b"EDF+C" in raw

    def test_patient_and_signal_labels_encoded(self) -> None:
        header = EDFHeader(
            patient_id="SUBJ_01", signals=[EDFSignal(label="EEG Fp1"), EDFSignal(label="ECG")]
        )
        raw = header.build_header_bytes()
        assert b"SUBJ_01" in raw
        assert b"EEG Fp1" in raw
        assert b"ECG" in raw

    def test_explicit_date_and_time(self) -> None:
        header = EDFHeader(
            start_date="01.01.26", start_time="12.00.00", signals=[EDFSignal(label="EEG")]
        )
        raw = header.build_header_bytes()
        assert b"01.01.26" in raw
        assert b"12.00.00" in raw


class TestBIDSMetadata:
    def test_minimal_json_omits_optional(self) -> None:
        meta = BIDSMetadata()
        parsed = json.loads(meta.to_json())
        assert parsed["TaskName"] == "entrainment"
        assert parsed["SamplingFrequency"] == 256.0
        assert "InstitutionName" not in parsed
        assert "FluctaraProtocolID" not in parsed
        assert "RecordingDuration" not in parsed
        assert "FluctaraEVSGrade" not in parsed

    def test_full_json_includes_every_optional(self) -> None:
        meta = BIDSMetadata(
            institution_name="Anulum Clinic",
            institution_address="Marbach SG",
            protocol_id="gamma_40hz",
            protocol_name="Gamma 40 Hz",
            session_duration_s=1800.0,
            evs_grade="A",
            evs_avg=82.5,
        )
        parsed = json.loads(meta.to_json())
        assert parsed["InstitutionName"] == "Anulum Clinic"
        assert parsed["InstitutionAddress"] == "Marbach SG"
        assert parsed["FluctaraProtocolID"] == "gamma_40hz"
        assert parsed["FluctaraProtocolName"] == "Gamma 40 Hz"
        assert parsed["RecordingDuration"] == 1800.0
        assert parsed["FluctaraEVSGrade"] == "A"
        assert parsed["FluctaraEVSAvg"] == 82.5
        assert not [key for key in parsed if key.startswith("Fluctuara")]

    def test_evs_avg_zero_is_included(self) -> None:
        # 0.0 is not None, so the EVS average is still emitted.
        parsed = json.loads(BIDSMetadata(evs_avg=0.0).to_json())
        assert parsed["FluctaraEVSAvg"] == 0.0

    def test_participants_row_with_age(self) -> None:
        row = BIDSMetadata().to_participants_row("sub-001", age=45)
        assert row["participant_id"] == "sub-001"
        assert row["age"] == 45

    def test_participants_row_without_age(self) -> None:
        row = BIDSMetadata().to_participants_row("sub-002")
        assert row == {"participant_id": "sub-002"}


class TestConsentLedger:
    def test_record_and_consented(self) -> None:
        ledger = ConsentLedger()
        entry = ledger.record_consent("u1", "v2.0")
        assert entry.consent_version == "v2.0"
        assert ledger.is_consented("u1") is True

    def test_withdraw(self) -> None:
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v2.0")
        assert ledger.withdraw_consent("u1") is True
        assert ledger.is_consented("u1") is False

    def test_withdraw_without_consent_returns_false(self) -> None:
        assert ConsentLedger().withdraw_consent("unknown") is False

    def test_withdraw_twice_returns_false(self) -> None:
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v2.0")
        assert ledger.withdraw_consent("u1") is True
        assert ledger.withdraw_consent("u1") is False

    def test_not_consented_by_default(self) -> None:
        assert ConsentLedger().is_consented("nobody") is False

    def test_history_tracks_all_versions(self) -> None:
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v1.0")
        ledger.record_consent("u1", "v2.0")
        history = ledger.get_history("u1")
        assert len(history) == 2
        assert [e.consent_version for e in history] == ["v1.0", "v2.0"]

    def test_history_empty_for_unknown(self) -> None:
        assert ConsentLedger().get_history("nobody") == []
