# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calibration passport contract and custody tests
"""Passport components keep their provenance, and measured provenance stays server-written."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fluctara.contracts.calibration_passport import (
    AudioLoopbackComponent,
    AudioLoopbackRefusalReason,
    BreathResonanceComponent,
    BreathResonanceProvenance,
    CalibrationComponents,
    CalibrationPassportInput,
    HearingComponent,
    IafComponent,
    IafProvenance,
    measured_anchors,
)
from fluctara.db.models import Base, GenericStore
from fluctara.personalization.calibration_passport import (
    IDEMPOTENCY_KEYS_KEPT,
    CalibrationPassportConflictError,
    CalibrationPassportService,
    CalibrationReferenceNotFoundError,
    forget_measured_anchors,
)
from fluctara.timing.analysis import build_loopback_upper_bound_report

NOW = datetime(2026, 11, 19, 8, 0, tzinfo=UTC)


def _iaf(provenance: IafProvenance = IafProvenance.USER_ENTERED, hz: float = 10.2) -> IafComponent:
    return IafComponent(iaf_hz=hz, provenance=provenance, measured_at=NOW)


def _breath(
    provenance: BreathResonanceProvenance = BreathResonanceProvenance.USER_ENTERED,
) -> BreathResonanceComponent:
    return BreathResonanceComponent(frequency_hz=0.1, provenance=provenance, measured_at=NOW)


def _input(
    key: str = "passport.1", revision: int = 0, **components: Any
) -> CalibrationPassportInput:
    return CalibrationPassportInput(
        idempotency_key=key,
        expected_revision=revision,
        components=CalibrationComponents(**components),
    )


def _record(service: CalibrationPassportService, request: CalibrationPassportInput) -> Any:
    return service.record("alice", request, display_profile_exists=lambda _id: False, now=NOW)


def test_a_naive_measurement_time_is_refused() -> None:
    """Every component measurement carries a UTC offset."""
    with pytest.raises(ValidationError, match="UTC offset"):
        IafComponent(
            iaf_hz=10.0, provenance=IafProvenance.USER_ENTERED, measured_at=datetime(2026, 1, 1)
        )


def test_hearing_thresholds_are_unique_per_ear_and_tone() -> None:
    """A staircase reports one threshold per ear and frequency."""
    row = {"ear": "left", "frequency_hz": 1000.0, "threshold_dbfs": -60.0}
    payload = {"output_device_label": "headphones", "thresholds": [row, row], "measured_at": NOW}
    with pytest.raises(ValidationError, match="repeat"):
        HearingComponent.model_validate(payload)


def test_only_both_measured_anchors_count_as_calibrated() -> None:
    """Typed or estimated anchors never make a passport calibrated."""
    measured = CalibrationComponents(
        iaf=_iaf(IafProvenance.MEASURED_EEG),
        breath_resonance=_breath(BreathResonanceProvenance.MEASURED_HRV_SWEEP),
    )
    assert measured_anchors(measured)
    assert not measured_anchors(CalibrationComponents(iaf=_iaf(IafProvenance.MEASURED_EEG)))
    assert not measured_anchors(
        CalibrationComponents(
            iaf=_iaf(IafProvenance.POPULATION_ESTIMATE), breath_resonance=_breath()
        )
    )


def test_revisions_are_numbered_and_stale_writes_are_refused() -> None:
    """A revision is written against the revision the client read."""
    service = CalibrationPassportService()
    assert service.current("alice") is None
    first = _record(service, _input(iaf=_iaf()))
    assert (first.revision, first.calibrated_anchors) == (1, False)
    with pytest.raises(CalibrationPassportConflictError, match="expected revision 0"):
        _record(service, _input("passport.2", 0, iaf=_iaf(hz=9.8)))
    second = _record(service, _input("passport.2", 1, iaf=_iaf(hz=9.8)))
    assert second.revision == 2
    assert second.passport_sha256 != first.passport_sha256
    assert service.current("alice") == second
    assert service.current("bob") is None


@pytest.mark.parametrize("stored", [False, True], ids=["memory", "database"])
def test_every_accepted_write_returns_its_revision(stored: bool) -> None:
    """A first write, a repeated one and a measured one each answer with a passport."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        service = CalibrationPassportService(db if stored else None)
        measured = _iaf(IafProvenance.MEASURED_EEG)
        assert service.record_measured("alice", iaf=measured, now=NOW).revision == 1
        request = _input(revision=1, iaf=measured, breath_resonance=_breath())
        assert [_record(service, request).revision for _ in range(2)] == [2, 2]
        assert service.record_measured("alice", iaf=measured, now=NOW).revision == 3
    engine.dispose()


