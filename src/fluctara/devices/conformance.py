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
from itertools import islice
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ValidationError

from fluctara.contracts.capability import (
    CapabilityDescriptor,
    DeviceCapabilityState,
    DiscoveryEvent,
    canonical_capability_json,
)
from fluctara.contracts.conformance import (
    MAX_EVENTS,
    MAX_FINDINGS,
    MAX_FRAMES,
    MAX_RECEIPTS,
    AdapterConformanceReceipt,
    AdapterConformanceSuite,
    LifecycleFinding,
    PathologyExpectation,
    conformance_receipt_digest,
    conformance_suite_digest,
)
from fluctara.contracts.delivery import DeliveryReceipt, canonical_delivery_json
from fluctara.contracts.frames import SignalFrame
from fluctara.devices._conformance_probes import run_pathology as _run_pathology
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
        capability=_validated_snapshot(CapabilityDescriptor, adapter.capability_descriptor()),
        frames=_capture_records(SignalFrame, adapter.signal_frames(), MAX_FRAMES),
        lifecycle_events=_capture_records(DiscoveryEvent, adapter.lifecycle_events(), MAX_EVENTS),
        delivery_receipts=_capture_records(
            DeliveryReceipt, adapter.delivery_receipts(), MAX_RECEIPTS
        ),
        expectations=_capture_records(PathologyExpectation, expectations, MAX_FINDINGS),
    )


def _validated_snapshot[Record: BaseModel](model: type[Record], record: Record) -> Record:
    """Rebuild a record without retaining mutable fields from its producer."""
    return model.model_validate(record.model_dump(by_alias=True), strict=True)


def _capture_records[Record: BaseModel](
    model: type[Record], records: Iterable[Record], limit: int
) -> tuple[Record, ...]:
    """Copy each record before advancing the source, keeping one excess item for validation."""
    return tuple(_validated_snapshot(model, record) for record in islice(records, limit + 1))


def run_conformance_suite(suite: AdapterConformanceSuite) -> AdapterConformanceReceipt:
    """Execute lifecycle, integrity and pathology checks deterministically."""
    suite = _validated_snapshot(AdapterConformanceSuite, suite)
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
    payload["receipt_sha256"] = conformance_receipt_digest(provisional)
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


def _model_digest(model: SignalFrame) -> str:
    """Hash a validated model using its canonical JSON field names and ordering."""
    canonical = json.dumps(
        model.model_dump(mode="json", by_alias=True),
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
