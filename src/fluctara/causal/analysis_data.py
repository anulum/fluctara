# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal analysis input alignment
"""Align authenticated assignments and observations for prespecified analysis."""

from __future__ import annotations

from dataclasses import dataclass

from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    ProximalObservation,
)
from fluctara.causal.integrity import (
    verify_assignment_receipt,
    verify_observation,
    verify_protocol,
)
from fluctara.causal.results import AnalysisGate


@dataclass(frozen=True)
class AnalysisRow:
    """One aligned eligible randomised decision and proximal outcome state."""

    receipt: AssignmentReceipt
    observation: ProximalObservation


def _validate_receipt_semantics(protocol: CausalProtocol, receipt: AssignmentReceipt) -> bool:
    randomised = receipt.action in {
        AssignedAction.BASELINE,
        AssignedAction.INTERVENTION,
    }
    if receipt.eligible:
        return (
            randomised
            and not receipt.vetoes
            and receipt.deterministic_draw is not None
            and protocol.minimum_probability
            <= receipt.intervention_probability
            <= protocol.maximum_probability
        )
    return (
        receipt.action is AssignedAction.NO_ACTION
        and bool(receipt.vetoes)
        and receipt.deterministic_draw is None
        and receipt.intervention_probability == 0.0
    )


def prepare_analysis_rows(
    protocol: CausalProtocol,
    receipts: tuple[AssignmentReceipt, ...],
    observations: tuple[ProximalObservation, ...],
    analysis_look: int,
) -> tuple[tuple[AnalysisRow, ...], tuple[AnalysisGate, ...]]:
    """Authenticate, order, and align the first prespecified randomised decisions."""

    if not verify_protocol(protocol):
        raise ValueError("protocol digest mismatch")
    if any(not verify_assignment_receipt(receipt) for receipt in receipts):
        raise ValueError("assignment receipt digest mismatch")
    if any(not verify_observation(observation) for observation in observations):
        raise ValueError("observation digest mismatch")
    if any(receipt.protocol_sha256 != protocol.protocol_sha256 for receipt in receipts):
        raise ValueError("assignment receipt belongs to a different protocol")
    if any(observation.protocol_sha256 != protocol.protocol_sha256 for observation in observations):
        raise ValueError("observation belongs to a different protocol")

    gates: list[AnalysisGate] = []
    indexes = tuple(receipt.decision_index for receipt in receipts)
    if len(set(indexes)) != len(indexes) or any(
        not _validate_receipt_semantics(protocol, receipt) for receipt in receipts
    ):
        gates.append(AnalysisGate.RECEIPT_SEQUENCE_INVALID)
    randomised = tuple(
        sorted(
            (receipt for receipt in receipts if receipt.eligible),
            key=lambda receipt: receipt.decision_index,
        )
    )
    if len(randomised) < analysis_look:
        gates.append(AnalysisGate.INSUFFICIENT_DECISIONS)
    selected = randomised[:analysis_look]
    observation_map: dict[int, ProximalObservation] = {}
    for observation in observations:
        if observation.decision_index in observation_map:
            gates.append(AnalysisGate.RECEIPT_SEQUENCE_INVALID)
        observation_map[observation.decision_index] = observation
    rows: list[AnalysisRow] = []
    for receipt in selected:
        matched = observation_map.get(receipt.decision_index)
        if matched is None:
            gates.append(AnalysisGate.RECEIPT_SEQUENCE_INVALID)
            continue
        if matched.assignment_receipt_sha256 != receipt.receipt_sha256:
            gates.append(AnalysisGate.RECEIPT_SEQUENCE_INVALID)
            continue
        rows.append(AnalysisRow(receipt=receipt, observation=matched))
    return tuple(rows), tuple(dict.fromkeys(gates))
