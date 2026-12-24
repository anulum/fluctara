# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adapter Replay Conformance
"""Deterministic replay conformance runner and hardware plug-in protocol."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from pydantic import ValidationError

from fluctara.contracts.capability import (
    CapabilityDescriptor,
    DeviceCapabilityState,
    DiscoveryEvent,
    canonical_capability_json,
)
from fluctara.contracts.conformance import (
    AdapterConformanceReceipt,
    AdapterConformanceSuite,
    ConformanceFinding,
    ExpectedOutcome,
    LifecycleFinding,
    PathologyExpectation,
    PathologyKind,
    conformance_suite_digest,
)
from fluctara.contracts.delivery import DeliveryReceipt, canonical_delivery_json
from fluctara.contracts.frames import MissingSpan, SamplingRate, SignalFrame
from fluctara.devices.capability import CapabilityDiscoveryService

_ZERO_DIGEST = "sha256:" + ("0" * 64)
_LIMITATIONS = (
    "Replay conformance does not qualify a physical device or setup.",
    "Live transport, firmware, operating-system, site and calibration evidence remain required.",
)


@runtime_checkable
class ConformanceAdapter(Protocol):
    """Protocol implemented by arbitrary sensor or actuator plug-ins.

    A plug-in reports observed capability and canonical evidence. It must not
    manufacture qualification; exact hardware-tuple qualification is supplied
    through the separate qualification registry.
    """

    @property
    def adapter_id(self) -> str:
        """Return the stable vendor-neutral adapter identifier."""
        ...

    @property
    def adapter_version(self) -> str:
        """Return the implementation version under test."""
        ...

    def capability_descriptor(self) -> CapabilityDescriptor:
        """Return the exact observed replay capability descriptor."""
        ...

    def signal_frames(self) -> Iterable[SignalFrame]:
        """Yield canonical sensor frames, or no frames for actuator-only adapters."""
        ...

    def lifecycle_events(self) -> Iterable[DiscoveryEvent]:
        """Yield monotonic permission, disconnect and reconnect events."""
        ...

    def delivery_receipts(self) -> Iterable[DeliveryReceipt]:
        """Yield canonical actuator delivery evidence, or no receipts for sensors."""
        ...


def suite_from_adapter(
    adapter: ConformanceAdapter,
    *,
    suite_id: str,
    expectations: Iterable[PathologyExpectation],
) -> AdapterConformanceSuite:
    """Capture a deterministic suite from a protocol-conforming adapter."""
    return AdapterConformanceSuite(
        schema="fluctara.adapter-conformance-suite.v1",
        suite_id=suite_id,
        suite_version=1,
        authority="replay",
        adapter_id=adapter.adapter_id,
        adapter_version=adapter.adapter_version,
        capability=adapter.capability_descriptor(),
        frames=tuple(adapter.signal_frames()),
        lifecycle_events=tuple(adapter.lifecycle_events()),
        delivery_receipts=tuple(adapter.delivery_receipts()),
        expectations=tuple(expectations),
    )


def run_conformance_suite(suite: AdapterConformanceSuite) -> AdapterConformanceReceipt:
    """Execute lifecycle, integrity and pathology checks deterministically."""
    lifecycle, final_state = _replay_lifecycle(suite)
    findings = tuple(_run_pathology(suite, expectation) for expectation in suite.expectations)
    frame_sha256 = tuple(_model_digest(frame) for frame in suite.frames)
    delivery_sha256 = tuple(
        _digest(canonical_delivery_json(receipt)) for receipt in suite.delivery_receipts
    )
    provisional = AdapterConformanceReceipt.model_construct(
        schema="fluctara.adapter-conformance-receipt.v1",
        receipt_id=f"{suite.suite_id}:receipt",
        suite_id=suite.suite_id,
        authority="replay",
        qualification_boundary="replay_conformance_only_not_hardware_qualification",
        suite_sha256=conformance_suite_digest(suite),
        capability_sha256=_digest(canonical_capability_json(suite.capability)),
        frame_sha256=frame_sha256,
        delivery_receipt_sha256=delivery_sha256,
        lifecycle=lifecycle,
        findings=findings,
        passed=all(item.passed for item in lifecycle) and all(item.passed for item in findings),
        limitations=_LIMITATIONS + (f"Final replay capability state: {final_state.value}.",),
        receipt_sha256=_ZERO_DIGEST,
    )
    payload = provisional.model_dump(mode="json", by_alias=True)
    payload["receipt_sha256"] = _receipt_digest(payload)
    return AdapterConformanceReceipt.model_validate(payload)


def verify_conformance_receipt(receipt: AdapterConformanceReceipt) -> bool:
    """Return whether a parsed receipt remains internally hash-consistent."""
    try:
        AdapterConformanceReceipt.model_validate(receipt.model_dump(mode="json", by_alias=True))
    except ValidationError:
        return False
    return True


def _replay_lifecycle(
    suite: AdapterConformanceSuite,
) -> tuple[tuple[LifecycleFinding, ...], DeviceCapabilityState]:
    """Replay discovery events and return lifecycle findings and the final capability state."""
    service = CapabilityDiscoveryService()
    current = service.record_descriptor("conformance", suite.capability)
    findings: list[LifecycleFinding] = []
    for event in suite.lifecycle_events:
        try:
            current = service.apply_event("conformance", event)
            passed = True
            state = current.state.value
        except LookupError, ValueError:
            passed = False
            state = "transition_rejected"
        findings.append(
            LifecycleFinding(
                event_id=event.event_id,
                revision=event.revision,
                resulting_state=state,
                passed=passed,
            )
        )
    return tuple(findings), current.state


def _run_pathology(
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


def _first_frame(suite: AdapterConformanceSuite) -> SignalFrame:
    """Require a signal frame and return the first one for the fault scenario."""
    if not suite.frames:
        raise ValueError("pathology checks require at least one signal frame")
    return suite.frames[0]


def _corrupt_payload(suite: AdapterConformanceSuite) -> tuple[ExpectedOutcome, str]:
    """Check whether frame validation rejects a deliberately corrupted payload."""
    payload = _first_frame(suite).model_dump(mode="json", by_alias=True)
    payload["samples"]["values"][0] = float("nan")
    try:
        SignalFrame.model_validate(payload)
    except ValidationError:
        return ExpectedOutcome.REJECTED, "non-finite payload rejected by canonical frame validation"
    return ExpectedOutcome.DETECTED, "corrupt payload unexpectedly validated"


def _rate_drift(suite: AdapterConformanceSuite) -> tuple[ExpectedOutcome, str]:
    """Check whether a shifted sample rate falls outside the declared channel limits."""
    frame = _first_frame(suite)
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


def _gap(suite: AdapterConformanceSuite) -> tuple[ExpectedOutcome, str]:
    """Check that a bounded gap remains explicitly marked as missing."""
    frame = _first_frame(suite)
    explicit = frame.model_copy(
        update={"missing": [MissingSpan(offset=0, length=1, reason="conformance.injected_gap")]}
    )
    SignalFrame.model_validate(explicit.model_dump(mode="json", by_alias=True))
    return ExpectedOutcome.ACCEPTED_EXPLICIT, "bounded gap retained as explicit missingness"


def _reorder(suite: AdapterConformanceSuite) -> tuple[ExpectedOutcome, str]:
    """Test detection of a frame order regression within an epoch."""
    if len(suite.frames) < 2:
        return ExpectedOutcome.DETECTED, "suite has too few frames to establish ordering"
    first, second = suite.frames[:2]
    if _ordered(second, first):
        return ExpectedOutcome.ACCEPTED_EXPLICIT, "reversed frames remained ordered"
    return ExpectedOutcome.DETECTED, "sequence or tick regression within one epoch detected"


def _clock_reset(suite: AdapterConformanceSuite) -> tuple[ExpectedOutcome, str]:
    """Check that a clock reset is represented by a new epoch."""
    frame = _first_frame(suite)
    reset_time = frame.time.model_copy(
        update={
            "epoch_id": f"{frame.time.epoch_id}:reset",
            "ticks": 0,
            "sequence": (frame.time.sequence or 0) + 1,
        }
    )
    reset = frame.model_copy(update={"time": reset_time, "frame_id": f"{frame.frame_id}:reset"})
    SignalFrame.model_validate(reset.model_dump(mode="json", by_alias=True))
    return ExpectedOutcome.ACCEPTED_EXPLICIT, "clock reset retained as an explicit new epoch"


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


def _model_digest(model: SignalFrame) -> str:
    """Hash a validated model using its canonical JSON field names and ordering."""
    canonical = json.dumps(
        model.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return _digest(canonical)


def _receipt_digest(payload: dict[str, object]) -> str:
    """Compute the receipt digest with its own digest field set to the zero value."""
    unsigned = dict(payload)
    unsigned["receipt_sha256"] = _ZERO_DIGEST
    canonical = json.dumps(
        unsigned,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return _digest(canonical)


def _digest(canonical: str) -> str:
    """Return a SHA-256 digest of the UTF-8 text with its algorithm prefix."""
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


__all__ = [
    "ConformanceAdapter",
    "run_conformance_suite",
    "suite_from_adapter",
    "verify_conformance_receipt",
]
