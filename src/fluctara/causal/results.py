# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal analysis and calibration results
"""Closed result values that keep causal and non-causal labels separate."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from fluctara.causal.contracts import Digest, FiniteNumber, FrozenModel, Identifier


class ResultKind(StrEnum):
    """Evidence class emitted by an analysis surface."""

    PREDICTION = "prediction"
    ASSOCIATION = "association"
    ESTIMATED_CAUSAL_EXCURSION_EFFECT = "estimated_causal_excursion_effect"
    UNAVAILABLE = "unavailable"


class EffectConclusion(StrEnum):
    """Bounded interpretation of a prespecified causal-effect estimate."""

    BENEFIT = "benefit"
    HARM = "harm"
    NO_CLEAR_EFFECT = "no_clear_effect"
    INDETERMINATE_UNDER_MISSINGNESS = "indeterminate_under_missingness"
    UNAVAILABLE = "unavailable"


class AnalysisGate(StrEnum):
    """Integrity or identification condition that can fail closed."""

    UNSCHEDULED_LOOK = "unscheduled_look"
    INSUFFICIENT_DECISIONS = "insufficient_decisions"
    TREATMENT_VARIATION_ABSENT = "treatment_variation_absent"
    MISSINGNESS_LIMIT_EXCEEDED = "missingness_limit_exceeded"
    POSITIVITY_VIOLATION = "positivity_violation"
    EXCESSIVE_WEIGHT = "excessive_weight"
    TIMING_UNQUALIFIED = "timing_unqualified"
    CARRYOVER_CONTAMINATED = "carryover_contaminated"
    RECEIPT_SEQUENCE_INVALID = "receipt_sequence_invalid"


class MissingnessSensitivity(FrozenModel):
    """Worst-case bounded effect interval for explicitly missing outcomes."""

    missing_decisions: int = Field(ge=0)
    lower_effect: FiniteNumber
    upper_effect: FiniteNumber
    sign_stable: bool


class PredictionSummary(FrozenModel):
    """Predictive output that cannot carry an association or causal label."""

    schema_id: Literal["fluctara.causal-prediction-summary.v1"] = Field(
        default="fluctara.causal-prediction-summary.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    prediction_id: Identifier
    predicted_value: FiniteNumber
    result_kind: Literal[ResultKind.PREDICTION] = ResultKind.PREDICTION
    claim_boundary: Literal["prediction_only"] = "prediction_only"


class AssociationSummary(FrozenModel):
    """Associational output that cannot carry a prediction or causal label."""

    schema_id: Literal["fluctara.causal-association-summary.v1"] = Field(
        default="fluctara.causal-association-summary.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    association_id: Identifier
    estimate: FiniteNumber
    result_kind: Literal[ResultKind.ASSOCIATION] = ResultKind.ASSOCIATION
    claim_boundary: Literal["association_only"] = "association_only"


class EffectEstimate(FrozenModel):
    """Prespecified WCLS result or an explicit unavailable state."""

    schema_id: Literal["fluctara.causal-effect-estimate.v1"] = Field(
        default="fluctara.causal-effect-estimate.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    result_kind: Literal[
        ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT,
        ResultKind.UNAVAILABLE,
    ]
    conclusion: EffectConclusion
    analysis_look: int
    eligible_randomised_decisions: int = Field(ge=0)
    complete_outcomes: int = Field(ge=0)
    missing_outcomes: int = Field(ge=0)
    low_adherence_decisions: int = Field(ge=0)
    estimate: FiniteNumber | None = None
    standard_error: FiniteNumber | None = Field(default=None, ge=0.0)
    confidence_lower: FiniteNumber | None = None
    confidence_upper: FiniteNumber | None = None
    allocated_alpha: FiniteNumber | None = Field(default=None, gt=0.0, lt=1.0)
    minimum_propensity: FiniteNumber | None = Field(default=None, ge=0.0, le=1.0)
    maximum_propensity: FiniteNumber | None = Field(default=None, ge=0.0, le=1.0)
    maximum_observed_weight: FiniteNumber | None = Field(default=None, ge=0.0)
    missingness_sensitivity: MissingnessSensitivity | None = None
    failed_gates: tuple[AnalysisGate, ...]
    claim_boundary: Literal["prespecified_marginal_proximal_causal_excursion_effect"] = (
        "prespecified_marginal_proximal_causal_excursion_effect"
    )

    @model_validator(mode="after")
    def validate_result_state(self) -> Self:
        """Keep unavailable and causal estimate states mutually exclusive."""

        causal_values = (
            self.estimate,
            self.standard_error,
            self.confidence_lower,
            self.confidence_upper,
            self.allocated_alpha,
            self.minimum_propensity,
            self.maximum_propensity,
            self.maximum_observed_weight,
            self.missingness_sensitivity,
        )
        if self.result_kind is ResultKind.UNAVAILABLE:
            if self.conclusion is not EffectConclusion.UNAVAILABLE:
                raise ValueError("unavailable results require an unavailable conclusion")
            if any(value is not None for value in causal_values):
                raise ValueError("unavailable results cannot carry causal estimates")
            if not self.failed_gates:
                raise ValueError("unavailable results require at least one failed gate")
            return self
        if self.conclusion is EffectConclusion.UNAVAILABLE:
            raise ValueError("causal estimates require an interpretable conclusion")
        if any(value is None for value in causal_values):
            raise ValueError("causal estimates require complete estimate diagnostics")
        if self.failed_gates:
            raise ValueError("causal estimates cannot retain failed gates")
        return self


class CalibrationDesign(FrozenModel):
    """Deterministic simulation design for one frozen causal protocol."""

    schema_id: Literal["fluctara.causal-calibration-design.v1"] = Field(
        default="fluctara.causal-calibration-design.v1",
        alias="schema",
    )
    trials: int = Field(ge=64, le=100_000)
    decisions_per_trial: int = Field(ge=8, le=100_000)
    effect_sizes: tuple[FiniteNumber, ...] = Field(min_length=2, max_length=16)
    noise_standard_deviation: FiniteNumber = Field(gt=0.0)
    autoregression: FiniteNumber = Field(ge=-0.95, le=0.95)
    missing_fraction: FiniteNumber = Field(default=0.1, ge=0.0, lt=1.0)
    simulation_seed: int = Field(ge=0, le=2**63 - 1)

    @model_validator(mode="after")
    def validate_effects(self) -> Self:
        """Require a null followed by strictly increasing positive alternatives."""

        if self.effect_sizes[0] != 0.0:
            raise ValueError("effect_sizes must begin with the null effect zero")
        if tuple(sorted(set(self.effect_sizes))) != self.effect_sizes:
            raise ValueError("effect_sizes must be strictly increasing")
        return self


class PowerPoint(FrozenModel):
    """Observed rejection fraction for one simulated effect size."""

    effect_size: FiniteNumber
    rejection_fraction: FiniteNumber = Field(ge=0.0, le=1.0)


class MissingnessScenarioResult(FrozenModel):
    """Sensitivity stability under one deterministic missingness mechanism."""

    mechanism: Literal[
        "completely_at_random",
        "action_dependent",
        "outcome_dependent",
        "worst_case_bounded",
    ]
    stable_conclusion_fraction: FiniteNumber = Field(ge=0.0, le=1.0)


class CalibrationReport(FrozenModel):
    """Content-addressed type-I, power, regret, and missingness evidence."""

    schema_id: Literal["fluctara.causal-calibration-report.v1"] = Field(
        default="fluctara.causal-calibration-report.v1",
        alias="schema",
    )
    protocol_sha256: Digest
    design: CalibrationDesign
    empirical_familywise_type_i_error: FiniteNumber = Field(ge=0.0, le=1.0)
    type_i_tolerance: FiniteNumber = Field(ge=0.0, le=1.0)
    type_i_within_tolerance: bool
    power: tuple[PowerPoint, ...]
    power_monotonic: bool
    mean_regret_vs_oracle: FiniteNumber = Field(ge=0.0)
    mean_regret_vs_baseline: FiniteNumber
    missingness: tuple[MissingnessScenarioResult, ...]
    backend: Identifier
    report_sha256: Digest
