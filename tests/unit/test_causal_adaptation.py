# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal adaptation tests
"""Bounded updates and refusal of unqualified proximal observations."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fluctara.causal import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    PolicyState,
    UpdateDisposition,
    initial_policy_state,
    propose_assignment,
    record_observation,
    update_policy,
)
from fluctara.causal.integrity import (
    assignment_receipt_digest,
    observation_digest,
    seal_policy_state,
)
from tests.causal_support import decision_state, protocol


def _receipt() -> tuple[CausalProtocol, PolicyState, AssignmentReceipt]:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    receipt = propose_assignment(
        causal_protocol, policy, decision_state(causal_protocol, 0, "3" * 64)
    )
    return causal_protocol, policy, receipt


def test_observation_requires_one_bounded_outcome_state_and_matching_receipt() -> None:
    causal_protocol, _, receipt = _receipt()
    assert hasattr(causal_protocol, "protocol_sha256")
    with pytest.raises(ValidationError, match="provide either"):
        record_observation(
            protocol=causal_protocol,
            receipt=receipt,
            outcome_value=None,
            missing_reason=None,
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )
    with pytest.raises(ValidationError, match="provide either"):
        record_observation(
            protocol=causal_protocol,
            receipt=receipt,
            outcome_value=1.0,
            missing_reason="also_missing",
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )
    with pytest.raises(ValueError, match="scientific bounds"):
        record_observation(
            protocol=causal_protocol,
            receipt=receipt,
            outcome_value=11.0,
            missing_reason=None,
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )
    with pytest.raises(ValueError, match="digest mismatch"):
        record_observation(
            protocol=causal_protocol.model_copy(update={"version": 2}),
            receipt=receipt,
            outcome_value=1.0,
            missing_reason=None,
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )
    other = protocol(protocol_id="other")
    with pytest.raises(ValueError, match="different protocol"):
        record_observation(
            protocol=other,
            receipt=receipt,
            outcome_value=1.0,
            missing_reason=None,
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )


@pytest.mark.parametrize(
    (
        "state_changes",
        "outcome_value",
        "missing_reason",
        "adherence",
        "timing_qualified",
        "contaminated",
        "expected",
    ),
    [
        ({"available": False}, 1.0, None, 1.0, True, False, UpdateDisposition.NO_ACTION),
        ({}, None, "gap", 1.0, True, False, UpdateDisposition.OUTCOME_MISSING),
        ({}, 1.0, None, 0.1, True, False, UpdateDisposition.LOW_ADHERENCE),
        ({}, 1.0, None, 1.0, False, False, UpdateDisposition.TIMING_UNQUALIFIED),
        ({}, 1.0, None, 1.0, True, True, UpdateDisposition.CARRYOVER_CONTAMINATED),
    ],
)
def test_policy_update_refuses_nonanalysable_observations(
    state_changes: dict[str, object],
    outcome_value: float | None,
    missing_reason: str | None,
    adherence: float,
    timing_qualified: bool,
    contaminated: bool,
    expected: UpdateDisposition,
) -> None:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    state = decision_state(causal_protocol, 0, "3" * 64, **state_changes)
    receipt = propose_assignment(causal_protocol, policy, state)
    observation = record_observation(
        protocol=causal_protocol,
        receipt=receipt,
        outcome_value=outcome_value,
        missing_reason=missing_reason,
        adherence=adherence,
        timing_qualified=timing_qualified,
        carryover_contaminated=contaminated,
    )
    result = update_policy(causal_protocol, policy, receipt, observation)
    assert not result.applied
    assert result.disposition is expected
    assert result.state == policy


def test_qualified_outcome_updates_and_projects_coefficients() -> None:
    causal_protocol = protocol(
        coefficient_bound=0.01,
        learning_rate=1.0,
        feature_bound=1.0,
    )
    policy = initial_policy_state(causal_protocol)
    receipt = propose_assignment(
        causal_protocol,
        policy,
        decision_state(causal_protocol, 0, "3" * 64, feature_values=(1.0,)),
    )
    observation = record_observation(
        protocol=causal_protocol,
        receipt=receipt,
        outcome_value=causal_protocol.outcome_upper,
        missing_reason=None,
        adherence=1.0,
        timing_qualified=True,
        carryover_contaminated=False,
    )
    result = update_policy(causal_protocol, policy, receipt, observation)
    expected_sign = 1.0 if receipt.action is AssignedAction.INTERVENTION else -1.0
    assert result.applied
    assert result.disposition is UpdateDisposition.APPLIED
    assert result.state.completed_updates == 1
    assert result.state.coefficients == (expected_sign * causal_protocol.coefficient_bound,)


def test_update_refuses_tamper_binding_dimension_and_probability_drift() -> None:
    causal_protocol, policy, receipt = _receipt()
    observation = record_observation(
        protocol=causal_protocol,
        receipt=receipt,
        outcome_value=1.0,
        missing_reason=None,
        adherence=1.0,
        timing_qualified=True,
        carryover_contaminated=False,
    )
    with pytest.raises(ValueError, match="protocol digest mismatch"):
        update_policy(
            causal_protocol.model_copy(update={"version": 2}), policy, receipt, observation
        )
    with pytest.raises(ValueError, match="policy state digest mismatch"):
        update_policy(
            causal_protocol,
            policy.model_copy(update={"completed_updates": 1}),
            receipt,
            observation,
        )
    with pytest.raises(ValueError, match="assignment receipt digest mismatch"):
        update_policy(
            causal_protocol, policy, receipt.model_copy(update={"decision_index": 1}), observation
        )
    with pytest.raises(ValueError, match="observation digest mismatch"):
        update_policy(
            causal_protocol, policy, receipt, observation.model_copy(update={"adherence": 0.5})
        )
    other = protocol(protocol_id="other")
    with pytest.raises(ValueError, match="share one protocol"):
        update_policy(other, initial_policy_state(other), receipt, observation)
    rebound = observation.model_copy(update={"assignment_receipt_sha256": "f" * 64})
    rebound = rebound.model_copy(update={"observation_sha256": observation_digest(rebound)})
    with pytest.raises(ValueError, match="different assignment"):
        update_policy(causal_protocol, policy, receipt, rebound)
    reindexed = observation.model_copy(update={"decision_index": 2})
    reindexed = reindexed.model_copy(update={"observation_sha256": observation_digest(reindexed)})
    with pytest.raises(ValueError, match="decision index"):
        update_policy(causal_protocol, policy, receipt, reindexed)
    oversized = seal_policy_state(
        protocol_sha256=causal_protocol.protocol_sha256,
        coefficients=(0.0, 0.0),
        completed_updates=0,
    )
    with pytest.raises(ValueError, match="feature dimensions"):
        update_policy(causal_protocol, oversized, receipt, observation)
    drifted = receipt.model_copy(update={"intervention_probability": 0.1})
    drifted = drifted.model_copy(update={"receipt_sha256": assignment_receipt_digest(drifted)})
    rebound_observation = observation.model_copy(
        update={"assignment_receipt_sha256": drifted.receipt_sha256}
    )
    rebound_observation = rebound_observation.model_copy(
        update={"observation_sha256": observation_digest(rebound_observation)}
    )
    with pytest.raises(ValueError, match="outside protocol bounds"):
        update_policy(causal_protocol, policy, drifted, rebound_observation)
