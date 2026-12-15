# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Intelligence Route Contract Tests
"""End-to-end contract tests for ``/api/v1/intelligence``.

All tests exercise the real routes, SQLite ORM persistence, rights store,
recommender, UCB1/Q-learning optimiser, effectiveness scorer, and continuous
monitor with real consent records and database isolation.
"""

from __future__ import annotations

import json
import os
import random
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.intelligence as intel
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import get_engine, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.intelligence.persistence import OptimizerOutcomeStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/intelligence"
_APP = create_app()
_ENV_KEYS = ("FLUCTARA_DB_PATH", "FLUCTARA_RIGHTS_DB_PATH")
_GOALS = (
    "maximize_entrainment",
    "maximize_coherence",
    "minimize_time",
    "deep_state",
    "quick_recovery",
)


def _clear_singletons() -> None:
    """Close any open outcome tracker and reset all lazy intelligence globals."""
    tracker = intel._tracker
    if tracker is not None and not tracker.is_closed():
        tracker.close()
    intel._tracker = None
    intel._recommender = None
    intel._optimizer = None
    intel._monitor = None
    intel._hydrated.clear()
    intel._session_rewards.clear()


@pytest.fixture(autouse=True)
def _reset(tmp_path: Path) -> Iterator[None]:
    """Isolate SQLite databases, rights store, and route singletons per test."""
    present = tuple(_ENV_KEYS & os.environ.keys())
    saved_env = dict(zip(present, map(os.environ.__getitem__, present), strict=True))
    os.environ["FLUCTARA_DB_PATH"] = str(tmp_path / "fluctara.db")
    os.environ["FLUCTARA_RIGHTS_DB_PATH"] = str(tmp_path / "rights.db")
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    reset_rights_store()
    _clear_singletons()
    try:
        yield
    finally:
        _clear_singletons()
        reset_rights_store()
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ.update(saved_env)


def _as(user_id: str = "intel-user") -> TestClient:
    """Return an authenticated test client for ``user_id``."""
    client = TestClient(_APP)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    """Record an explicit ``PUR-BIOMETRIC`` grant in the real rights store."""
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _post_raw(client: TestClient, path: str, payload: dict[str, object]) -> int:
    """POST ``payload`` with ``allow_nan=True`` so non-finite JSON tokens reach the API."""
    response = client.post(
        path,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"Content-Type": "application/json"},
    )
    return response.status_code


class TestRecommendationsAndInsights:
    """Recommendations, session insights, and lazy tracker recovery."""

    def test_recommend_and_insights_lifecycle(self) -> None:
        """Cold tracker builds on first call, serves owner insights, and hides missing IDs."""
        alice = _as("rec-alice")
        bob = _as("rec-bob")
        empty = alice.get(f"{_BASE}/recommend")
        assert empty.status_code == 200
        assert empty.json()["recommendations"] == [
            {"protocol_id": "instant_calm", "reason": "First session default", "confidence": 0.9}
        ]
        tracker = intel._lazy_tracker()
        outcome = tracker.record(
            protocol_id="deep_focus",
            duration_s=1300.0,
            evs_grade="A",
            evs_avg=86.0,
            evs_peak=91.0,
            hrv_metrics={"rmssd": 52.0},
            user_id="rec-alice",
        )
        owner_insights = alice.get(f"{_BASE}/insights/{outcome.session_id}")
        assert owner_insights.status_code == 200
        assert owner_insights.json()["strengths"]
        assert bob.get(f"{_BASE}/insights/{outcome.session_id}").status_code == 404
        assert alice.get(f"{_BASE}/insights/missing-session").status_code == 404
        populated = alice.get(f"{_BASE}/recommend?limit=5")
        assert populated.status_code == 200
        assert isinstance(populated.json()["recommendations"], list)

    def test_closed_tracker_singleton_is_reopened_on_next_access(self) -> None:
        """A closed shared OutcomeTracker singleton is replaced before the next route read."""
        first = intel._lazy_tracker()
        first.close()
        assert first.is_closed()
        reopened = intel._lazy_tracker()
        assert reopened is not first
        assert not reopened.is_closed()
        # Leave the reopened tracker closed at teardown to cover the already-closed branch.
        reopened.close()


