# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immutable causal adaptation contracts
"""Closed values for offline micro-randomisation and proximal analysis.

These contracts do not authorise a live study, treatment delivery, clinical
use, or an efficacy claim. They describe deterministic offline proposals and
analysis inputs whose external authority remains with the caller.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable wire value."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class AssignedAction(StrEnum):
    """Action returned by an offline decision proposal."""

    BASELINE = "baseline"
    INTERVENTION = "intervention"
    NO_ACTION = "no_action"


class DecisionVeto(StrEnum):
    """Fail-closed reason that dominates adaptive randomisation."""

    PROTOCOL_STOPPED = "protocol_stopped"
    UNAVAILABLE = "unavailable"
    SAFETY_INELIGIBLE = "safety_ineligible"
    COMPILER_INELIGIBLE = "compiler_ineligible"
    WASHOUT_ACTIVE = "washout_active"
    BURDEN_LIMIT_REACHED = "burden_limit_reached"


class UpdateDisposition(StrEnum):
    """Reason a policy update was applied or refused."""

    APPLIED = "applied"
    NO_ACTION = "no_action"
    OUTCOME_MISSING = "outcome_missing"
    LOW_ADHERENCE = "low_adherence"
    TIMING_UNQUALIFIED = "timing_unqualified"
    CARRYOVER_CONTAMINATED = "carryover_contaminated"


class CausalProtocolDesign(FrozenModel):
    """Prespecified design sealed before any assignment is proposed.

    Attributes
    ----------
    schema_id : Literal['fluctara.causal-protocol.v1']
        Versioned identifier of the causal protocol format.
    protocol_id : Identifier
        Stable study-local identifier.
    version : int
        Monotonic immutable protocol revision.
    predecessor_sha256 : Digest | None
        Digest of the preceding protocol revision, if any.
    authority : Literal['offline_causal_calibration']
        Scope of the offline calibration protocol.
    assignment_seed_sha256 : Digest
        Digest of the seed committed before randomisation.
    outcome_id : Identifier
        Identifier for the prespecified response variable.
    outcome_unit : Annotated[str, Field(min_length=1, max_length=64)]
        Unit shared by observations and outcome bounds.
    higher_is_better : bool
        Whether increases in the outcome count as improvement.
    outcome_lower : FiniteNumber
        Scientifically prespecified finite bounds used for worst-case
        missingness sensitivity, in ``outcome_unit``.
    outcome_upper : FiniteNumber
        Scientifically prespecified finite bounds used for worst-case
        missingness sensitivity, in ``outcome_unit``.
    feature_names : tuple[Identifier, ...]
        Ordered names of the model inputs.
    feature_bound : FiniteNumber
        Maximum absolute feature value admitted by the model.
    coefficient_bound : FiniteNumber
        Maximum absolute model coefficient.
    learning_rate : FiniteNumber
        Step size for coefficient updates.
    baseline_probability : FiniteNumber
        Assignment probability before adaptation.
    minimum_probability : FiniteNumber
        Lower bound on the adapted assignment probability.
    maximum_probability : FiniteNumber
        Upper bound on the adapted assignment probability.
    adaptation_strength : FiniteNumber
        Contribution of learned effects to the assignment probability.
    centring_probability : FiniteNumber
        Reference probability used to centre treatment assignments.
    minimum_adherence : FiniteNumber
        Lowest adherence fraction admitted by the protocol.
    washout_decisions : int
        Number of decisions reserved for washout.
    maximum_burden : int
        Upper limit on intervention burden.
    analysis_looks : tuple[int, ...]
        Cumulative eligible randomised decisions at which inference is
        permitted. Unscheduled analyses remain unavailable.
    familywise_alpha : FiniteNumber
        Overall error budget across scheduled analyses.
    maximum_missing_fraction : FiniteNumber
        Largest fraction of missing outcomes allowed by the design.
    hac_lag : int
        Lag order for autocorrelation-robust uncertainty estimates.
    maximum_weight : FiniteNumber
        Cap on the statistical weight of an observation.
    """

    schema_id: Literal["fluctara.causal-protocol.v1"] = Field(
        default="fluctara.causal-protocol.v1",
        alias="schema",
    )
    protocol_id: Identifier
    version: int = Field(ge=1)
    predecessor_sha256: Digest | None = None
    authority: Literal["offline_causal_calibration"] = "offline_causal_calibration"
    assignment_seed_sha256: Digest
    outcome_id: Identifier
    outcome_unit: Annotated[str, Field(min_length=1, max_length=64)]
    higher_is_better: bool
    outcome_lower: FiniteNumber
    outcome_upper: FiniteNumber
    feature_names: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    feature_bound: FiniteNumber = Field(gt=0.0, le=1_000_000.0)
    coefficient_bound: FiniteNumber = Field(gt=0.0, le=16.0)
    learning_rate: FiniteNumber = Field(gt=0.0, le=1.0)
    baseline_probability: FiniteNumber = Field(gt=0.0, lt=1.0)
    minimum_probability: FiniteNumber = Field(gt=0.0, lt=1.0)
    maximum_probability: FiniteNumber = Field(gt=0.0, lt=1.0)
    adaptation_strength: FiniteNumber = Field(ge=0.0, le=1.0)
    centring_probability: FiniteNumber = Field(default=0.5, gt=0.0, lt=1.0)
    minimum_adherence: FiniteNumber = Field(default=0.8, ge=0.0, le=1.0)
    washout_decisions: int = Field(default=0, ge=0, le=10_000)
    maximum_burden: int = Field(ge=1, le=1_000_000)
    analysis_looks: tuple[int, ...] = Field(min_length=1, max_length=16)
    familywise_alpha: FiniteNumber = Field(default=0.05, gt=0.0, le=0.2)
    maximum_missing_fraction: FiniteNumber = Field(default=0.2, ge=0.0, lt=1.0)
    hac_lag: int = Field(default=1, ge=0, le=64)
    maximum_weight: FiniteNumber = Field(default=10.0, ge=1.0, le=1_000.0)

    @model_validator(mode="after")
    def validate_design(self) -> Self:
        """Reject incoherent bounds, feature vocabularies, and analysis looks."""
        if self.outcome_upper <= self.outcome_lower:
            raise ValueError("outcome_upper must exceed outcome_lower")
        if len(set(self.feature_names)) != len(self.feature_names):
            raise ValueError("feature_names must be unique")
        if self.minimum_probability >= self.maximum_probability:
            raise ValueError("minimum_probability must be below maximum_probability")
        if not (self.minimum_probability <= self.baseline_probability <= self.maximum_probability):
            raise ValueError("baseline_probability must lie inside exploration bounds")
        if tuple(sorted(set(self.analysis_looks))) != self.analysis_looks:
            raise ValueError("analysis_looks must be strictly increasing")
        if self.analysis_looks[0] < 8:
            raise ValueError("the first analysis look requires at least eight decisions")
        if self.maximum_burden < self.analysis_looks[-1]:
            raise ValueError("maximum_burden must reach the final analysis look")
        return self


class CausalProtocol(CausalProtocolDesign):
    """Content-addressed causal protocol."""

    protocol_sha256: Digest


class PolicyState(FrozenModel):
    """Bounded adaptive-policy coefficients at one authenticated revision."""

    protocol_sha256: Digest
    coefficients: tuple[FiniteNumber, ...] = Field(min_length=1, max_length=32)
    completed_updates: int = Field(ge=0)
    state_sha256: Digest


class DecisionState(FrozenModel):
    """Authority and declared context for one offline assignment proposal."""

    protocol_sha256: Digest
    participant_sha256: Digest
    decision_index: int = Field(ge=0)
    feature_values: tuple[FiniteNumber, ...] = Field(min_length=1, max_length=32)
    history_sha256: Digest
    available: bool
    safety_eligible: bool
    compiler_eligible: bool
    washout_remaining: int = Field(ge=0)
    burden_count: int = Field(ge=0)
    protocol_stopped: bool = False


class AssignmentReceipt(FrozenModel):
    """Authenticated deterministic output of the dominance pipeline."""

    schema_id: Literal["fluctara.causal-assignment.v1"] = Field(
        default="fluctara.causal-assignment.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    policy_state_sha256: Digest
    participant_sha256: Digest
    decision_index: int = Field(ge=0)
    feature_values: tuple[FiniteNumber, ...]
    history_sha256: Digest
    eligible: bool
    intervention_probability: FiniteNumber = Field(ge=0.0, le=1.0)
    deterministic_draw: FiniteNumber | None = Field(default=None, ge=0.0, lt=1.0)
    action: AssignedAction
    vetoes: tuple[DecisionVeto, ...]
    receipt_sha256: Digest


class ProximalObservation(FrozenModel):
    """One proximal outcome state bound to an assignment receipt."""

    schema_id: Literal["fluctara.causal-observation.v1"] = Field(
        default="fluctara.causal-observation.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    assignment_receipt_sha256: Digest
    decision_index: int = Field(ge=0)
    outcome_value: FiniteNumber | None = None
    missing_reason: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    adherence: FiniteNumber = Field(ge=0.0, le=1.0)
    timing_qualified: bool
    carryover_contaminated: bool
    observation_sha256: Digest

    @model_validator(mode="after")
    def validate_outcome_state(self) -> Self:
        """Require exactly one observed or explicitly missing outcome state."""
        if (self.outcome_value is None) == (self.missing_reason is None):
            raise ValueError("provide either outcome_value or missing_reason")
        return self


class PolicyUpdate(FrozenModel):
    """Authenticated result of one attempted adaptive-policy update."""

    state: PolicyState
    applied: bool
    disposition: UpdateDisposition
