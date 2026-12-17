# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal numerical backend selection
"""Numerically equivalent Python and compiled causal kernels."""

from __future__ import annotations

import hashlib
import math
import os
from typing import TYPE_CHECKING, Literal, NamedTuple

KernelBackend = Literal["auto", "python", "rust"]

if TYPE_CHECKING:
    from fluctara_engine import (
        py_causal_bounded_probability as _rust_probability,
    )
    from fluctara_engine import py_causal_deterministic_draw as _rust_draw
    from fluctara_engine import py_causal_wcls_constant_effect as _rust_wcls
else:
    try:
        if os.getenv("FLUCTARA_CAUSAL_KERNEL_BACKEND") == "python":
            raise ImportError("Python causal kernels requested by process configuration")
        from fluctara_engine import (
            py_causal_bounded_probability as _rust_probability,
        )
        from fluctara_engine import py_causal_deterministic_draw as _rust_draw
        from fluctara_engine import py_causal_wcls_constant_effect as _rust_wcls
    except ImportError:
        _rust_probability = None
        _rust_draw = None
        _rust_wcls = None

_HAS_RUST = _rust_probability is not None


class KernelEstimate(NamedTuple):
    """Constant-effect WCLS estimate returned by either numerical backend."""

    effect: float
    standard_error: float
    minimum_propensity: float
    maximum_propensity: float
    maximum_weight: float


def kernel_backend() -> str:
    """Return the causal numerical backend selected for the current process.

    Set ``FLUCTARA_CAUSAL_KERNEL_BACKEND=python`` before process start to force
    the auditable reference implementation even when the extension is present.
    """

    return "rust_pyo3" if _HAS_RUST else "python_reference"


def _use_rust(backend: KernelBackend) -> bool:
    if backend not in {"auto", "python", "rust"}:
        raise ValueError("backend must be auto, python, or rust")
    if backend == "rust" and not _HAS_RUST:
        raise RuntimeError("the Rust/PyO3 causal backend is unavailable")
    return _HAS_RUST if backend == "auto" else backend == "rust"


def bounded_probability(
    features: tuple[float, ...],
    coefficients: tuple[float, ...],
    *,
    baseline: float,
    strength: float,
    minimum: float,
    maximum: float,
    backend: KernelBackend = "auto",
) -> float:
    """Compute the frozen bounded intervention probability."""

    if _use_rust(backend):
        return _rust_probability(features, coefficients, baseline, strength, minimum, maximum)
    if not features or len(features) != len(coefficients):
        raise ValueError("features and coefficients must have equal non-zero length")
    values = (*features, *coefficients, baseline, strength, minimum, maximum)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("all numerical inputs must be finite")
    if not 0.0 < minimum < maximum < 1.0:
        raise ValueError("probability bounds must satisfy 0 < minimum < maximum < 1")
    if not minimum <= baseline <= maximum or not 0.0 <= strength <= 1.0:
        raise ValueError("baseline and strength must respect their frozen bounds")
    score = sum(
        feature * coefficient for feature, coefficient in zip(features, coefficients, strict=True)
    )
    return min(max(baseline + strength * math.tanh(score), minimum), maximum)


def deterministic_draw(
    *,
    assignment_seed_sha256: str,
    protocol_sha256: str,
    participant_sha256: str,
    decision_index: int,
    history_sha256: str,
    policy_state_sha256: str,
    backend: KernelBackend = "auto",
) -> float:
    """Derive a counter-based uniform draw from immutable decision identity."""

    if _use_rust(backend):
        return _rust_draw(
            assignment_seed_sha256,
            protocol_sha256,
            participant_sha256,
            decision_index,
            history_sha256,
            policy_state_sha256,
        )
    hasher = hashlib.sha256()
    for value in (
        assignment_seed_sha256,
        protocol_sha256,
        participant_sha256,
        history_sha256,
        policy_state_sha256,
    ):
        encoded = value.encode()
        hasher.update(len(encoded).to_bytes(8, "big"))
        hasher.update(encoded)
    hasher.update(decision_index.to_bytes(8, "big"))
    return int.from_bytes(hasher.digest()[:8], "big") / 2**64


