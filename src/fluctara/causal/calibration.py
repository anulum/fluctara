# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic causal-engine calibration
"""Type-I, power, regret, and adversarial missingness simulation."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Literal, cast

from fluctara.causal.adaptation import record_observation, update_policy
from fluctara.causal.assignment import initial_policy_state, propose_assignment
from fluctara.causal.contracts import (
    AssignedAction,
    AssignmentReceipt,
    CausalProtocol,
    DecisionState,
    ProximalObservation,
)
from fluctara.causal.estimation import estimate_effect
from fluctara.causal.integrity import (
    calibration_report_digest,
    canonical_sha256,
    verify_protocol,
)
from fluctara.causal.native import kernel_backend
from fluctara.causal.results import (
    CalibrationDesign,
    CalibrationReport,
    EffectConclusion,
    MissingnessScenarioResult,
    PowerPoint,
)

MissingMechanism = Literal[
    "completely_at_random",
    "action_dependent",
    "outcome_dependent",
    "worst_case_bounded",
]


@dataclass(frozen=True)
class _Trial:
    receipts: tuple[AssignmentReceipt, ...]
    observations: tuple[ProximalObservation, ...]
    intervention_fraction: float


def _features(protocol: CausalProtocol, decision: int, total: int) -> tuple[float, ...]:
    scale = protocol.feature_bound
    return tuple(
        scale * math.sin((decision + 1) * (feature + 1) * math.pi / max(total, 1))
        for feature in range(len(protocol.feature_names))
    )


def _simulate_trial(
    protocol: CausalProtocol,
    *,
    decisions: int,
    effect: float,
    noise_standard_deviation: float,
    autoregression: float,
    seed: int,
) -> _Trial:
    # Deterministic calibration simulation; no security token generation.
    generator = random.Random(seed)  # nosec B311
    policy = initial_policy_state(protocol)
    participant_sha256 = canonical_sha256({"participant_seed": seed})
    history_sha256 = canonical_sha256({"protocol": protocol.protocol_sha256})
    previous_noise = 0.0
    receipts: list[AssignmentReceipt] = []
    observations: list[ProximalObservation] = []
    interventions = 0
    midpoint = (protocol.outcome_lower + protocol.outcome_upper) / 2.0
    for decision in range(decisions):
        state = DecisionState(
            protocol_sha256=protocol.protocol_sha256,
            participant_sha256=participant_sha256,
            decision_index=decision,
            feature_values=_features(protocol, decision, decisions),
            history_sha256=history_sha256,
            available=True,
            safety_eligible=True,
            compiler_eligible=True,
            washout_remaining=0,
            burden_count=decision,
        )
        receipt = propose_assignment(protocol, policy, state)
        intervention = receipt.action is AssignedAction.INTERVENTION
        interventions += int(intervention)
        innovation = generator.gauss(0.0, noise_standard_deviation)
        previous_noise = autoregression * previous_noise + innovation
        outcome = midpoint + previous_noise + effect * float(intervention)
        outcome = min(max(outcome, protocol.outcome_lower), protocol.outcome_upper)
        observation = record_observation(
            protocol=protocol,
            receipt=receipt,
            outcome_value=outcome,
            missing_reason=None,
            adherence=1.0,
            timing_qualified=True,
            carryover_contaminated=False,
        )
        policy = update_policy(protocol, policy, receipt, observation).state
        receipts.append(receipt)
        observations.append(observation)
        history_sha256 = canonical_sha256(
            {
                "previous": history_sha256,
                "receipt": receipt.receipt_sha256,
                "observation": observation.observation_sha256,
            }
        )
    return _Trial(
        receipts=tuple(receipts),
        observations=tuple(observations),
        intervention_fraction=interventions / decisions,
    )


def _rejected_at_any_look(protocol: CausalProtocol, trial: _Trial) -> bool:
    return any(
        estimate_effect(protocol, trial.receipts, trial.observations, analysis_look).conclusion
        in {EffectConclusion.BENEFIT, EffectConclusion.HARM}
        for analysis_look in protocol.analysis_looks
    )


def _is_missing(
    mechanism: MissingMechanism,
    *,
    action: AssignedAction,
    outcome: float,
    protocol: CausalProtocol,
    fraction: float,
    draw: float,
) -> bool:
    if mechanism == "completely_at_random":
        probability = fraction
    elif mechanism == "action_dependent":
        probability = fraction * (1.5 if action is AssignedAction.INTERVENTION else 0.5)
    elif mechanism == "outcome_dependent":
        adverse = (protocol.outcome_upper - outcome) / (
            protocol.outcome_upper - protocol.outcome_lower
        )
        if not protocol.higher_is_better:
            adverse = 1.0 - adverse
        probability = fraction * (0.5 + adverse)
    else:
        adverse_action = action is AssignedAction.INTERVENTION
        adverse_outcome = outcome >= (protocol.outcome_lower + protocol.outcome_upper) / 2.0
        probability = fraction * (2.0 if adverse_action == adverse_outcome else 0.25)
    return draw < min(probability, 1.0)


def _with_missingness(
    protocol: CausalProtocol,
    trial: _Trial,
    mechanism: MissingMechanism,
    fraction: float,
    seed: int,
) -> _Trial:
    # Deterministic missingness simulation; no security token generation.
    generator = random.Random(seed)  # nosec B311
    observations: list[ProximalObservation] = []
    for receipt, source in zip(trial.receipts, trial.observations, strict=True):
        outcome_value = cast(float, source.outcome_value)
        missing = _is_missing(
            mechanism,
            action=receipt.action,
            outcome=outcome_value,
            protocol=protocol,
            fraction=fraction,
            draw=generator.random(),
        )
        observations.append(
            record_observation(
                protocol=protocol,
                receipt=receipt,
                outcome_value=None if missing else source.outcome_value,
                missing_reason=f"simulated_{mechanism}" if missing else None,
                adherence=1.0,
                timing_qualified=True,
                carryover_contaminated=False,
            )
        )
    return _Trial(trial.receipts, tuple(observations), trial.intervention_fraction)


def _missingness_results(
    protocol: CausalProtocol,
    design: CalibrationDesign,
    effect: float,
) -> tuple[MissingnessScenarioResult, ...]:
    mechanisms: tuple[MissingMechanism, ...] = (
        "completely_at_random",
        "action_dependent",
        "outcome_dependent",
        "worst_case_bounded",
    )
    stable = {mechanism: 0 for mechanism in mechanisms}
    for trial_index in range(design.trials):
        trial = _simulate_trial(
            protocol,
            decisions=design.decisions_per_trial,
            effect=effect,
            noise_standard_deviation=design.noise_standard_deviation,
            autoregression=design.autoregression,
            seed=design.simulation_seed + 1_000_000 + trial_index,
        )
        for offset, mechanism in enumerate(mechanisms):
            altered = _with_missingness(
                protocol,
                trial,
                mechanism,
                design.missing_fraction,
                design.simulation_seed + 2_000_000 + 10_000 * offset + trial_index,
            )
            result = estimate_effect(
                protocol,
                altered.receipts,
                altered.observations,
                protocol.analysis_looks[-1],
            )
            sensitivity = result.missingness_sensitivity
            stable[mechanism] += int(sensitivity is not None and sensitivity.sign_stable)
    return tuple(
        MissingnessScenarioResult(
            mechanism=mechanism,
            stable_conclusion_fraction=stable[mechanism] / design.trials,
        )
        for mechanism in mechanisms
    )


def calibrate_protocol(protocol: CausalProtocol, design: CalibrationDesign) -> CalibrationReport:
    """Run deterministic calibration without authorising live fielding."""

    if not verify_protocol(protocol):
        raise ValueError("protocol digest mismatch")
    if design.decisions_per_trial != protocol.analysis_looks[-1]:
        raise ValueError("decisions_per_trial must equal the final analysis look")
    power: list[PowerPoint] = []
    intervention_fractions: list[float] = []
    for effect_index, effect in enumerate(design.effect_sizes):
        rejected = 0
        for trial_index in range(design.trials):
            trial = _simulate_trial(
                protocol,
                decisions=design.decisions_per_trial,
                effect=effect,
                noise_standard_deviation=design.noise_standard_deviation,
                autoregression=design.autoregression,
                seed=design.simulation_seed + effect_index * 100_000 + trial_index,
            )
            rejected += int(_rejected_at_any_look(protocol, trial))
            if effect == design.effect_sizes[-1]:
                intervention_fractions.append(trial.intervention_fraction)
        power.append(PowerPoint(effect_size=effect, rejection_fraction=rejected / design.trials))
    type_i = power[0].rejection_fraction
    standard_error = math.sqrt(
        protocol.familywise_alpha * (1.0 - protocol.familywise_alpha) / design.trials
    )
    tolerance = min(protocol.familywise_alpha + 3.0 * standard_error, 1.0)
    strongest_effect = design.effect_sizes[-1]
    mean_intervention = sum(intervention_fractions) / len(intervention_fractions)
    report = CalibrationReport.model_construct(
        schema_id="fluctara.causal-calibration-report.v1",
        protocol_sha256=protocol.protocol_sha256,
        design=design,
        empirical_familywise_type_i_error=type_i,
        type_i_tolerance=tolerance,
        type_i_within_tolerance=type_i <= tolerance,
        power=tuple(power),
        power_monotonic=all(
            left.rejection_fraction <= right.rejection_fraction
            for left, right in zip(power, power[1:], strict=False)
        ),
        mean_regret_vs_oracle=strongest_effect * (1.0 - mean_intervention),
        mean_regret_vs_baseline=-strongest_effect * mean_intervention,
        missingness=_missingness_results(protocol, design, strongest_effect),
        backend=kernel_backend(),
        report_sha256="0" * 64,
    )
    return CalibrationReport.model_validate(
        {
            **report.model_dump(mode="python", by_alias=True),
            "report_sha256": calibration_report_digest(report),
        }
    )
