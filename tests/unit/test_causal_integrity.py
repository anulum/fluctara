# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal integrity tests
"""Content-addressed protocol, policy, assignment, and observation evidence."""

from __future__ import annotations

from fluctara.causal import (
    initial_policy_state,
    propose_assignment,
    record_observation,
    verify_assignment_receipt,
    verify_observation,
    verify_policy_state,
    verify_protocol,
)
from tests.causal_support import decision_state, protocol


def test_each_frozen_record_rejects_single_field_tampering() -> None:
    causal_protocol = protocol()
    policy = initial_policy_state(causal_protocol)
    receipt = propose_assignment(
        causal_protocol, policy, decision_state(causal_protocol, 0, "3" * 64)
    )
    observation = record_observation(
        protocol=causal_protocol,
        receipt=receipt,
        outcome_value=1.0,
        missing_reason=None,
        adherence=1.0,
        timing_qualified=True,
        carryover_contaminated=False,
    )
    assert verify_protocol(causal_protocol)
    assert verify_policy_state(policy)
    assert verify_assignment_receipt(receipt)
    assert verify_observation(observation)
    assert not verify_protocol(causal_protocol.model_copy(update={"version": 2}))
    assert not verify_policy_state(policy.model_copy(update={"completed_updates": 1}))
    assert not verify_assignment_receipt(receipt.model_copy(update={"decision_index": 1}))
    assert not verify_observation(observation.model_copy(update={"adherence": 0.5}))
