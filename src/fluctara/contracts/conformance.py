# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Replay Conformance Contract
"""Versioned deterministic adapter replay-conformance contracts.

These records establish only that an adapter reproduces canonical fixtures and
detects declared pathologies. They never qualify a physical device, setup,
actuator, calibration, protocol, safety state, scientific measure, or effect.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.contracts.capability import (
    CapabilityDescriptor,
    DiscoveryAuthority,
    DiscoveryEvent,
)
from fluctara.contracts.delivery import DeliveryReceipt
from fluctara.contracts.frames import SignalFrame

CONFORMANCE_SUITE_SCHEMA_V1 = "fluctara.adapter-conformance-suite.v1"
CONFORMANCE_RECEIPT_SCHEMA_V1 = "fluctara.adapter-conformance-receipt.v1"
REPLAY_QUALIFICATION_BOUNDARY = "replay_conformance_only_not_hardware_qualification"
MAX_FRAMES = 4_096
MAX_EVENTS = 256
MAX_RECEIPTS = 256
MAX_FINDINGS = 256

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class StrictModel(BaseModel):
    """Closed conformance wire record."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class PathologyKind(StrEnum):
    """Required deterministic failure-injection scenario."""

    CORRUPT_PAYLOAD = "corrupt_payload"
    RATE_DRIFT = "rate_drift"
    GAP = "gap"
    REORDER = "reorder"
    CLOCK_RESET = "clock_reset"


class ExpectedOutcome(StrEnum):
    """Expected runner disposition for a pathology."""

    REJECTED = "rejected"
    DETECTED = "detected"
    ACCEPTED_EXPLICIT = "accepted_explicit"


class PathologyExpectation(StrictModel):
    """One fixture-owned expected pathology decision."""

    scenario_id: Identifier
    pathology: PathologyKind
    expected_outcome: ExpectedOutcome


class AdapterConformanceSuite(StrictModel):
    """Vendor-neutral deterministic input bundle for one adapter."""

    schema_id: Literal["fluctara.adapter-conformance-suite.v1"] = Field(alias="schema")
    suite_id: Identifier
    suite_version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    authority: Literal["replay"]
    adapter_id: Identifier
    adapter_version: Identifier
    capability: CapabilityDescriptor
    frames: tuple[SignalFrame, ...] = Field(default=(), max_length=MAX_FRAMES)
    lifecycle_events: tuple[DiscoveryEvent, ...] = Field(default=(), max_length=MAX_EVENTS)
    delivery_receipts: tuple[DeliveryReceipt, ...] = Field(
        default=(),
        max_length=MAX_RECEIPTS,
    )
    expectations: tuple[PathologyExpectation, ...] = Field(
        default=(),
        max_length=MAX_FINDINGS,
    )

    @model_validator(mode="after")
    def validate_suite(self) -> AdapterConformanceSuite:
        """Require replay authority, complete scenarios and coherent identities."""

        if self.capability.authority is not DiscoveryAuthority.REPLAY:
            raise ValueError("conformance capability authority must be replay")
        if not self.frames and not self.delivery_receipts:
            raise ValueError("conformance suite requires frames or delivery receipts")
        if any(frame.source.simulated is not True for frame in self.frames):
            raise ValueError("conformance frames must remain explicitly simulated replay")
        if any(event.device_id != self.capability.descriptor_id for event in self.lifecycle_events):
            raise ValueError("lifecycle event device must match the capability descriptor")
        scenario_ids = [expectation.scenario_id for expectation in self.expectations]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("pathology scenario IDs must be unique")
        pathologies = [expectation.pathology for expectation in self.expectations]
        if self.frames and (
            set(pathologies) != set(PathologyKind) or len(pathologies) != len(PathologyKind)
        ):
            raise ValueError("suite must declare each required pathology exactly once")
        if not self.frames and pathologies:
            raise ValueError("receipt-only suites cannot declare signal pathologies")
        return self