def test_an_idempotency_key_replays_and_cannot_be_reused() -> None:
    """The same key and body replay the first result; another body with that key is refused."""
    service = CalibrationPassportService()
    first = _record(service, _input(iaf=_iaf()))
    assert _record(service, _input(iaf=_iaf())) == first
    with pytest.raises(CalibrationPassportConflictError, match="reused"):
        _record(service, _input(iaf=_iaf(hz=11.0)))


def test_old_idempotency_keys_are_dropped() -> None:
    """Only the most recent keys are kept, so the record cannot grow without bound."""
    service = CalibrationPassportService()
    for revision in range(IDEMPOTENCY_KEYS_KEPT + 2):
        _record(service, _input(f"passport.{revision}", revision, iaf=_iaf()))
    record = service._load_owned("passport", service._owner_key("alice"), "alice")
    assert record is not None
    assert len(record["inputs"]) == len(record["results"]) == IDEMPOTENCY_KEYS_KEPT
    assert "passport.0" not in record["inputs"]


def test_a_client_cannot_introduce_or_change_measured_provenance() -> None:
    """Measured anchors come only from the server; a client may carry them forward unchanged."""
    service = CalibrationPassportService()
    with pytest.raises(CalibrationPassportConflictError, match="written by the server"):
        _record(service, _input(iaf=_iaf(IafProvenance.MEASURED_EEG)))
    measured = service.record_measured(
        "alice",
        iaf=_iaf(IafProvenance.MEASURED_EEG),
        breath_resonance=_breath(BreathResonanceProvenance.MEASURED_HRV_SWEEP),
        now=NOW,
    )
    assert measured.calibrated_anchors
    carried = _record(
        service,
        _input(
            "passport.2",
            1,
            iaf=measured.components.iaf,
            breath_resonance=_breath(BreathResonanceProvenance.MEASURED_HRV_SWEEP),
        ),
    )
    assert carried.calibrated_anchors
    with pytest.raises(CalibrationPassportConflictError, match="iaf with measured provenance"):
        _record(service, _input("passport.3", 2, iaf=_iaf(IafProvenance.MEASURED_EEG, 11.0)))
    dropped = _record(service, _input("passport.4", 2, iaf=_iaf(hz=11.0)))
    assert not dropped.calibrated_anchors  # a typed value replaces the measured one honestly


def test_record_measured_keeps_other_components_and_refuses_typed_values() -> None:
    """The server writer adds measured components to the current revision only."""
    service = CalibrationPassportService()
    _record(service, _input(breath_resonance=_breath()))
    updated = service.record_measured("alice", iaf=_iaf(IafProvenance.MEASURED_EEG), now=NOW)
    assert updated.revision == 2
    assert updated.components.breath_resonance == _breath()
    assert not updated.calibrated_anchors
    with pytest.raises(ValueError, match="at least one"):
        service.record_measured("alice")
    with pytest.raises(ValueError, match="measured provenance"):
        service.record_measured("alice", breath_resonance=_breath())


