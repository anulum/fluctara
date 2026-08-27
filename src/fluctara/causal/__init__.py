# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline causal adaptation facade
"""Deterministic offline micro-randomisation and causal calibration.

The facade cannot deliver a programme or field a live experiment. Callers must
hold separate research, clinical, operational, and participant authority.
"""

from fluctara.causal.adaptation import record_observation, update_policy
from fluctara.causal.assignment import (
    initial_policy_state,
    propose_assignment,
    replay_assignment,
)
from fluctara.causal.calibration import calibrate_protocol
from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    CausalProtocolDesign,
    DecisionState,
    DecisionVeto,
    PolicyState,
    PolicyUpdate,
    ProximalObservation,
    UpdateDisposition,
)
from fluctara.causal.estimation import estimate_effect
from fluctara.causal.integrity import (
    seal_protocol,
    verify_assignment_receipt,
    verify_calibration_report,
    verify_observation,
    verify_policy_state,
    verify_protocol,
)
from fluctara.causal.native import kernel_backend
from fluctara.causal.results import (
    AnalysisGate,
    AssociationSummary,
    CalibrationDesign,
    CalibrationReport,
    EffectConclusion,
    EffectEstimate,
    MissingnessSensitivity,
    PredictionSummary,
    ResultKind,
)
from fluctara.causal.sensitivity import assess_missingness

__all__ = [
    "AnalysisGate",
    "AssignedAction",
    "AssignmentReceipt",
    "AssociationSummary",
    "CalibrationDesign",
    "CalibrationReport",
    "CausalProtocol",
    "CausalProtocolDesign",
    "DecisionState",
    "DecisionVeto",
    "EffectConclusion",
    "EffectEstimate",
    "MissingnessSensitivity",
    "PolicyState",
    "PolicyUpdate",
    "PredictionSummary",
    "ProximalObservation",
    "ResultKind",
    "UpdateDisposition",
    "assess_missingness",
    "calibrate_protocol",
    "estimate_effect",
    "initial_policy_state",
    "kernel_backend",
    "propose_assignment",
    "record_observation",
    "replay_assignment",
    "seal_protocol",
    "update_policy",
    "verify_assignment_receipt",
    "verify_calibration_report",
    "verify_observation",
    "verify_policy_state",
    "verify_protocol",
]