def _inverse_2x2(a: float, b: float, d: float) -> tuple[tuple[float, float], ...]:
    determinant = a * d - b * b
    if not math.isfinite(determinant) or determinant <= math.ulp(1.0) * max(abs(a * d), 1.0):
        raise ValueError("weighted design matrix is singular")
    return ((d / determinant, -b / determinant), (-b / determinant, a / determinant))


def _python_wcls(
    actions: tuple[bool, ...],
    propensities: tuple[float, ...],
    outcomes: tuple[float, ...],
    centring_probability: float,
    hac_lag: int,
) -> KernelEstimate:
    n = len(actions)
    if len(propensities) != n or len(outcomes) != n:
        raise ValueError("input vectors must have equal length")
    if n < 3:
        raise ValueError("at least three complete decisions are required")
    if not math.isfinite(centring_probability) or not all(map(math.isfinite, outcomes)):
        raise ValueError("all numerical inputs must be finite")
    if not 0.0 < centring_probability < 1.0 or any(
        not math.isfinite(value) or not 0.0 < value < 1.0 for value in propensities
    ):
        raise ValueError("probabilities must be strictly between zero and one")
    rows: list[tuple[tuple[float, float], float, float]] = []
    for action, propensity, outcome in zip(actions, propensities, outcomes, strict=True):
        action_value = float(action)
        weight = (
            centring_probability / propensity
            if action
            else (1.0 - centring_probability) / (1.0 - propensity)
        )
        rows.append(((1.0, action_value - centring_probability), weight, outcome))
    gram00 = sum(weight for _, weight, _ in rows)
    gram01 = sum(weight * x[1] for x, weight, _ in rows)
    gram11 = sum(weight * x[1] * x[1] for x, weight, _ in rows)
    inverse = _inverse_2x2(gram00, gram01, gram11)
    rhs0 = sum(weight * outcome for _, weight, outcome in rows)
    rhs1 = sum(weight * x[1] * outcome for x, weight, outcome in rows)
    coefficients = (
        inverse[0][0] * rhs0 + inverse[0][1] * rhs1,
        inverse[1][0] * rhs0 + inverse[1][1] * rhs1,
    )
    scores = tuple(
        (
            weight * (outcome - coefficients[0] - coefficients[1] * x[1]),
            weight * x[1] * (outcome - coefficients[0] - coefficients[1] * x[1]),
        )
        for x, weight, outcome in rows
    )
    meat = [[sum(score[j] * score[k] for score in scores) for k in range(2)] for j in range(2)]
    for lag in range(1, min(hac_lag, n - 1) + 1):
        bartlett = 1.0 - lag / (hac_lag + 1)
        for index in range(lag, n):
            for j in range(2):
                for k in range(2):
                    meat[j][k] += bartlett * (
                        scores[index][j] * scores[index - lag][k]
                        + scores[index - lag][j] * scores[index][k]
                    )
    row = inverse[1]
    left = (
        row[0] * meat[0][0] + row[1] * meat[1][0],
        row[0] * meat[0][1] + row[1] * meat[1][1],
    )
    variance = max((left[0] * row[0] + left[1] * row[1]) * n / (n - 2), 0.0)
    return KernelEstimate(
        coefficients[1],
        math.sqrt(variance),
        min(propensities),
        max(propensities),
        max(weight for _, weight, _ in rows),
    )


def wcls_constant_effect(
    actions: tuple[bool, ...],
    propensities: tuple[float, ...],
    outcomes: tuple[float, ...],
    *,
    centring_probability: float,
    hac_lag: int,
    backend: KernelBackend = "auto",
) -> KernelEstimate:
    """Estimate a constant marginal effect with stabilised WCLS and HAC error."""

    if _use_rust(backend):
        result = _rust_wcls(actions, propensities, outcomes, centring_probability, hac_lag)
        return KernelEstimate(*result)
    return _python_wcls(actions, propensities, outcomes, centring_probability, hac_lag)
