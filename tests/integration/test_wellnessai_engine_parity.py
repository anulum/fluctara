# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI scores agree on the Python floor and the engine
"""Wellness AI predictions and risk scores are the same on both implementations.

The routes score fixed-weight rules either with the engine's linear predictor or with
the Python weighted sum. Every listed prediction and risk type is scored through the
routes for low, middling and high inputs on both, and the answers must be equal; the
import fallback is checked on a fresh module copy.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.wellnessaicompat import state as wellness_state
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._module_copy import fresh_copy

USER = "wellness-parity"
FEATURES = (
    "sleep_quality",
    "stress_level",
    "exercise",
    "social_interaction",
    "previous_mood",
)
INPUT_LEVELS = (0.0, 2.5, 5.0, 7.5, 10.0)


@pytest.fixture(autouse=True)
def _report_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Exercise the wellness contract with real choices for the test accounts."""
    grant_biometrics(USER)


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return the application signed in as the parity user."""
    signed_in = TestClient(create_app())
    signed_in.headers["Authorization"] = f"Bearer {create_token(USER, _AUTH_SECRET)}"
    return signed_in


def _scores(client: TestClient) -> list[Any]:
    """Score every listed prediction and risk type for each input level."""
    prediction_types = [
        item["id"]
        for item in client.get("/api/v3/wellness-ai/predict/types").json()["prediction_types"]
    ]
    risk_types = client.get("/api/v3/wellness-ai/risk/types").json()["risk_types"]
    answers: list[Any] = []
    for level in INPUT_LEVELS:
        predicted = client.post(
            "/api/v3/wellness-ai/predict",
            json={
                "user_id": USER,
                "prediction_types": prediction_types,
                "features": {name: level for name in FEATURES},
            },
        )
        assert predicted.status_code == 200, predicted.text
        answers.append(predicted.json()["predictions"])
        for risk in risk_types:
            assessed = client.post(
                "/api/v3/wellness-ai/risk/assess",
                json={
                    "user_id": USER,
                    "risk_type": risk["id"],
                    "indicators": {name: level for name in risk["indicators"]},
                },
            )
            assert assessed.status_code == 200, assessed.text
            assessment = assessed.json()["assessment"]
            answers.append(
                {key: value for key, value in assessment.items() if key != "assessed_at"}
            )
    return answers


def test_without_the_engine_the_scores_use_the_python_weighted_sum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the engine absent the module source selects the Python weighted sum."""
    without = fresh_copy(wellness_state, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False


if wellness_state._HAS_RUST:

    def test_python_and_the_engine_score_every_type_alike(
        client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every prediction and risk answer is identical on both implementations."""
        monkeypatch.setattr(wellness_state, "_HAS_RUST", True)
        native = _scores(client)
        monkeypatch.setattr(wellness_state, "_HAS_RUST", False)
        floor = _scores(client)
        assert floor == native
        levels = {answer["risk_level"] for answer in native if isinstance(answer, dict)}
        assert {"low", "critical"} <= levels
        # The answers for input 10 end the list: its predictions, then the two risks.
        at_ten = {item["prediction_type"]: item["value"] for item in native[-3]}
        assert at_ten["stress"] == 1.25
