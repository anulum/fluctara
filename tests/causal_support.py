# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal engine test support
"""Deterministic public-surface scenarios shared by causal engine tests."""

from __future__ import annotations

from fluctara.causal import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    CausalProtocolDesign,
    DecisionState,
    ProximalObservation,
    initial_policy_state,
    propose_assignment,
    record_observation,
    seal_protocol,
    update_policy,
)
from fluctara.causal.integrity import canonical_sha256


def protocol(**changes: object) -> CausalProtocol:
    """Build a sealed bounded protocol with deterministic defaults."""

    values: dict[str, object] = {
        "protocol_id": "stress-response",
        "version": 1,
        "assignment_seed_sha256": "1" * 64,
        "outcome_id": "proximal-response",
        "outcome_unit": "points",
        "higher_is_better": True,
        "outcome_lower": -10.0,
        "outcome_upper": 10.0,
        "feature_names": ("time_context",),
        "feature_bound": 1.0,
        "coefficient_bound": 2.0,
        "learning_rate": 0.05,
        "baseline_probability": 0.5,
        "minimum_probability": 0.2,
        "maximum_probability": 0.8,
        "adaptation_strength": 0.2,
        "maximum_burden": 64,
        "analysis_looks": (8, 16),
        "maximum_missing_fraction": 0.25,
        "hac_lag": 1,
    }
    values.update(changes)
    return seal_protocol(CausalProtocolDesign.model_validate(values))


def decision_state(
    causal_protocol: CausalProtocol,
    index: int,
    history_sha256: str,
    **changes: object,
) -> DecisionState:
    """Create one validated eligible decision state."""

    values: dict[str, object] = {
        "protocol_sha256": causal_protocol.protocol_sha256,
        "participant_sha256": "2" * 64,
        "decision_index": index,
        "feature_values": (0.25,),
        "history_sha256": history_sha256,
        "available": True,
        "safety_eligible": True,
        "compiler_eligible": True,
        "washout_remaining": 0,
        "burden_count": index,
    }
    values.update(changes)
    return DecisionState.model_validate(values)


def series(
    causal_protocol: CausalProtocol,
    *,
    count: int = 16,
    effect: float = 2.0,
    missing: frozenset[int] = frozenset(),
    low_adherence: frozenset[int] = frozenset(),
    timing_unqualified: frozenset[int] = frozenset(),
    contaminated: frozenset[int] = frozenset(),
) -> tuple[tuple[AssignmentReceipt, ...], tuple[ProximalObservation, ...]]:
    """Run a complete public assignment-observation-adaptation sequence."""

    policy = initial_policy_state(causal_protocol)
    history_sha256 = "3" * 64
    receipts: list[AssignmentReceipt] = []
    observations: list[ProximalObservation] = []
    for index in range(count):
        receipt = propose_assignment(
            causal_protocol,
            policy,
            decision_state(causal_protocol, index, history_sha256),
        )
        intervention = receipt.action is AssignedAction.INTERVENTION
        observation = record_observation(
            protocol=causal_protocol,
            receipt=receipt,
            outcome_value=None if index in missing else effect * float(intervention),
            missing_reason="device_gap" if index in missing else None,
            adherence=0.5 if index in low_adherence else 1.0,
            timing_qualified=index not in timing_unqualified,
            carryover_contaminated=index in contaminated,
        )
        policy = update_policy(causal_protocol, policy, receipt, observation).state
        receipts.append(receipt)
        observations.append(observation)
        history_sha256 = canonical_sha256(
            {
                "previous": history_sha256,
                "receipt": receipt.receipt_sha256,
                "observation": observation.observation_sha256,
            }
        )
    return tuple(receipts), tuple(observations)
