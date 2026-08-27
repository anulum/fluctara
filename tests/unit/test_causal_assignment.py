# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal assignment tests
"""Dominance, exploration, deterministic replay, and tamper refusal."""

from __future__ import annotations

import pytest

from fluctara.causal import (
    AssignedAction,
    DecisionVeto,
    initial_policy_state,
    propose_assignment,
    replay_assignment,
)
from fluctara.causal.integrity import seal_policy_state
from tests.causal_support import decision_state, protocol


def test_assignment_replays_with_bounded_probability_and_exact_draw() -> None:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    state = decision_state(causal_protocol, 4, "3" * 64)
    receipt = propose_assignment(causal_protocol, policy, state)
    assert receipt.eligible
    assert receipt.vetoes == ()
    assert causal_protocol.minimum_probability <= receipt.intervention_probability
    assert receipt.intervention_probability <= causal_protocol.maximum_probability
    assert receipt.deterministic_draw is not None
    assert receipt.action in {AssignedAction.BASELINE, AssignedAction.INTERVENTION}
    assert replay_assignment(causal_protocol, policy, state, receipt)
    assert not replay_assignment(
        causal_protocol,
        policy,
        state,
        receipt.model_copy(update={"receipt_sha256": "f" * 64}),
    )


def test_every_authority_veto_dominates_the_adaptive_policy_in_order() -> None:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    state = decision_state(
        causal_protocol,
        64,
        "3" * 64,
        protocol_stopped=True,
        available=False,
        safety_eligible=False,
        compiler_eligible=False,
        washout_remaining=2,
        burden_count=64,
    )
    receipt = propose_assignment(causal_protocol, policy, state)
    assert receipt.vetoes == (
        DecisionVeto.PROTOCOL_STOPPED,
        DecisionVeto.UNAVAILABLE,
        DecisionVeto.SAFETY_INELIGIBLE,
        DecisionVeto.COMPILER_INELIGIBLE,
        DecisionVeto.WASHOUT_ACTIVE,
        DecisionVeto.BURDEN_LIMIT_REACHED,
    )
    assert not receipt.eligible
    assert receipt.action is AssignedAction.NO_ACTION
    assert receipt.intervention_probability == 0.0
    assert receipt.deterministic_draw is None


def test_assignment_rejects_digest_protocol_dimension_and_bound_mismatches() -> None:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    state = decision_state(causal_protocol, 0, "3" * 64)
    with pytest.raises(ValueError, match="protocol digest mismatch"):
        initial_policy_state(causal_protocol.model_copy(update={"version": 2}))
    with pytest.raises(ValueError, match="protocol digest mismatch"):
        propose_assignment(causal_protocol.model_copy(update={"version": 2}), policy, state)
    with pytest.raises(ValueError, match="policy state digest mismatch"):
        propose_assignment(
            causal_protocol,
            policy.model_copy(update={"completed_updates": 1}),
            state,
        )
    other = protocol(protocol_id="other")
    with pytest.raises(ValueError, match="different protocol"):
        propose_assignment(causal_protocol, initial_policy_state(other), state)
    with pytest.raises(ValueError, match="different protocol"):
        propose_assignment(
            causal_protocol,
            policy,
            state.model_copy(update={"protocol_sha256": other.protocol_sha256}),
        )
    short_policy = seal_policy_state(
        protocol_sha256=causal_protocol.protocol_sha256,
        coefficients=(0.0, 0.0),
        completed_updates=0,
    )
    with pytest.raises(ValueError, match="coefficient count"):
        propose_assignment(causal_protocol, short_policy, state)
    with pytest.raises(ValueError, match="feature count"):
        propose_assignment(
            causal_protocol,
            policy,
            state.model_copy(update={"feature_values": (0.0, 0.0)}),
        )
    with pytest.raises(ValueError, match="feature exceeds"):
        propose_assignment(
            causal_protocol,
            policy,
            state.model_copy(update={"feature_values": (2.0,)}),
        )
    excessive = seal_policy_state(
        protocol_sha256=causal_protocol.protocol_sha256,
        coefficients=(3.0,),
        completed_updates=0,
    )
    with pytest.raises(ValueError, match="coefficient exceeds"):
        propose_assignment(causal_protocol, excessive, state)
