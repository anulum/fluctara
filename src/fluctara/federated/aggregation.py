# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Differentially private protocol aggregation
"""Differentially private federated aggregation of protocol updates.

Central-model DP-FedAvg (McMahan, Ramage, Talwar & Zhang 2018, *Learning
Differentially Private Recurrent Language Models*, ICLR): every client update
is norm-clipped, the clipped updates are averaged **uniformly** (client-supplied
importance weights would destroy the finite-sensitivity contract), and
calibrated noise is added to the released mean. The EVS score is released as
one extra ``[0, 1]``-clamped coordinate of the same query, so a single
``(ε, δ)`` budget covers the whole response.

Sensitivity under replace-one adjacency with ``n`` participants, parameter
clip bound ``C``, and EVS clamped to ``[0, 1]``: ``Δ₁ = (2C + 1)/n``
(Laplace, L1 clipping) and ``Δ₂ = √(4C² + 1)/n`` (Gaussian, L2 clipping).

The Rust path (``fluctara_engine.RustFederatedAggregator``) is authoritative;
the pure-Python floor implements the identical algorithm on ``fluctara.dp``.
"""

from __future__ import annotations

import math
import random
from importlib import import_module
from typing import TYPE_CHECKING, Any

from fluctara import dp

if TYPE_CHECKING:
    from fluctara_engine import (
        RustFederatedAggregator,
        RustProtocolWeights,
    )
else:
    try:
        from fluctara_engine import (
            RustFederatedAggregator,
            RustProtocolWeights,
        )
    except ImportError:
        RustFederatedAggregator = None
        RustProtocolWeights = None

# API-version sentinel: the DP-calibrated aggregator ships together with
# this symbol; a wheel lacking it predates the four-argument constructor.
_HAS_RUST = RustFederatedAggregator is not None and hasattr(
    import_module("fluctara_engine"), "py_analytic_gaussian_sigma"
)

__all__ = ["aggregate_protocol_updates"]


def _release_floor(
    updates: list[dict[str, Any]],
    epsilon: float,
    delta: float,
    clip_norm: float,
    mechanism: str,
    rng: random.Random | None,
) -> dict[str, Any] | None:
    """Pure-Python DP-FedAvg release mirroring the Rust aggregator."""
    n = len(updates)
    if not (math.isfinite(epsilon) and epsilon > 0.0):
        return None
    if not (math.isfinite(clip_norm) and clip_norm > 0.0):
        return None
    keys = sorted({k for u in updates for k in u["parameters"]})

    if mechanism == "laplace":
        sensitivity = (2.0 * clip_norm + 1.0) / n
        scale = dp.laplace_scale(epsilon, sensitivity)
    else:
        sensitivity = math.sqrt(4.0 * clip_norm * clip_norm + 1.0) / n
        try:
            scale = dp.analytic_gaussian_sigma(epsilon, delta, sensitivity)
        except ValueError:
            return None

    param_sums = [0.0] * len(keys)
    evs_sum = 0.0
    clip = dp.clip_l1 if mechanism == "laplace" else dp.clip_l2
    for u in updates:
        raw = [float(u["parameters"].get(k, 0.0)) for k in keys]
        clipped = clip(raw, clip_norm)
        param_sums = [s + v for s, v in zip(param_sums, clipped, strict=True)]
        evs = float(u["evs_score"])
        evs_sum += min(max(evs, 0.0), 1.0) if math.isfinite(evs) else 0.0

    means = [s / n for s in param_sums] + [evs_sum / n]
    if mechanism == "laplace":
        noised = dp.add_laplace_noise(means, scale, rng)
    else:
        noised = dp.add_gaussian_noise(means, scale, rng)
    return {
        "protocol_id": str(updates[0]["protocol_id"]),
        "parameters": dict(zip(keys, noised[:-1], strict=True)),
        "evs_score": min(max(noised[-1], 0.0), 1.0),
    }


def aggregate_protocol_updates(
    updates: list[dict[str, Any]],
    epsilon: float = 1.0,
    delta: float = 1e-5,
    clip_norm: float = 1.0,
    mechanism: str = "laplace",
    rng: random.Random | None = None,
) -> dict[str, Any] | None:
    """Aggregate local protocol updates into one differentially private release.

    Parameters
    ----------
    updates : list[dict[str, Any]]
        Client updates, each with ``protocol_id`` (str), ``parameters``
        (dict[str, float]) and ``evs_score`` (float).
    epsilon : float
        Privacy budget for this release; finite and positive.
    delta : float
        Failure probability in ``(0, 1)``; Gaussian mechanism only.
    clip_norm : float
        Norm clip bound ``C`` applied to every parameter vector (L1 for
        Laplace, L2 for Gaussian).
    mechanism : str
        ``"laplace"`` (pure ε-DP) or ``"gaussian"`` ((ε, δ)-DP via the
        analytic calibration).
    rng : random.Random | None
        Randomness for the Python floor (testing); the Rust path draws from
        its own thread RNG and ignores this.

    Returns
    -------
    dict[str, Any] | None
        ``{"protocol_id", "parameters", "evs_score"}`` with noised values,
        or ``None`` when there is nothing to aggregate or the privacy
        parameters are out of domain (the release is refused rather than
        emitted unprotected).

    Raises
    ------
    ValueError
        If ``mechanism`` is not a known mechanism name.
    """
    if mechanism not in ("laplace", "gaussian"):
        raise ValueError("mechanism must be 'laplace' or 'gaussian'")
    if not updates:
        return None
    if _HAS_RUST and rng is None:
        aggregator = RustFederatedAggregator(epsilon, delta, clip_norm, mechanism)
        rust_updates = [
            RustProtocolWeights(str(u["protocol_id"]), dict(u["parameters"]), float(u["evs_score"]))
            for u in updates
        ]
        result = aggregator.aggregate(rust_updates)
        if result is None:
            return None
        return {
            "protocol_id": result.protocol_id,
            "parameters": dict(result.parameters),
            "evs_score": float(result.evs_score),
        }
    return _release_floor(updates, epsilon, delta, clip_norm, mechanism, rng)
