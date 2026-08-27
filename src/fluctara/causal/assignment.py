# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic causal assignment proposals
"""Safety-dominant offline assignment and exact replay verification."""

from __future__ import annotations

from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    DecisionState,
    DecisionVeto,
    PolicyState,
)
from fluctara.causal.integrity import (
    assignment_receipt_digest,
    seal_policy_state,
    verify_assignment_receipt,
    verify_policy_state,
    verify_protocol,
)
from fluctara.causal.native import bounded_probability, deterministic_draw


def initial_policy_state(protocol: CausalProtocol) -> PolicyState:
    """Create the authenticated zero-coefficient policy for a frozen protocol."""

    if not verify_protocol(protocol):
        raise ValueError("protocol digest mismatch")
    return seal_policy_state(
        protocol_sha256=protocol.protocol_sha256,
        coefficients=(0.0,) * len(protocol.feature_names),
        completed_updates=0,
    )


def _validate_inputs(protocol: CausalProtocol, policy: PolicyState, state: DecisionState) -> None:
    if not verify_protocol(protocol):
        raise ValueError("protocol digest mismatch")
    if not verify_policy_state(policy):
        raise ValueError("policy state digest mismatch")
    if policy.protocol_sha256 != protocol.protocol_sha256:
        raise ValueError("policy state belongs to a different protocol")
    if state.protocol_sha256 != protocol.protocol_sha256:
        raise ValueError("decision state belongs to a different protocol")
    if len(policy.coefficients) != len(protocol.feature_names):
        raise ValueError("policy coefficient count does not match protocol features")
    if len(state.feature_values) != len(protocol.feature_names):
        raise ValueError("decision feature count does not match protocol features")
    if any(abs(value) > protocol.feature_bound for value in state.feature_values):
        raise ValueError("decision feature exceeds the frozen feature bound")
    if any(abs(value) > protocol.coefficient_bound for value in policy.coefficients):
        raise ValueError("policy coefficient exceeds the frozen coefficient bound")


def _vetoes(protocol: CausalProtocol, state: DecisionState) -> tuple[DecisionVeto, ...]:
    vetoes: list[DecisionVeto] = []
    if state.protocol_stopped:
        vetoes.append(DecisionVeto.PROTOCOL_STOPPED)
    if not state.available:
        vetoes.append(DecisionVeto.UNAVAILABLE)
    if not state.safety_eligible:
        vetoes.append(DecisionVeto.SAFETY_INELIGIBLE)
    if not state.compiler_eligible:
        vetoes.append(DecisionVeto.COMPILER_INELIGIBLE)
    if state.washout_remaining > 0:
        vetoes.append(DecisionVeto.WASHOUT_ACTIVE)
    if state.burden_count >= protocol.maximum_burden:
        vetoes.append(DecisionVeto.BURDEN_LIMIT_REACHED)
    return tuple(vetoes)


def propose_assignment(
    protocol: CausalProtocol,
    policy: PolicyState,
    state: DecisionState,
) -> AssignmentReceipt:
    """Run the frozen dominance order and return a content-addressed proposal.

    The result is an offline proposal only. It cannot deliver a programme or
    establish research, clinical, or operational authority.
    """

    _validate_inputs(protocol, policy, state)
    vetoes = _vetoes(protocol, state)
    probability = 0.0
    draw: float | None = None
    action = AssignedAction.NO_ACTION
    if not vetoes:
        probability = bounded_probability(
            state.feature_values,
            policy.coefficients,
            baseline=protocol.baseline_probability,
            strength=protocol.adaptation_strength,
            minimum=protocol.minimum_probability,
            maximum=protocol.maximum_probability,
        )
        draw = deterministic_draw(
            assignment_seed_sha256=protocol.assignment_seed_sha256,
            protocol_sha256=protocol.protocol_sha256,
            participant_sha256=state.participant_sha256,
            decision_index=state.decision_index,
            history_sha256=state.history_sha256,
            policy_state_sha256=policy.state_sha256,
        )
        action = AssignedAction.INTERVENTION if draw < probability else AssignedAction.BASELINE
    unchecked = AssignmentReceipt.model_construct(
        schema_id="fluctara.causal-assignment.v1",
        protocol_sha256=protocol.protocol_sha256,
        policy_state_sha256=policy.state_sha256,
        participant_sha256=state.participant_sha256,
        decision_index=state.decision_index,
        feature_values=state.feature_values,
        history_sha256=state.history_sha256,
        eligible=not vetoes,
        intervention_probability=probability,
        deterministic_draw=draw,
        action=action,
        vetoes=vetoes,
        receipt_sha256="0" * 64,
    )
    return AssignmentReceipt.model_validate(
        {
            **unchecked.model_dump(mode="python", by_alias=True),
            "receipt_sha256": assignment_receipt_digest(unchecked),
        }
    )


def replay_assignment(
    protocol: CausalProtocol,
    policy: PolicyState,
    state: DecisionState,
    receipt: AssignmentReceipt,
) -> bool:
    """Return whether an untampered receipt exactly matches deterministic replay."""

    return (
        verify_assignment_receipt(receipt)
        and propose_assignment(protocol, policy, state) == receipt
    )