def test_future_measurements_and_foreign_display_links_are_refused() -> None:
    """A measurement cannot lie ahead of the server clock; a display link must be owned."""
    service = CalibrationPassportService()
    later = IafComponent(
        iaf_hz=10.0, provenance=IafProvenance.USER_ENTERED, measured_at=NOW + timedelta(hours=1)
    )
    with pytest.raises(CalibrationPassportConflictError, match="future"):
        _record(service, _input(iaf=later))
    future_observed = NOW + timedelta(hours=1)
    future_report = build_loopback_upper_bound_report(
        output_device_label="Wired Studio Headphones",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[14.5, 14.5, 14.5],
        jitter_ms=0.0,
        peak_to_sidelobe_db=30.0,
        probe_kind="golay_pair_2048",
        observed_at=future_observed,
        expires_at=future_observed + timedelta(days=30),
        environment_tag="browser-audio-loopback",
    )
    future_loopback = AudioLoopbackComponent(
        measured_at=NOW,
        source_record_id=future_report.report_id,
        output_device_label="Wired Studio Headphones",
        sample_rate_hz=48_000,
        round_trip_latency_ms=14.5,
        max_round_trip_latency_ms=14.5,
        jitter_ms=0.0,
        peak_to_sidelobe_db=30.0,
        repeats=3,
        upper_bound_admitted=True,
        refusal_reason=AudioLoopbackRefusalReason.NONE,
        timing_report=future_report,
    )
    with pytest.raises(
        CalibrationPassportConflictError,
        match="audio_loopback timing_report observed_at is in the future",
    ):
        _record(service, _input(audio_loopback=future_loopback))
    linked = _input(
        display={"visual_calibration_profile_id": "visual.profile.1", "measured_at": NOW}
    )
    with pytest.raises(CalibrationReferenceNotFoundError):
        _record(service, linked)
    accepted = service.record("alice", linked, display_profile_exists=lambda _id: True, now=NOW)
    assert accepted.components.display is not None


def test_the_passport_is_sealed_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Health-adjacent calibration data never reaches the database in plain text."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "passport-phi-key")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        service = CalibrationPassportService(db)
        service.record(
            "alice", _input(iaf=_iaf()), display_profile_exists=lambda _id: False, now=NOW
        )
        row = db.query(GenericStore).filter(GenericStore.engine == "calibration_passports").one()
        assert row.user_id == "alice"
        assert "iaf_hz" not in row.data_json
        assert CalibrationPassportService(db).current("alice") is not None
        CalibrationPassportService(db).record_measured(
            "alice", iaf=_iaf(IafProvenance.MEASURED_EEG), now=NOW
        )
        assert forget_measured_anchors("alice", db) == 1
        assert forget_measured_anchors("alice", db) == 0


def test_a_malformed_stored_passport_is_refused_not_trusted() -> None:
    """A stored record that is not a passport mapping fails closed on read."""
    service = CalibrationPassportService()
    service._store(
        "passport", service._owner_key("alice"), {"passport": "tampered"}, user_id="alice"
    )
    with pytest.raises(CalibrationPassportConflictError, match="malformed"):
        service.current("alice")


def test_forget_measured_drops_only_the_measured_anchors() -> None:
    """After PUR-BIOMETRIC is withdrawn the measured anchors go; typed components stay."""
    service = CalibrationPassportService()
    assert service.forget_measured("alice", now=NOW) is None  # no passport
    service._store("passport", service._owner_key("empty"), {"passport": None}, user_id="empty")
    assert service.forget_measured("empty", now=NOW) is None  # empty stored record
    _record(service, _input(breath_resonance=_breath()))
    assert service.forget_measured("alice", now=NOW) is None  # nothing measured
    service.record_measured("alice", iaf=_iaf(IafProvenance.MEASURED_EEG), now=NOW)
    forgotten = service.forget_measured("alice", now=NOW)
    assert forgotten is not None
    assert forgotten.revision == 3
    assert forgotten.components.iaf is None
    assert forgotten.components.breath_resonance == _breath()
    assert service.current("alice") == forgotten
