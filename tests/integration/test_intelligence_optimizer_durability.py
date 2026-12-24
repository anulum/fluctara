# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optimiser durability tests
"""The protocol-optimisation bandit persists outcomes and survives restarts.

Without persistence the in-memory UCB1 bandit cold-starts on every process
restart. These tests record outcomes through the API, simulate a restart by
discarding the in-memory singleton + hydration set, and assert the bandit
replays its history from the database — and that a live outcome is counted
exactly once (no double-count from hydration).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.intelligence as intel
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET


@pytest.fixture()
def client(app: FastAPI, tmp_path: Path) -> Iterator[TestClient]:
    init_db(sqlite_url_for_path(tmp_path / "durability.sqlite"))
    intel._optimizer = None
    intel._hydrated.clear()
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    try:
        yield c
    finally:
        c.close()
        intel._optimizer = None
        intel._hydrated.clear()


def _record(
    client: TestClient,
    reward: float,
    goal: str = "maximize_entrainment",
    *,
    with_readings: bool = False,
    refused: bool = False,
) -> None:
    readings = (
        {
            "biometric_state": [0.5, 0.5, 0.5, 0.5],
            "next_biometric_state": [0.6, 0.6, 0.6, 0.6],
        }
        if with_readings
        else {}
    )
    r = client.post(
        "/api/v1/intelligence/optimize/outcome",
        json={
            "goal": goal,
            "params": {"beat_frequency": 12.0, "modulation_depth": 0.7},
            "reward": reward,
            **readings,
        },
    )
    if refused:
        assert r.status_code == 403
        assert r.json()["detail"]["reason"] == "missing_grant"
        return
    assert r.status_code == 200, r.text


def _restart() -> None:
    """Drop the in-memory bandit + hydration markers, as a process restart would."""
    intel._optimizer = None
    intel._hydrated.clear()


def test_bandit_retains_history_across_restart(client: TestClient) -> None:
    for reward in (0.2, 0.5, 0.8, 0.9):
        _record(client, reward)

    _restart()

    # The first optimise call after the restart must replay the four outcomes.
    assert (
        client.post(
            "/api/v1/intelligence/optimize", json={"goal": "maximize_entrainment"}
        ).status_code
        == 200
    )
    profile = intel._lazy_optimizer().get_profile("alice")
    assert profile.session_count == 4
    assert profile.best_score == pytest.approx(0.9)


def test_refused_transition_is_absent_after_restart(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Only accepted rewards reach the reloaded profile."""
    _record(client, 0.95, with_readings=True, refused=True)
    grant_biometrics("alice")
    _record(client, 0.75, with_readings=True)
    _restart()
    _record(client, 0.25)
    profile = intel._lazy_optimizer().get_profile("alice")
    assert profile.session_count == 2
    assert profile.best_score == pytest.approx(0.75)


def test_live_outcome_is_counted_once_not_double(client: TestClient) -> None:
    # Seed history, restart, then record one more live outcome and confirm the
    # total is 3 (2 replayed + 1 live), not 5 (hydration must not re-feed the
    # live record).
    _record(client, 0.4)
    _record(client, 0.6)
    _restart()
    _record(client, 0.7)
    assert intel._lazy_optimizer().get_profile("alice").session_count == 3


def test_history_is_isolated_per_user(client: TestClient) -> None:
    _record(client, 0.5)
    _record(client, 0.6)
    _restart()
    bob = TestClient(client.app)
    bob.headers["Authorization"] = f"Bearer {create_token('bob', _AUTH_SECRET)}"
    # bob has no history; optimising hydrates an empty set for him.
    assert (
        bob.post("/api/v1/intelligence/optimize", json={"goal": "maximize_entrainment"}).status_code
        == 200
    )
    assert intel._lazy_optimizer().get_profile("bob").session_count == 0
    # alice still replays her two.
    assert (
        client.post(
            "/api/v1/intelligence/optimize", json={"goal": "maximize_entrainment"}
        ).status_code
        == 200
    )
    assert intel._lazy_optimizer().get_profile("alice").session_count == 2


def test_persisted_history_distinguishes_goals(client: TestClient) -> None:
    _record(client, 0.5, goal="maximize_entrainment")
    _record(client, 0.6, goal="deep_state")
    _restart()
    assert (
        client.post(
            "/api/v1/intelligence/optimize", json={"goal": "maximize_entrainment"}
        ).status_code
        == 200
    )
    # Only the matching-goal outcome is replayed into that goal's bandit.
    assert intel._lazy_optimizer().get_profile("alice").session_count == 1