class ConformanceFinding(StrictModel):
    """Observed outcome for one injected pathology."""

    scenario_id: Identifier
    pathology: PathologyKind
    expected_outcome: ExpectedOutcome
    observed_outcome: ExpectedOutcome
    passed: bool
    detail: Annotated[str, Field(min_length=1, max_length=512)]

    @model_validator(mode="after")
    def validate_decision(self) -> ConformanceFinding:
        """Keep the pass bit equal to expected-versus-observed equality."""

        if self.passed != (self.expected_outcome is self.observed_outcome):
            raise ValueError("finding passed flag disagrees with its outcomes")
        return self


class LifecycleFinding(StrictModel):
    """Observed monotonic capability transition."""

    event_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    resulting_state: Identifier
    passed: bool


class AdapterConformanceReceipt(StrictModel):
    """Hash-bound deterministic replay result."""

    schema_id: Literal["fluctara.adapter-conformance-receipt.v1"] = Field(alias="schema")
    receipt_id: Identifier
    suite_id: Identifier
    authority: Literal["replay"]
    qualification_boundary: Literal["replay_conformance_only_not_hardware_qualification"]
    suite_sha256: Digest
    capability_sha256: Digest
    frame_sha256: tuple[Digest, ...] = Field(max_length=MAX_FRAMES)
    delivery_receipt_sha256: tuple[Digest, ...] = Field(max_length=MAX_RECEIPTS)
    lifecycle: tuple[LifecycleFinding, ...] = Field(max_length=MAX_EVENTS)
    findings: tuple[ConformanceFinding, ...] = Field(default=(), max_length=MAX_FINDINGS)
    passed: bool
    limitations: tuple[Annotated[str, Field(min_length=1, max_length=256)], ...] = Field(
        min_length=1,
        max_length=32,
    )
    receipt_sha256: Digest

    @model_validator(mode="after")
    def validate_receipt(self) -> AdapterConformanceReceipt:
        """Verify decision truth and the embedded canonical digest."""

        expected_pass = all(item.passed for item in self.lifecycle) and all(
            item.passed for item in self.findings
        )
        if self.passed != expected_pass:
            raise ValueError("receipt passed flag disagrees with findings")
        expected_digest = conformance_receipt_digest(self)
        if self.receipt_sha256 != expected_digest:
            raise ValueError("conformance receipt digest is invalid")
        return self


ConformanceContract = AdapterConformanceSuite | AdapterConformanceReceipt


def canonical_conformance_json(contract: ConformanceContract) -> str:
    """Return recursively sorted compact UTF-8 JSON."""

    return json.dumps(
        contract.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def conformance_suite_digest(suite: AdapterConformanceSuite) -> str:
    """Return the canonical suite digest."""

    return _digest(canonical_conformance_json(suite))


def conformance_receipt_digest(receipt: AdapterConformanceReceipt) -> str:
    """Return the canonical receipt digest with its digest field blanked."""

    payload = receipt.model_dump(mode="json", by_alias=True)
    payload["receipt_sha256"] = "sha256:" + ("0" * 64)
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return _digest(canonical)


def parse_conformance_contract(
    payload: str | bytes | Mapping[str, Any],
) -> ConformanceContract:
    """Parse one supported conformance suite or receipt."""

    decoded = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    if not isinstance(decoded, Mapping):
        raise ValueError("conformance contract must be a JSON object")
    data = dict(decoded)
    schema = data.get("schema")
    if schema == CONFORMANCE_SUITE_SCHEMA_V1:
        return AdapterConformanceSuite.model_validate(data)
    if schema == CONFORMANCE_RECEIPT_SCHEMA_V1:
        return AdapterConformanceReceipt.model_validate(data)
    raise ValueError(f"unsupported conformance schema: {schema!r}")


def _digest(canonical: str) -> str:
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


__all__ = [
    "CONFORMANCE_RECEIPT_SCHEMA_V1",
    "CONFORMANCE_SUITE_SCHEMA_V1",
    "REPLAY_QUALIFICATION_BOUNDARY",
    "AdapterConformanceReceipt",
    "AdapterConformanceSuite",
    "ConformanceFinding",
    "ExpectedOutcome",
    "LifecycleFinding",
    "PathologyExpectation",
    "PathologyKind",
    "canonical_conformance_json",
    "conformance_receipt_digest",
    "conformance_suite_digest",
    "parse_conformance_contract",
]
