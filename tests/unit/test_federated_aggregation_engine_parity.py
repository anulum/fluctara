# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated releases with and without the compiled engine
"""Federated protocol releases follow the same rules with and without the compiled engine.

The noise differs by design, so the comparison uses a budget large enough to make the noise
negligible (clipping and averaging must then agree) and the refusals, which must agree
exactly. Defined only where the engine is installed.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

import fluctara.federated.aggregation as aggregation
from fluctara.federated.aggregation import aggregate_protocol_updates

if aggregation._HAS_RUST:
    UPDATES = [
        {
            "protocol_id": "focus-alpha",
            "parameters": {"beat": 0.2, "depth": -0.4},
            "evs_score": 0.5,
        },
        {"protocol_id": "focus-alpha", "parameters": {"beat": 3.0, "depth": 1.0}, "evs_score": 0.9},
        {
            "protocol_id": "focus-alpha",
            "parameters": {"beat": -0.6, "depth": 0.1},
            "evs_score": 1.4,
        },
    ]

    def _released(
        monkeypatch: pytest.MonkeyPatch, native: bool, updates: list[dict[str, Any]], **options: Any
    ) -> dict[str, Any] | None:
        """Release ``updates`` on one implementation; the Python floor gets a seeded generator."""
        monkeypatch.setattr(aggregation, "_HAS_RUST", native)
        return aggregate_protocol_updates(
            updates, rng=None if native else random.Random(1), **options
        )

    @pytest.mark.parametrize("clip_norm", [0.5, 1.0, 10.0])
    def test_negligible_noise_releases_the_same_clipped_mean(
        monkeypatch: pytest.MonkeyPatch, clip_norm: float
    ) -> None:
        """With a huge budget the Laplace release is the clipped mean on both."""
        options = {"epsilon": 1e9, "clip_norm": clip_norm, "mechanism": "laplace"}
        native = _released(monkeypatch, True, UPDATES, **options)
        python = _released(monkeypatch, False, UPDATES, **options)
        assert native is not None and python is not None
        assert python["protocol_id"] == native["protocol_id"] == "focus-alpha"
        assert python["parameters"].keys() == native["parameters"].keys()
        for name, value in native["parameters"].items():
            assert python["parameters"][name] == pytest.approx(value, abs=1e-6)
        assert python["evs_score"] == pytest.approx(native["evs_score"], abs=1e-6)

    @pytest.mark.parametrize(
        "options",
        [
            {"epsilon": 0.0},
            {"epsilon": float("nan")},
            {"epsilon": float("inf")},
            {"epsilon": 1.0, "clip_norm": 0.0},
            {"epsilon": 1.0, "delta": 0.0, "mechanism": "gaussian"},
            {"epsilon": 1.0, "delta": 1.0, "mechanism": "gaussian"},
        ],
    )
    def test_both_implementations_refuse_the_same_privacy_parameters(
        monkeypatch: pytest.MonkeyPatch, options: dict[str, Any]
    ) -> None:
        """An out-of-domain budget, bound or failure probability is refused on both."""
        assert _released(monkeypatch, True, UPDATES, **options) is None
        assert _released(monkeypatch, False, UPDATES, **options) is None

    def test_nothing_to_aggregate_and_an_unknown_mechanism_agree(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """No updates release nothing; an unknown mechanism is an error on both."""
        for native in (True, False):
            assert _released(monkeypatch, native, [], epsilon=1.0) is None
            with pytest.raises(ValueError, match="mechanism must be"):
                _released(monkeypatch, native, UPDATES, epsilon=1.0, mechanism="exponential")
