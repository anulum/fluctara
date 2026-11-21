# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal numerical-kernel tests
"""Public numerical contracts shared by Python and Rust/PyO3 backends."""

from __future__ import annotations

import math
from typing import cast

import pytest

import fluctara.causal.native as module
from fluctara.causal.native import (
    KernelBackend,
    bounded_probability,
    deterministic_draw,
    kernel_backend,
    wcls_constant_effect,
)
from tests.unit._module_copy import fresh_copy


def test_probability_and_draw_are_bounded_and_replayable() -> None:
    probability = bounded_probability(
        (10.0,),
        (1.0,),
        baseline=0.5,
        strength=0.4,
        minimum=0.2,
        maximum=0.8,
        backend="python",
    )
    assert probability == 0.8
    draw = deterministic_draw(
        assignment_seed_sha256="seed",
        protocol_sha256="protocol",
        participant_sha256="participant",
        decision_index=3,
        history_sha256="history",
        policy_state_sha256="policy",
        backend="python",
    )
    assert draw == pytest.approx(0.9564261294095806)
    assert kernel_backend() in {"python_reference", "rust_pyo3"}


@pytest.mark.parametrize(
    ("features", "coefficients", "bounds", "message"),
    [
        ((), (), (0.5, 0.2, 0.1, 0.9), "equal non-zero length"),
        ((1.0,), (math.nan,), (0.5, 0.2, 0.1, 0.9), "finite"),
        ((1.0,), (1.0,), (0.5, 0.2, 0.9, 0.1), "probability bounds"),
        ((1.0,), (1.0,), (0.05, 0.2, 0.1, 0.9), "baseline"),
    ],
)
def test_probability_kernel_rejects_invalid_inputs(
    features: tuple[float, ...],
    coefficients: tuple[float, ...],
    bounds: tuple[float, float, float, float],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        bounded_probability(
            features,
            coefficients,
            baseline=bounds[0],
            strength=bounds[1],
            minimum=bounds[2],
            maximum=bounds[3],
            backend="python",
        )


def test_wcls_kernel_recovers_effect_and_hac_diagnostics() -> None:
    estimate = wcls_constant_effect(
        (False, True, False, True, False, True, False, True),
        (0.2, 0.8, 0.3, 0.7, 0.4, 0.6, 0.25, 0.75),
        (1.0, 3.0, 1.0, 3.0, 1.0, 3.0, 1.0, 3.0),
        centring_probability=0.5,
        hac_lag=1,
        backend="python",
    )
    assert estimate.effect == pytest.approx(2.0)
    assert estimate.standard_error < 1e-8
    assert estimate.minimum_propensity == 0.2
    assert estimate.maximum_propensity == 0.8
    assert 0.8 < estimate.maximum_weight < 1.0


@pytest.mark.parametrize(
    ("actions", "propensities", "outcomes", "centring", "message"),
    [
        ((True,), (0.5, 0.5), (1.0,), 0.5, "equal length"),
        ((True, False), (0.5, 0.5), (1.0, 0.0), 0.5, "at least three"),
        ((True, False, True), (0.5, 0.5, 0.5), (1.0, math.nan, 1.0), 0.5, "finite"),
        ((True, False, True), (0.0, 0.5, 0.5), (1.0, 0.0, 1.0), 0.5, "probabilities"),
        ((True, True, True), (0.5, 0.5, 0.5), (1.0, 1.0, 1.0), 0.5, "singular"),
    ],
)
def test_wcls_kernel_rejects_invalid_or_unidentified_designs(
    actions: tuple[bool, ...],
    propensities: tuple[float, ...],
    outcomes: tuple[float, ...],
    centring: float,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        wcls_constant_effect(
            actions,
            propensities,
            outcomes,
            centring_probability=centring,
            hac_lag=0,
            backend="python",
        )


def test_backend_selection_proves_python_rust_parity_or_explicit_absence() -> None:
    def estimate(backend: KernelBackend = "auto") -> tuple[float, ...]:
        return wcls_constant_effect(
            (False, True, False, True, False, True, False, True),
            (0.2, 0.8, 0.3, 0.7, 0.4, 0.6, 0.25, 0.75),
            (1.0, 3.0, 1.0, 3.0, 1.0, 3.0, 1.0, 3.0),
            centring_probability=0.5,
            hac_lag=1,
            backend=backend,
        )

    python = estimate("python")
    automatic = estimate()
    if kernel_backend() == "rust_pyo3":
        rust = estimate("rust")
        assert rust == pytest.approx(python)
        assert automatic == pytest.approx(rust)
        assert bounded_probability(
            (0.25,),
            (0.5,),
            baseline=0.5,
            strength=0.2,
            minimum=0.2,
            maximum=0.8,
            backend="rust",
        ) == pytest.approx(
            bounded_probability(
                (0.25,),
                (0.5,),
                baseline=0.5,
                strength=0.2,
                minimum=0.2,
                maximum=0.8,
                backend="python",
            )
        )
    else:
        assert automatic == python
        with pytest.raises(RuntimeError, match="unavailable"):
            estimate("rust")
    with pytest.raises(ValueError, match="backend must be"):
        estimate(cast(KernelBackend, "unsupported"))


def test_process_configuration_can_force_the_python_kernels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`FLUCTARA_CAUSAL_KERNEL_BACKEND=python` must refuse the compiled import.

    The opt-out exists so a deployment can pin the reference implementation
    without rebuilding, and so a numerical disagreement can be reproduced
    against Python alone. It is decided once at import, which is why proving it
    works means loading a fresh copy of the module rather than calling a function.
    """

    rust_available = module._HAS_RUST
    pinned = fresh_copy(
        module, monkeypatch, environment={"FLUCTARA_CAUSAL_KERNEL_BACKEND": "python"}
    )
    assert pinned._HAS_RUST is False
    assert pinned.kernel_backend() == "python_reference"
    assert fresh_copy(module, monkeypatch)._HAS_RUST is rust_available
