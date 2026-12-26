# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Acquisition quality contract tests
"""Keep provenance and transport faults separate from physiological values."""

from __future__ import annotations

import pytest

from fluctara.contracts.frames import (
    AuthorizationReference,
    BodySite,
    MissingSpan,
    QualityAnnotation,
    QualitySeverity,
    SignalFrame,
    TimeOrigin,
    TimeRole,
)
from fluctara.devices.acquisition import (
    AcquisitionMonitor,
    AcquisitionObservation,
    AcquisitionState,
)
from fluctara.devices.frames import SignalChannel, SignalFrameFactory


def _frame(
    *, sequence: int = 1, ticks: int = 100, epoch: str = "a", simulated: bool = True
) -> SignalFrame:
    factory = SignalFrameFactory(
        stream_id="test:acquisition",
        source_id="test:acquisition",
        source_kind="test.replay" if simulated else "test.live",
        channels=[SignalChannel("C3", "eeg.potential", "uV")],
        sample_rate_hz=8,
        epoch_id=epoch,
        simulated=simulated,
        authorization_refs=[
            AuthorizationReference(
                authority_id="test-consent",
                purpose_id="test",
                basis="consent",
                policy_version="v1",
            )
        ],
    )
    return factory.build([[1.0, 2.0]], ticks=ticks, sequence=sequence)


def _observe(
    monitor: AcquisitionMonitor, frame: object, *, stream: str = "s"
) -> AcquisitionObservation:
    return monitor.observe(
        frame,
        stream_key=stream,
        arrival_ns=1_000,
        arrival_epoch_id="host-1",
        retention_policy_ref=None,
    )


def test_provenance_is_value_free_and_never_invents_device_acquisition() -> None:
    monitor = AcquisitionMonitor()
    simulated = _frame()
    simulated.channels[0].body_site = BodySite(site_id="scalp.C3")
    simulated.calibration_refs.append("calibration-v1")
    observation = _observe(monitor, simulated)
    assert observation.state is AcquisitionState.CONTIGUOUS
    assert observation.continuity_ok
    assert observation.source_time == simulated.time
    assert observation.acquisition_time is None
    assert observation.source_simulated is True
    assert observation.arrival_time.ticks_ns == 1_000
    assert observation.arrival_time.uncertainty_ns is None
    assert observation.channels[0].unit_ucum == "uV"
    assert observation.channels[0].body_site == BodySite(site_id="scalp.C3")
    assert observation.calibration_refs == ("calibration-v1",)
    assert observation.authorization_refs[0].authority_id == "test-consent"
    assert observation.retention_policy_ref is None
    assert "samples" not in observation.model_dump()

    live = _frame(simulated=False)
    host = _observe(AcquisitionMonitor(), live)
    assert host.source_time is not None and host.source_time.role is TimeRole.HOST_RECEIVE
    assert host.acquisition_time is None
    measured_time = live.time.model_copy(
        update={"role": TimeRole.SOURCE_DEVICE, "origin": TimeOrigin.DEVICE_MEASURED}
    )
    measured = live.model_copy(update={"time": measured_time})
    assert _observe(AcquisitionMonitor(), measured).acquisition_time == measured_time


def test_transport_states_do_not_advance_cursor_on_duplicate_or_bad_frame() -> None:
    monitor = AcquisitionMonitor()
    first = _frame()
    second = _frame(sequence=2, ticks=200)
    assert _observe(monitor, first).state is AcquisitionState.CONTIGUOUS
    assert _observe(monitor, first).state is AcquisitionState.DUPLICATE
    conflict = first.model_copy(update={"frame_id": "different"})
    assert _observe(monitor, conflict).state is AcquisitionState.DUPLICATE_CONFLICT
    bad = first.model_dump(mode="json", by_alias=True)
    bad["samples"]["values"] = ["invalid", 2.0]
    assert _observe(monitor, bad).state is AcquisitionState.INVALID_FRAME
    assert _observe(monitor, second).state is AcquisitionState.CONTIGUOUS
    assert _observe(monitor, first).state is AcquisitionState.OUT_OF_ORDER
    assert (
        _observe(monitor, _frame(sequence=3, ticks=199)).state is AcquisitionState.CLOCK_REGRESSION
    )
    assert _observe(monitor, _frame(sequence=4, ticks=400)).state is AcquisitionState.SEQUENCE_GAP


def test_missing_quality_epoch_and_unsequenced_are_explicit() -> None:
    monitor = AcquisitionMonitor()
    assert _observe(monitor, _frame()).state is AcquisitionState.CONTIGUOUS
    missing = _frame(sequence=2, ticks=200)
    missing.missing = [MissingSpan(offset=0, length=1, reason="transport-loss")]
    assert _observe(monitor, missing).state is AcquisitionState.EXPLICIT_MISSING
    quality = _frame(sequence=3, ticks=300)
    quality.quality = [QualityAnnotation(code="test.invalid", severity=QualitySeverity.INVALID)]
    assert _observe(monitor, quality).state is AcquisitionState.INVALID_QUALITY
    assert (
        _observe(monitor, _frame(sequence=1, ticks=0, epoch="b")).state
        is AcquisitionState.NEW_EPOCH
    )
    assert (
        _observe(monitor, _frame(sequence=4, ticks=400, epoch="a")).state
        is AcquisitionState.OUT_OF_ORDER
    )
    unsequenced = _frame(sequence=2, ticks=100, epoch="b")
    unsequenced.time.sequence = None
    assert _observe(monitor, unsequenced).state is AcquisitionState.UNSEQUENCED


def test_bounds_and_invalid_inputs_fail_closed() -> None:
    with pytest.raises(ValueError, match="max_streams"):
        AcquisitionMonitor(max_streams=0)
    monitor = AcquisitionMonitor(max_streams=1)
    assert _observe(monitor, _frame(), stream="a").state is AcquisitionState.CONTIGUOUS
    with pytest.raises(ValueError, match="stream capacity"):
        _observe(monitor, _frame(), stream="b")
    with pytest.raises(ValueError, match="stream_key"):
        _observe(monitor, _frame(), stream="")
    with pytest.raises(ValueError, match="retention_policy_ref"):
        monitor.observe(
            _frame(), stream_key="a", arrival_ns=1, arrival_epoch_id="h", retention_policy_ref=""
        )
    with pytest.raises(ValueError, match="ticks_ns"):
        monitor.observe(
            _frame(), stream_key="a", arrival_ns=-1, arrival_epoch_id="h", retention_policy_ref=None
        )
    for index in range(1, 16):
        assert (
            _observe(monitor, _frame(epoch=f"epoch-{index}"), stream="a").state
            is AcquisitionState.NEW_EPOCH
        )


def test_a_device_can_be_paired_more_often_than_epochs_are_remembered() -> None:
    """The oldest epoch makes room, and every remembered one still cannot return."""
    monitor = AcquisitionMonitor()
    assert _observe(monitor, _frame(epoch="epoch-0")).state is AcquisitionState.CONTIGUOUS
    for index in range(1, 40):
        started = _observe(monitor, _frame(epoch=f"epoch-{index}"))
        assert started.state is AcquisitionState.NEW_EPOCH
        following = _observe(monitor, _frame(sequence=2, ticks=200, epoch=f"epoch-{index}"))
        assert following.state is AcquisitionState.CONTIGUOUS
    for index in range(24, 39):
        returned = _observe(monitor, _frame(sequence=3, ticks=300, epoch=f"epoch-{index}"))
        assert returned.state is AcquisitionState.OUT_OF_ORDER
