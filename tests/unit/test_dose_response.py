# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exposure Projection Tests
"""Population-prior, uncertainty, projection and carryover contracts."""

from __future__ import annotations

import importlib
import json
import math
import sys
from collections.abc import Callable
from copy import deepcopy
from typing import TypedDict

import pytest

import fluctara.intelligence.dose_response as module
from fluctara.intelligence.dose_response import (
    CarryoverStatus,
    DoseResponseModel,
    PopulationPrior,
    PriorBasis,
    PriorUncertainty,
)


class ScalarPriorChanges(TypedDict, total=False):
    e_max: float
    ed50: float
    decay_rate: float


class BoundedPriorChanges(TypedDict, total=False):
    effect_ceiling_bounds: tuple[float, float]
    half_maximum_exposure_bounds: tuple[float, float]
    decay_rate_bounds: tuple[float, float]


def test_population_prior_never_implies_a_personal_fit() -> None:
    state = DoseResponseModel().current_state()

    assert state.personal_parameter_fit_available is False
    assert state.response_ceiling_prior.basis is PriorBasis.UNCALIBRATED_POPULATION_PRIOR
    assert state.response_ceiling_prior.uncertainty is PriorUncertainty.UNQUANTIFIED
    assert state.decay_half_life_prior.value == pytest.approx(math.log(2) / 0.015)
    assert "estimated_half_life" not in state.__dict__
    assert "estimated_ceiling" not in state.__dict__


def test_bounded_decay_prior_propagates_uncertainty_to_half_life() -> None:
    model = DoseResponseModel(
        e_max=80.0,
        ed50=400.0,
        decay_rate=0.02,
        effect_ceiling_bounds=(70.0, 90.0),
        half_maximum_exposure_bounds=(300.0, 500.0),
        decay_rate_bounds=(0.01, 0.04),
    )
    state = model.current_state()

    assert state.response_ceiling_prior.uncertainty is PriorUncertainty.BOUNDED
    assert state.decay_half_life_prior.lower_bound == pytest.approx(math.log(2) / 0.04)
    assert state.decay_half_life_prior.upper_bound == pytest.approx(math.log(2) / 0.01)
    assert state.decay_half_life_prior.uncertainty is PriorUncertainty.BOUNDED


