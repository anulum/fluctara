# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical causal record integrity
"""Canonical SHA-256 sealing and verification for causal records."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel

from fluctara.causal.contracts import (
    AssignmentReceipt,
    CausalProtocol,
    CausalProtocolDesign,
    PolicyState,
    ProximalObservation,
)
from fluctara.causal.results import CalibrationReport


def canonical_sha256(payload: object) -> str:
    """Return a stable SHA-256 digest for a JSON-compatible value."""

    value: object = (
        payload.model_dump(mode="json", by_alias=True)
        if isinstance(payload, BaseModel)
        else payload
    )
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def seal_protocol(design: CausalProtocolDesign) -> CausalProtocol:
    """Seal one validated design into an immutable protocol."""

    payload = design.model_dump(mode="python", by_alias=True)
    return CausalProtocol.model_validate({**payload, "protocol_sha256": canonical_sha256(payload)})


def seal_policy_state(
    *, protocol_sha256: str, coefficients: tuple[float, ...], completed_updates: int
) -> PolicyState:
    """Seal bounded policy coefficients and their update ordinal."""

    payload = {
        "protocol_sha256": protocol_sha256,
        "coefficients": coefficients,
        "completed_updates": completed_updates,
    }
    return PolicyState(
        protocol_sha256=protocol_sha256,
        coefficients=coefficients,
        completed_updates=completed_updates,
        state_sha256=canonical_sha256(payload),
    )


def assignment_receipt_digest(receipt: AssignmentReceipt) -> str:
    """Return the canonical digest of an assignment excluding its digest field."""

    payload = receipt.model_dump(mode="json", by_alias=True, exclude={"receipt_sha256"})
    return canonical_sha256(payload)


def observation_digest(observation: ProximalObservation) -> str:
    """Return the canonical digest of an observation excluding its digest field."""

    payload = observation.model_dump(mode="json", by_alias=True, exclude={"observation_sha256"})
    return canonical_sha256(payload)


def calibration_report_digest(report: CalibrationReport) -> str:
    """Return the canonical digest of a report excluding its digest field."""

    payload = report.model_dump(mode="json", by_alias=True, exclude={"report_sha256"})
    return canonical_sha256(payload)


def verify_protocol(protocol: CausalProtocol) -> bool:
    """Return whether a protocol digest authenticates every frozen field."""

    payload = protocol.model_dump(mode="json", by_alias=True, exclude={"protocol_sha256"})
    return protocol.protocol_sha256 == canonical_sha256(payload)


def verify_policy_state(state: PolicyState) -> bool:
    """Return whether a policy-state digest authenticates its contents."""

    payload = state.model_dump(mode="json", exclude={"state_sha256"})
    return state.state_sha256 == canonical_sha256(payload)


def verify_assignment_receipt(receipt: AssignmentReceipt) -> bool:
    """Return whether an assignment receipt is untampered."""

    return receipt.receipt_sha256 == assignment_receipt_digest(receipt)


def verify_observation(observation: ProximalObservation) -> bool:
    """Return whether an observation digest authenticates its contents."""

    return observation.observation_sha256 == observation_digest(observation)


def verify_calibration_report(report: CalibrationReport) -> bool:
    """Return whether a calibration report is untampered."""

    return report.report_sha256 == calibration_report_digest(report)
