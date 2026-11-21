# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session outcome prediction with and without the compiled engine
"""The session predictor predicts and learns the same with and without the compiled engine.

Twelve sessions are predicted and then learned from on each implementation; every
prediction, grade and the learned weights must agree. Defined only where the engine is
installed.
"""

from __future__ import annotations

import pytest

import fluctara.intelligence.session_predictor as session_predictor
from fluctara.intelligence.session_predictor import SessionFeatures, SessionPredictor

if session_predictor._HAS_RUST:

    def _history(
        monkeypatch: pytest.MonkeyPatch, native: bool
    ) -> tuple[list[tuple[float, str]], dict[str, float]]:
        """Predict, then learn from, twelve sessions on one implementation."""
        monkeypatch.setattr(session_predictor, "_HAS_RUST", native)
        predictor = SessionPredictor()
        predictions = []
        for k in range(12):
            features = SessionFeatures(
                user_session_count=k,
                protocol_session_count=k // 2,
                avg_prior_evs=40.0 + k,
                best_prior_evs=60.0 + k,
                trend_slope=-3.0 + 0.5 * k,
                hour_of_day=(7 + k) % 24,
                is_morning=k % 2 == 0,
                is_evening=k % 3 == 0,
                duration_min=20.0 + k,
                has_biometric_device=k % 2 == 1,
            )
            result = predictor.predict(features)
            predictions.append((result.predicted_evs, result.predicted_grade))
            predictor.update(features, 90.0 - 7.0 * k)
        return predictions, predictor.get_weights()

    def test_both_implementations_predict_and_learn_alike(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Predictions, grades and learned weights agree to floating-point rounding."""
        native_predictions, native_weights = _history(monkeypatch, True)
        python_predictions, python_weights = _history(monkeypatch, False)
        assert [grade for _, grade in python_predictions] == [
            grade for _, grade in native_predictions
        ]
        assert [value for value, _ in python_predictions] == pytest.approx(
            [value for value, _ in native_predictions], rel=1e-9, abs=1e-9
        )
        assert python_weights.keys() == native_weights.keys()
        for name, weight in native_weights.items():
            assert python_weights[name] == pytest.approx(weight, rel=1e-9, abs=1e-12)
