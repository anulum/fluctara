# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded causal probability adaptation
"""Projected policy updates from complete qualified proximal observations."""

from __future__ import annotations

from typing import cast

from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    PolicyState,
    PolicyUpdate,
    ProximalObservation,
    UpdateDisposition,
)
from fluctara.causal.integrity import (
    observation_digest,
    seal_policy_state,
    verify_assignment_receipt,
    verify_observation,
    verify_policy_state,
    verify_protocol,
)


def record_observation(
    *,
    protocol: CausalProtocol,
    receipt: AssignmentReceipt,
    outcome_value: float | None,
    missing_reason: str | None,
    adherence: float,
    timing_qualified: bool,
    carryover_contaminated: bool,
) -> ProximalObservation:
    """Bind exactly one outcome or missingness state to an assignment receipt."""

    if not verify_protocol(protocol) or not verify_assignment_receipt(receipt):
        raise ValueError("protocol or assignment receipt digest mismatch")
    if receipt.protocol_sha256 != protocol.protocol_sha256:
        raise ValueError("assignment receipt belongs to a different protocol")
    if (
        outcome_value is not None
        and not protocol.outcome_lower <= outcome_value <= protocol.outcome_upper
    ):
        raise ValueError("outcome_value lies outside the frozen scientific bounds")
    unchecked = ProximalObservation.model_construct(
        schema_id="fluctara.causal-observation.v1",
        protocol_sha256=protocol.protocol_sha256,
        assignment_receipt_sha256=receipt.receipt_sha256,
        decision_index=receipt.decision_index,
        outcome_value=outcome_value,
        missing_reason=missing_reason,
        adherence=adherence,
        timing_qualified=timing_qualified,
        carryover_contaminated=carryover_contaminated,
        observation_sha256="0" * 64,
    )
    return ProximalObservation.model_validate(
        {
            **unchecked.model_dump(mode="python", by_alias=True),
            "observation_sha256": observation_digest(unchecked),
        }
    )


def _validate_update(
    protocol: CausalProtocol,
    state: PolicyState,
    receipt: AssignmentReceipt,
    observation: ProximalObservation,
) -> None:
    if not verify_protocol(protocol):
        raise ValueError("protocol digest mismatch")
    if not verify_policy_state(state):
        raise ValueError("policy state digest mismatch")
    if not verify_assignment_receipt(receipt):
        raise ValueError("assignment receipt digest mismatch")
    if not verify_observation(observation):
        raise ValueError("observation digest mismatch")
    digests = {
        protocol.protocol_sha256,
        state.protocol_sha256,
        receipt.protocol_sha256,
        observation.protocol_sha256,
    }
    if len(digests) != 1:
        raise ValueError("policy, assignment, and observation must share one protocol")
    if observation.assignment_receipt_sha256 != receipt.receipt_sha256:
        raise ValueError("observation belongs to a different assignment receipt")
    if observation.decision_index != receipt.decision_index:
        raise ValueError("observation decision index does not match its assignment")
    if len(state.coefficients) != len(receipt.feature_values):
        raise ValueError("policy and assignment feature dimensions differ")


def update_policy(
    protocol: CausalProtocol,
    state: PolicyState,
    receipt: AssignmentReceipt,
    observation: ProximalObservation,
) -> PolicyUpdate:
    """Apply one bounded inverse-propensity policy-gradient update."""

    _validate_update(protocol, state, receipt, observation)
    disposition: UpdateDisposition | None = None
    if receipt.action is AssignedAction.NO_ACTION:
        disposition = UpdateDisposition.NO_ACTION
    elif observation.outcome_value is None:
        disposition = UpdateDisposition.OUTCOME_MISSING
    elif observation.adherence < protocol.minimum_adherence:
        disposition = UpdateDisposition.LOW_ADHERENCE
    elif not observation.timing_qualified:
        disposition = UpdateDisposition.TIMING_UNQUALIFIED
    elif observation.carryover_contaminated:
        disposition = UpdateDisposition.CARRYOVER_CONTAMINATED
    if disposition is not None:
        return PolicyUpdate(state=state, applied=False, disposition=disposition)

    outcome_value = cast(float, observation.outcome_value)
    probability = receipt.intervention_probability
    if not protocol.minimum_probability <= probability <= protocol.maximum_probability:
        raise ValueError("assignment probability lies outside protocol bounds")
    midpoint = (protocol.outcome_lower + protocol.outcome_upper) / 2.0
    half_range = (protocol.outcome_upper - protocol.outcome_lower) / 2.0
    reward = (outcome_value - midpoint) / half_range
    if not protocol.higher_is_better:
        reward = -reward
    action = float(receipt.action is AssignedAction.INTERVENTION)
    score = reward * (action - probability) / (probability * (1.0 - probability))
    bound = protocol.coefficient_bound
    coefficients = tuple(
        min(max(old + protocol.learning_rate * score * feature, -bound), bound)
        for old, feature in zip(state.coefficients, receipt.feature_values, strict=True)
    )
    updated = seal_policy_state(
        protocol_sha256=protocol.protocol_sha256,
        coefficients=coefficients,
        completed_updates=state.completed_updates + 1,
    )
    return PolicyUpdate(
        state=updated,
        applied=True,
        disposition=UpdateDisposition.APPLIED,
    )
