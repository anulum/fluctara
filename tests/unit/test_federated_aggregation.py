# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Differentially private protocol aggregation tests
"""Tests for :mod:`fluctara.federated.aggregation`.

The Python floor is pinned exactly with injected seeded generators (passing
``rng`` forces the floor, so these hold whether or not the Rust wheel is
built); the Rust marshalling boundary is pinned with a deterministic stub.
"""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

import fluctara.federated.aggregation as agg
from fluctara import dp
from fluctara.federated.aggregation import aggregate_protocol_updates


def _update(protocol_id: str, parameters: dict[str, float], evs_score: float) -> dict[str, Any]:
    return {"protocol_id": protocol_id, "parameters": parameters, "evs_score": evs_score}


class TestFloorRelease:
    def test_empty_updates_yield_none(self) -> None:
        assert aggregate_protocol_updates([], rng=random.Random(1)) is None

    def test_unknown_mechanism_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="mechanism"):
            aggregate_protocol_updates([_update("p", {"a": 1.0}, 0.5)], mechanism="exponential")

    def test_out_of_domain_privacy_parameters_refuse_the_release(self) -> None:
        updates = [_update("p", {"a": 1.0}, 0.5)]
        assert aggregate_protocol_updates(updates, epsilon=0.0, rng=random.Random(1)) is None
        assert aggregate_protocol_updates(updates, clip_norm=0.0, rng=random.Random(1)) is None
        assert (
            aggregate_protocol_updates(
                updates, mechanism="gaussian", delta=0.0, rng=random.Random(1)
            )
            is None
        )

    def test_laplace_release_is_the_noised_clipped_uniform_mean(self) -> None:
        updates = [
            _update("proto", {"alpha": 0.4, "beta": -0.2}, 0.8),
            _update("proto", {"alpha": 0.1}, 0.6),
        ]
        result = aggregate_protocol_updates(updates, epsilon=1.0, rng=random.Random(7))
        assert result is not None

        # Reconstruct: sorted keys (alpha, beta) then EVS; C = 1, n = 2,
        # Δ₁ = (2C + 1)/n = 1.5 → b = 1.5.
        scale = dp.laplace_scale(1.0, 1.5)
        c1 = dp.clip_l1([0.4, -0.2], 1.0)
        c2 = dp.clip_l1([0.1, 0.0], 1.0)
        means = [
            (c1[0] + c2[0]) / 2.0,
            (c1[1] + c2[1]) / 2.0,
            (0.8 + 0.6) / 2.0,
        ]
        noised = dp.add_laplace_noise(means, scale, random.Random(7))
        assert result["protocol_id"] == "proto"
        assert result["parameters"] == {"alpha": noised[0], "beta": noised[1]}
        assert result["evs_score"] == min(max(noised[2], 0.0), 1.0)

    def test_gaussian_release_covers_the_key_union(self) -> None:
        updates = [
            _update("proto", {"x": 0.3, "y": 0.1}, 0.7),
            _update("proto", {"y": 0.2, "z": -0.1}, 0.9),
        ]
        result = aggregate_protocol_updates(updates, mechanism="gaussian", rng=random.Random(11))
        assert result is not None
        assert sorted(result["parameters"]) == ["x", "y", "z"]
        assert 0.0 <= result["evs_score"] <= 1.0

    def test_one_hostile_update_has_bounded_influence(self) -> None:
        # Identical seed → identical noise; the released difference is purely
        # the clipped-mean shift, capped by the clip bound at C/n = 0.5.
        benign = [_update("p", {"a": 0.2}, 0.5), _update("p", {"a": 0.4}, 0.5)]
        hostile = [_update("p", {"a": 0.2}, 0.5), _update("p", {"a": 1e9}, 0.5)]
        rb = aggregate_protocol_updates(benign, rng=random.Random(3))
        rh = aggregate_protocol_updates(hostile, rng=random.Random(3))
        assert rb is not None and rh is not None
        assert abs(rh["parameters"]["a"] - rb["parameters"]["a"]) <= 0.5 + 1e-12

    def test_non_finite_evs_is_zeroed_and_release_stays_clamped(self) -> None:
        updates = [_update("p", {"a": 0.1}, math.nan), _update("p", {"a": 0.1}, 9.0)]
        for seed in range(10):
            result = aggregate_protocol_updates(updates, epsilon=100.0, rng=random.Random(seed))
            assert result is not None
            assert 0.0 <= result["evs_score"] <= 1.0


class TestRustBoundary:
    def test_rust_result_is_marshalled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _Weights:
            def __init__(self, protocol_id: str, parameters: dict[str, float], evs: float) -> None:
                self.protocol_id = protocol_id
                self.parameters = parameters
                self.evs_score = evs

        class _Aggregator:
            def __init__(
                self, epsilon: float, delta: float, clip_norm: float, mechanism: str
            ) -> None:
                assert (epsilon, delta, clip_norm, mechanism) == (2.0, 1e-6, 0.5, "gaussian")

            def aggregate(self, updates: list[_Weights]) -> _Weights:
                return _Weights("proto-x", {"a": 1.5}, 0.75)

        monkeypatch.setattr(agg, "_HAS_RUST", True)
        monkeypatch.setattr(agg, "RustFederatedAggregator", _Aggregator, raising=False)
        monkeypatch.setattr(agg, "RustProtocolWeights", _Weights, raising=False)
        result = aggregate_protocol_updates(
            [_update("p1", {"a": 1.0}, 0.5)],
            epsilon=2.0,
            delta=1e-6,
            clip_norm=0.5,
            mechanism="gaussian",
        )
        assert result == {"protocol_id": "proto-x", "parameters": {"a": 1.5}, "evs_score": 0.75}

    def test_rust_refusal_maps_to_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _Weights:
            def __init__(self, protocol_id: str, parameters: dict[str, float], evs: float) -> None:
                pass

        class _Aggregator:
            def __init__(self, *args: object) -> None:
                pass

            def aggregate(self, updates: list[_Weights]) -> None:
                return None

        monkeypatch.setattr(agg, "_HAS_RUST", True)
        monkeypatch.setattr(agg, "RustFederatedAggregator", _Aggregator, raising=False)
        monkeypatch.setattr(agg, "RustProtocolWeights", _Weights, raising=False)
        assert aggregate_protocol_updates([_update("p", {"a": 1.0}, 0.5)]) is None

    def test_supplied_rng_forces_the_deterministic_floor(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Even with Rust "present", an injected rng must route to the floor —
        # the Rust path cannot honour a Python generator.
        monkeypatch.setattr(agg, "_HAS_RUST", True)
        monkeypatch.setattr(agg, "RustFederatedAggregator", None, raising=False)
        monkeypatch.setattr(agg, "RustProtocolWeights", None, raising=False)
        a = aggregate_protocol_updates([_update("p", {"a": 0.2}, 0.5)], rng=random.Random(5))
        b = aggregate_protocol_updates([_update("p", {"a": 0.2}, 0.5)], rng=random.Random(5))
        assert a == b
        assert a is not None