class TestOptimizerAndHydration:
    """UCB1 optimisation, Q-learning adaptation, hydration, and erasure contracts."""

    def test_all_goals_openapi_enum_and_legacy_user_id_ignored(self) -> None:
        """All five goals succeed, OpenAPI lists the exact enum, and legacy user_id is ignored."""
        schema_app = FastAPI()
        schema_app.include_router(intel.router)
        schema = schema_app.openapi()["components"]["schemas"]
        assert set(schema["OptimizeRequest"]["properties"]["goal"]["enum"]) == set(_GOALS)
        assert set(schema["OutcomeRequest"]["properties"]["goal"]["enum"]) == set(_GOALS)

        client = _as("opt-alice")
        for goal in _GOALS:
            response = client.post(
                f"{_BASE}/optimize",
                json={"user_id": "ignored-other", "goal": goal},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["confidence"] is None
            assert body["observed_sessions"] == 0
            assert isinstance(body["params"], dict)
        assert intel._lazy_optimizer().get_profile("opt-alice").session_count == 0
        assert "ignored-other" not in intel._lazy_optimizer()._profiles

    def test_hydration_replays_session_and_direct_rewards_and_evicts_deleted_session_row(
        self,
    ) -> None:
        """Hydration tracks session_evs provenance, skips repeat replay, and evicts revoked rows."""
        user = "hydrate-alice"
        alice = _as(user)
        with Session(get_engine()) as db:
            store = OptimizerOutcomeStore(db)
            evs_row = store.append(
                user,
                "maximize_entrainment",
                {"beat_frequency": 10.0, "modulation_depth": 0.7},
                0.85,
                source="session_evs",
            )
            store.append(
                user,
                "maximize_entrainment",
                {"beat_frequency": 12.0, "modulation_depth": 0.6},
                0.70,
                source="direct",
            )

        first = alice.post(f"{_BASE}/optimize", json={"goal": "maximize_entrainment"})
        assert first.status_code == 200
        assert first.json()["observed_sessions"] == 2
        assert intel._session_rewards[user] == evs_row

        # Repeat call sees the linked row still present and hits the already-hydrated fast path.
        second = alice.post(f"{_BASE}/optimize", json={"goal": "maximize_entrainment"})
        assert second.status_code == 200
        assert second.json()["observed_sessions"] == 2

        # Removing the durable session_evs row triggers eviction and replays only the direct row.
        with Session(get_engine()) as db:
            db.query(GenericStore).filter_by(
                engine="intelligence_optimizer",
                entity_type="outcome",
                entity_id=evs_row,
                user_id=user,
            ).delete()
            db.commit()

        after_revoke = alice.post(f"{_BASE}/optimize", json={"goal": "maximize_entrainment"})
        assert after_revoke.status_code == 200
        assert after_revoke.json()["observed_sessions"] == 1
        assert user not in intel._session_rewards

    def test_adapt_covers_no_policy_learned_and_exploration_with_consent(self) -> None:
        """Q-table adaptation covers missing consent, no policy, greedy learned, and exploration."""
        owner = _as("adapt-owner")
        other = _as("adapt-other")
        transition = {
            "goal": "deep_state",
            "params": {"beat_frequency": 4.0, "volume": 0.6},
            "reward": 0.9,
            "biometric_state": [0.5, 0.5, 0.5, 0.5],
            "next_biometric_state": [0.6, 0.6, 0.6, 0.6],
        }
        # Reward-only outcomes do not need biometric consent, but state transitions do.
        reward_only = {"goal": "deep_state", "params": {"volume": 0.6}, "reward": 0.8}
        assert owner.post(f"{_BASE}/optimize/outcome", json=reward_only).status_code == 200
        assert owner.post(f"{_BASE}/optimize/outcome", json=transition).status_code == 403

        _grant("adapt-owner")
        _grant("adapt-other")
        state = {"biometric_state": [0.5, 0.5, 0.5, 0.5]}
        assert owner.post(f"{_BASE}/optimize/adapt", json=state).json() == {
            "action": None,
            "basis": "no_learned_policy",
        }
        assert owner.post(f"{_BASE}/optimize/outcome", json=transition).status_code == 200

        random.seed(2)  # >= 0.2 -> greedy learned policy
        assert owner.post(f"{_BASE}/optimize/adapt", json=state).json() == {
            "action": {"beat_frequency": 4.0, "volume": 0.6},
            "basis": "learned",
        }
        random.seed(1)  # < 0.2 -> exploration branch
        explored = owner.post(f"{_BASE}/optimize/adapt", json=state).json()
        assert explored["basis"] == "exploration"
        assert isinstance(explored["action"], dict)
        assert other.post(f"{_BASE}/optimize/adapt", json=state).json() == {
            "action": None,
            "basis": "no_learned_policy",
        }

    def test_forgetting_and_erasure_helpers_cover_cold_and_warm_paths(self) -> None:
        """Biometric forgetting, session eviction, and erasure handle cold and warm state."""
        with Session(get_engine()) as db:
            assert intel.forget_biometric_state("cold-user", db) == 0
        assert intel.forget_session_optimizer("cold-user") == 0
        intel._hydrated.add(("other-user", "deep_state"))
        intel._hydrated.add(("cold-user", "deep_state"))
        assert intel.erase_user_data("cold-user") == 1
        assert ("other-user", "deep_state") in intel._hydrated

        _grant("warm-user")
        warm = _as("warm-user")
        assert (
            warm.post(
                f"{_BASE}/optimize/outcome",
                json={
                    "goal": "deep_state",
                    "params": {"beat_frequency": 6.0},
                    "reward": 0.75,
                    "biometric_state": [0.4, 0.5, 0.6, 0.7],
                    "next_biometric_state": [0.5, 0.6, 0.7, 0.8],
                },
            ).status_code
            == 200
        )
        assert warm.post(f"{_BASE}/monitor/start").status_code == 200
        with Session(get_engine()) as db:
            assert intel.forget_biometric_state("warm-user", db) == 2
        intel._session_rewards["warm-user"] = "row-linked"
        assert intel.forget_session_optimizer("warm-user") >= 1
        assert "warm-user" not in intel._session_rewards
        assert ("other-user", "deep_state") in intel._hydrated


class TestEffectivenessAndMonitor:
    """Effectiveness scoring validation and full continuous-monitor lifecycle."""

    def test_effectiveness_scores_known_fields_and_rejects_bad_values(self) -> None:
        """Valid inputs ignore unknown keys and score; invalid values answer HTTP 400."""
        _grant("eff-user")
        client = _as("eff-user")
        ok = client.post(
            f"{_BASE}/effectiveness",
            json={
                "baseline": {"hrv_rmssd": 35.0, "ignored_key": "x"},
                "measurements": {
                    "hrv_rmssd_avg": 50.0,
                    "pause_count": 2.0,
                    "completion_pct": 1,
                },
                "goal": "relaxation",
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert {"total", "level", "metrics", "recommendations"} <= set(body)
        assert isinstance(body["metrics"], dict)

        for payload, expected in (
            (
                {"baseline": {"hrv_rmssd": True}, "measurements": {}},
                "baseline['hrv_rmssd'] must be a finite number",
            ),
            (
                {"baseline": {}, "measurements": {"completion_pct": "full"}},
                "measurements['completion_pct'] must be a finite number",
            ),
            (
                {"baseline": {"hrv_rmssd": float("nan")}, "measurements": {}},
                "baseline['hrv_rmssd'] must be a finite number",
            ),
            (
                {"baseline": {}, "measurements": {"pause_count": 1.5}},
                "measurements['pause_count'] must be a whole number",
            ),
        ):
            response = client.post(
                f"{_BASE}/effectiveness",
                content=json.dumps(payload, allow_nan=True).encode(),
                headers={"Content-Type": "application/json"},
            )
            assert response.status_code == 400
            assert response.json()["detail"] == expected

    def test_monitor_full_lifecycle_alerts_trends_state_and_stop(self) -> None:
        """Start, sample six readings with a threshold breach, read trends/state, and stop."""
        _grant("mon-user")
        client = _as("mon-user")
        started = client.post(f"{_BASE}/monitor/start")
        assert started.status_code == 200
        sid = started.json()["session_id"]

        triggered_alerts: list[dict[str, object]] = []
        for idx in range(6):
            sample = client.post(
                f"{_BASE}/monitor/sample",
                json={
                    "session_id": sid,
                    "heart_rate": 125.0 + idx,
                    "hrv_sdnn": 40.0 + idx * 3.0,
                    "hrv_rmssd": 38.0 + idx * 2.0,
                    "stress_level": 35.0,
                    "coherence": 0.7,
                    "source": "polar_h10",
                },
            )
            assert sample.status_code == 200
            triggered_alerts.extend(sample.json()["alerts"])
        assert triggered_alerts

        trends = client.get(f"{_BASE}/monitor/trends/{sid}")
        assert trends.status_code == 200
        assert trends.json()["trends"]

        state = client.get(f"{_BASE}/monitor/state/{sid}")
        assert state.status_code == 200
        assert state.json()["sample_count"] == 6

        stopped = client.post(f"{_BASE}/monitor/stop/{sid}")
        assert stopped.status_code == 200
        assert stopped.json()["total_samples"] == 6


class TestValidationAndAuthContracts:
    """Strict 422 request validation matrix and 401 anonymous rejection."""

    @pytest.mark.parametrize(
        ("path", "payload"),
        [
            ("/optimize", {"goal": "unknown_goal"}),
            ("/optimize/outcome", {"goal": "unknown_goal", "params": {}, "reward": 0.5}),
            ("/optimize/outcome", {"params": {"beat_hz": "10"}, "reward": 0.5}),
            ("/optimize/outcome", {"params": {"beat_hz": True}, "reward": 0.5}),
            ("/optimize/outcome", {"params": {"beat_hz": float("nan")}, "reward": 0.5}),
            ("/optimize/outcome", {"params": {"   ": 1.0}, "reward": 0.5}),
            ("/optimize/outcome", {"params": {}, "reward": -0.1}),
            ("/optimize/outcome", {"params": {}, "reward": True}),
            (
                "/optimize/outcome",
                {"params": {}, "reward": 0.5, "biometric_state": [], "next_biometric_state": []},
            ),
            (
                "/optimize/outcome",
                {"params": {}, "reward": 0.5, "biometric_state": [0.5, 0.5]},
            ),
            (
                "/optimize/outcome",
                {"params": {}, "reward": 0.5, "next_biometric_state": [0.6, 0.6]},
            ),
            ("/optimize/adapt", {"biometric_state": []}),
            ("/optimize/adapt", {"biometric_state": [True, 0.5]}),
            ("/optimize/adapt", {"biometric_state": ["0.5"]}),
            ("/optimize/adapt", {"biometric_state": [0.5, float("inf")]}),
            ("/monitor/sample", {"session_id": "   ", "heart_rate": 65.0}),
            ("/monitor/sample", {"session_id": "mon_1", "source": "  ", "heart_rate": 65.0}),
            ("/monitor/sample", {"session_id": "mon_1", "heart_rate": -1.0}),
            ("/monitor/sample", {"session_id": "mon_1", "heart_rate": True}),
            ("/monitor/sample", {"session_id": "mon_1", "heart_rate": "68.0"}),
            ("/monitor/sample", {"session_id": "mon_1", "heart_rate": float("nan")}),
            ("/monitor/sample", {"session_id": "mon_1", "coherence": -0.1}),
        ],
    )
    def test_invalid_payloads_return_422(self, path: str, payload: dict[str, object]) -> None:
        """Malformed goals, scalars, blank IDs, or unpaired biometric states return 422."""
        _grant("val-user")
        client = _as("val-user")
        assert _post_raw(client, f"{_BASE}{path}", payload) == 422

    def test_surface_requires_authentication(self) -> None:
        """Anonymous callers are rejected with 401 across intelligence routes."""
        anon = TestClient(_APP)
        assert anon.get(f"{_BASE}/recommend").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/effectiveness", json={"baseline": {}, "measurements": {}}
            ).status_code
            == 401
        )
