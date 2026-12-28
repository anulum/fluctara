# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signal frame conformance scenarios
"""Exercise the signal changes requested by a validated adapter replay suite."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import ValidationError

from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.conformance import (
    AdapterConformanceSuite,
    ConformanceFinding,
    ExpectedOutcome,
    PathologyExpectation,
    PathologyKind,
)
from fluctara.contracts.frames import MissingSpan, SamplingRate, SignalFrame

type _Observation = tuple[ExpectedOutcome, str]


def run_pathology(
    suite: AdapterConformanceSuite,
    expectation: PathologyExpectation,
) -> ConformanceFinding:
    """Run the requested fault scenario and compare the outcome with its expectation."""
    observed, detail = {
        PathologyKind.CORRUPT_PAYLOAD: _corrupt_payload,
        PathologyKind.RATE_DRIFT: _rate_drift,
        PathologyKind.GAP: _gap,
        PathologyKind.REORDER: _reorder,
        PathologyKind.CLOCK_RESET: _clock_reset,
    }[expectation.pathology](suite)
    return ConformanceFinding(
        scenario_id=expectation.scenario_id,
        pathology=expectation.pathology,
        expected_outcome=expectation.expected_outcome,
        observed_outcome=observed,
        passed=observed is expectation.expected_outcome,
        detail=detail,
    )


def _observe_signal_change(
    payload: Mapping[str, object],
    *,
    accepted: _Observation,
    expected_rejection: str | None = None,
) -> _Observation:
    """Report an intentional rejection and propagate errors in changes that must be valid."""
    try:
        SignalFrame.model_validate(payload)
    except ValidationError:
        if expected_rejection is None:
            raise
        return ExpectedOutcome.REJECTED, expected_rejection
    return accepted


def _corrupt_payload(suite: AdapterConformanceSuite) -> _Observation:
    """Check whether frame validation rejects a deliberately corrupted payload."""
    payload = suite.frames[0].model_dump(mode="json", by_alias=True)
    payload["samples"]["values"][0] = float("nan")
    return _observe_signal_change(
        payload,
        accepted=(ExpectedOutcome.DETECTED, "corrupt payload unexpectedly validated"),
        expected_rejection="non-finite payload rejected by canonical frame validation",
    )


def _rate_drift(suite: AdapterConformanceSuite) -> _Observation:
    """Check whether a shifted sample rate falls outside the declared channel limits."""
    frame = suite.frames[0]
    drifted = frame.model_copy(
        update={
            "sampling_rate": SamplingRate(
                numerator_hz=frame.sampling_rate.numerator_hz * 2,
                denominator=frame.sampling_rate.denominator,
            )
        }
    )
    if _frame_rate_supported(suite.capability, drifted):
        return ExpectedOutcome.ACCEPTED_EXPLICIT, "injected rate remains inside descriptor bounds"
    return ExpectedOutcome.DETECTED, "frame rate outside replay capability bounds detected"


def _gap(suite: AdapterConformanceSuite) -> _Observation:
    """Check that a bounded gap remains explicitly marked as missing."""
    frame = suite.frames[0]
    explicit = frame.model_copy(
        update={"missing": [MissingSpan(offset=0, length=1, reason="conformance.injected_gap")]}
    )
    return _observe_signal_change(
        explicit.model_dump(mode="json", by_alias=True),
        accepted=(
            ExpectedOutcome.ACCEPTED_EXPLICIT,
            "bounded gap retained as explicit missingness",
        ),
    )


def _reorder(suite: AdapterConformanceSuite) -> _Observation:
    """Test detection of a frame order regression within an epoch."""
    if len(suite.frames) < 2:
        return ExpectedOutcome.DETECTED, "suite has too few frames to establish ordering"
    first, second = suite.frames[:2]
    if _ordered(second, first):
        return ExpectedOutcome.ACCEPTED_EXPLICIT, "reversed frames remained ordered"
    return ExpectedOutcome.DETECTED, "sequence or tick regression within one epoch detected"


def _clock_reset(suite: AdapterConformanceSuite) -> _Observation:
    """Check that a clock reset is represented by a new epoch."""
    frame = suite.frames[0]
    reset_time = frame.time.model_copy(
        update={
            "epoch_id": f"{frame.time.epoch_id}:reset",
            "ticks": 0,
            "sequence": (frame.time.sequence or 0) + 1,
        }
    )
    reset = frame.model_copy(update={"time": reset_time, "frame_id": f"{frame.frame_id}:reset"})
    return _observe_signal_change(
        reset.model_dump(mode="json", by_alias=True),
        accepted=(
            ExpectedOutcome.ACCEPTED_EXPLICIT,
            "clock reset retained as an explicit new epoch",
        ),
    )


def _ordered(first: SignalFrame, second: SignalFrame) -> bool:
    """Check tick and sequence order for frames belonging to the same epoch."""
    if first.time.epoch_id != second.time.epoch_id:
        return True
    if first.time.ticks > second.time.ticks:
        return False
    first_sequence = first.time.sequence
    second_sequence = second.time.sequence
    return first_sequence is None or second_sequence is None or first_sequence < second_sequence


def _frame_rate_supported(
    capability: CapabilityDescriptor,
    frame: SignalFrame,
) -> bool:
    """Check the frame’s rational sample rate against the capability’s channel limits."""
    rate = frame.sampling_rate.numerator_hz / frame.sampling_rate.denominator
    return any(
        channel.rate.minimum_hz <= rate <= channel.rate.maximum_hz
        for channel in capability.channels
    )
