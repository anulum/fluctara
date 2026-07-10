# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Intelligence Route Contract Tests
"""End-to-end contract tests for the stateless / recommendation surface of
``/api/v1/intelligence``.

The per-user BOLA scoping of the monitoring sessions and ``/insights`` lives in
``tests/integration/test_intelligence_authz.py``, and the durable optimiser
(``/optimize`` + ``/optimize/outcome`` bandit hydration) in
``tests/integration/test_intelligence_optimizer_durability.py``. This file pins
the residual surface those leave uncovered (no mocks; the routes run the real
recommender / effectiveness / Q-learning modules): ``/recommend`` driven through
the real lazily-constructed ``OutcomeTracker`` (isolated to a tmp database), the
stateless ``/effectiveness`` scorer, the real-time ``/optimize/adapt`` nudge, and
the auth contract (non-exempt prefix -> 401 anonymous). The module's lazy
singletons are reset per test.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.intelligence as intel
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/intelligence"
_SINGLETONS = ("_tracker", "_recommender", "_optimizer", "_monitor")


@pytest.fixture(autouse=True)
def _reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Isolate the lazily-created OutcomeTracker's sibling database in tmp.
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    for attr in _SINGLETONS:
        setattr(intel, attr, None)
    intel._hydrated.clear()
    yield
    for attr in _SINGLETONS:
        setattr(intel, attr, None)
    intel._hydrated.clear()


def _as(user_id: str = "intel-user") -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRecommend:
    def test_recommend_on_empty_history(self) -> None:
        # A cold module lazily builds the real OutcomeTracker; an empty history
        # still returns a well-formed recommendation payload.
        body = _as().get(f"{_BASE}/recommend").json()
        assert "recommendations" in body
        assert isinstance(body["recommendations"], list)


class TestEffectiveness:
    def test_effectiveness_scores_a_session(self) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/effectiveness",
                json={"baseline": {}, "measurements": {}, "goal": "relaxation"},
            )
            .json()
        )
        assert {"total", "level", "metrics", "recommendations"} <= set(body)
        assert isinstance(body["metrics"], dict)


class TestOptimizeAdapt:
    def test_realtime_adapt_returns_an_action(self) -> None:
        body = (
            _as()
            .post(
                f"{_BASE}/optimize/adapt",
                json={"biometric_state": [0.5, 0.5, 0.5, 0.5]},
            )
            .json()
        )
        assert "action" in body
        assert isinstance(body["action"], dict)


class TestAuthContract:
    def test_surface_requires_authentication(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/recommend").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/effectiveness", json={"baseline": {}, "measurements": {}}
            ).status_code
            == 401
        )