@pytest.mark.parametrize(
    ("prior", "message"),
    [
        (lambda: PopulationPrior(float("inf"), "x"), "value must be finite"),
        (lambda: PopulationPrior(1.0, "x", 0.0, None), "requires both bounds"),
        (lambda: PopulationPrior(None, "x", 0.0, 1.0), "undefined.*bounds"),
        (lambda: PopulationPrior(1.0, "x", float("nan"), 2.0), "bounds must be finite"),
        (lambda: PopulationPrior(1.0, "x", 2.0, 3.0), "lie within"),
    ],
)
def test_population_prior_rejects_false_precision(
    prior: Callable[[], PopulationPrior],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        prior()


def test_undefined_prior_has_explicit_uncertainty_state() -> None:
    prior = PopulationPrior(None, "hours")
    assert prior.uncertainty is PriorUncertainty.UNDEFINED


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"e_max": -1.0}, "effect-ceiling"),
        ({"e_max": float("nan")}, "effect-ceiling"),
        ({"ed50": 0.0}, "half-maximum"),
        ({"ed50": float("inf")}, "half-maximum"),
        ({"decay_rate": -0.1}, "decay-rate"),
        ({"decay_rate": float("nan")}, "decay-rate"),
    ],
)
def test_model_rejects_invalid_priors(kwargs: ScalarPriorChanges, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        DoseResponseModel(**kwargs)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"effect_ceiling_bounds": (-1.0, 90.0)}, "response-ceiling.*non-negative"),
        ({"half_maximum_exposure_bounds": (0.0, 600.0)}, "half-maximum.*positive"),
        ({"decay_rate_bounds": (-0.01, 0.1)}, "decay-rate.*non-negative"),
        ({"decay_rate_bounds": (0.1, 0.01)}, "decay-rate.*ordered"),
    ],
)
def test_model_rejects_scientifically_impossible_bounds(
    kwargs: BoundedPriorChanges, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        DoseResponseModel(**kwargs)


@pytest.mark.parametrize(
    ("score", "duration", "message"),
    [
        (float("nan"), 10.0, "finite"),
        (50.0, float("inf"), "finite"),
        (-1.0, 10.0, "supported range"),
        (101.0, 10.0, "supported range"),
        (50.0, 0.0, "supported range"),
    ],
)
def test_session_exposure_is_bounded(score: float, duration: float, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        DoseResponseModel().add_session(score, duration)


def test_observed_exposure_accumulates_without_fitting_priors() -> None:
    model = DoseResponseModel()
    first = model.add_session(60.0, 20.0)
    second = model.add_session(70.0, 30.0)

    assert first.cumulative_exposure_units == 12.0
    assert second.cumulative_exposure_units == 33.0
    assert second.projected_peak_response_units > first.projected_peak_response_units
    assert model.session_responses == [60.0, 70.0]
    assert second.response_ceiling_prior == first.response_ceiling_prior


def test_python_projection_path_and_decay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_HAS_RUST", False)
    model = DoseResponseModel(decay_rate=100.0)
    model.add_session(70.0, 30.0)
    model._last_time -= 3600.0
    state = model.current_state()

    assert state.projected_current_response_units < state.projected_peak_response_units
    assert state.projected_current_response_units >= 0.0


def test_module_import_has_a_deterministic_python_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rust_available = module._HAS_RUST
    with monkeypatch.context() as isolated:
        isolated.setitem(sys.modules, "fluctara_engine", None)
        assert importlib.reload(module)._HAS_RUST is False
    assert importlib.reload(module)._HAS_RUST is rust_available


def test_zero_decay_has_no_invented_half_life_or_timing() -> None:
    model = DoseResponseModel(decay_rate=0.0, decay_rate_bounds=(0.0, 0.1))
    assert model.population_prior_next_session_interval_hours() is None
    model.add_session(70.0, 30.0)
    state = model.current_state()

    assert state.decay_half_life_prior.value is None
    assert state.decay_half_life_prior.uncertainty is PriorUncertainty.UNDEFINED
    assert model.population_prior_next_session_interval_hours() is None


def test_unbounded_half_life_when_decay_interval_includes_zero() -> None:
    state = DoseResponseModel(decay_rate=0.02, decay_rate_bounds=(0.0, 0.04)).current_state()
    assert state.decay_half_life_prior.value is not None
    assert state.decay_half_life_prior.uncertainty is PriorUncertainty.UNQUANTIFIED


def test_carryover_diagnostics_preserve_noncausal_boundary() -> None:
    model = DoseResponseModel()
    assert model.carryover_diagnostic().status is CarryoverStatus.INSUFFICIENT_OBSERVATIONS
    for response in (80.0, 80.0, 50.0, 50.0):
        model.add_session(response, 20.0)
    reduced = model.carryover_diagnostic()

    assert reduced.status is CarryoverStatus.REDUCED_RECENT_RESPONSE
    assert reduced.retention_fraction == 0.625
    assert reduced.confounders_controlled is False
    assert "uncontrolled" in reduced.interpretation

    stable = DoseResponseModel()
    for response in (70.0, 72.0, 71.0, 73.0):
        stable.add_session(response, 20.0)
    assert stable.carryover_diagnostic().status is CarryoverStatus.STABLE_OBSERVED_PATTERN


def test_zero_baseline_cannot_produce_a_retention_claim() -> None:
    model = DoseResponseModel()
    for response in (0.0, 0.0, 50.0, 50.0):
        model.add_session(response, 20.0)
    diagnostic = model.carryover_diagnostic()
    assert diagnostic.status is CarryoverStatus.INSUFFICIENT_OBSERVATIONS
    assert diagnostic.retention_fraction is None


@pytest.mark.parametrize("threshold", [0.0, 1.01])
def test_carryover_threshold_is_bounded(threshold: float) -> None:
    with pytest.raises(ValueError, match="threshold"):
        DoseResponseModel().carryover_diagnostic(reduced_below=threshold)


def test_reset_clears_observations_but_preserves_priors() -> None:
    model = DoseResponseModel(effect_ceiling_bounds=(80.0, 90.0))
    model.add_session(50.0, 20.0)
    prior = model.response_ceiling_prior
    model.reset()

    assert model.current_state().session_count == 0
    assert model.session_responses == []
    assert model.response_ceiling_prior == prior


def test_current_serialization_round_trip_preserves_uncertainty() -> None:
    original = DoseResponseModel(
        e_max=72.0,
        ed50=240.0,
        decay_rate=0.03,
        effect_ceiling_bounds=(70.0, 75.0),
        half_maximum_exposure_bounds=(200.0, 300.0),
        decay_rate_bounds=(0.02, 0.04),
    )
    original.add_session(68.0, 25.0)
    original.add_session(74.0, 30.0)
    encoded = json.loads(json.dumps(original.to_dict()))
    restored = DoseResponseModel.from_dict(encoded)

    assert restored.response_ceiling_prior == original.response_ceiling_prior
    assert restored.half_maximum_exposure_prior == original.half_maximum_exposure_prior
    assert restored.decay_rate_prior == original.decay_rate_prior
    assert restored.session_responses == [68.0, 74.0]
    assert (
        restored.current_state().cumulative_exposure_units
        == original.current_state().cumulative_exposure_units
    )


def test_legacy_serialization_is_relabelled_as_unquantified_prior() -> None:
    legacy = {
        "e_max": 72.0,
        "ed50": 240.0,
        "decay_rate": 0.03,
        "cumulative_dose": 12.0,
        "last_time": 100.0,
        "sessions": [[100.0, 60.0, 20.0, 12.0]],
    }
    restored = DoseResponseModel.from_dict(deepcopy(legacy))

    assert restored.response_ceiling_prior.value == 72.0
    assert restored.response_ceiling_prior.uncertainty is PriorUncertainty.UNQUANTIFIED
    assert restored.current_state().cumulative_exposure_units == 12.0
    assert "e_max" not in restored.to_dict()


def test_empty_serialization_restores_documented_unquantified_priors() -> None:
    restored = DoseResponseModel.from_dict({})
    assert restored.response_ceiling_prior.value == 85.0
    assert restored.half_maximum_exposure_prior.value == 500.0
    assert restored.decay_rate_prior.value == 0.015


def test_stored_uncertainty_requires_both_bounds() -> None:
    payload = DoseResponseModel().to_dict()
    payload["response_ceiling_prior"]["lower_bound"] = 80.0
    with pytest.raises(ValueError, match="requires both bounds"):
        DoseResponseModel.from_dict(payload)
