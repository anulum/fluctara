# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session completion → intelligence feed tests
"""Completing a session flows its outcome into the Layer-2 intelligence engines.

These exercise the closed loop end to end: an authenticated user creates a
session, streams telemetry, and PATCHes a final score — which must feed the
recommender's tracker, the optimiser bandit and the ARSIS predictor exactly once,
attribute everything to the caller, and reject cross-user writes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.intelligence as intel
import fluctara.api.v1.sessions as sessions_module
import fluctara.intelligence.arsis as arsis
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.intelligence.session_feed import band_to_goal
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def session_server() -> Iterator[TestClient]:
    """Run the real server lifecycle before exercising session completion behavior."""
    with TestClient(create_app()) as server:
        yield server


@pytest.fixture()
def client(
    session_server: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Keep every case's durable session and intelligence stores isolated."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    previous_tracker = intel._tracker
    previous_store = sessions_module._store
    previous_service = arsis._service
    previous_optimizer = intel._optimizer
    previous_hydrated = intel._hydrated.copy()
    intel._optimizer = None
    intel._tracker = None
    intel._hydrated.clear()
    arsis._service = None
    sessions_module._store = None
    c = session_server
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    try:
        yield c
    finally:
        if sessions_module._store is not None:
            sessions_module._store.close()
        if intel._tracker is not None:
            intel._tracker.close()
        arsis.reset_arsis_service()
        sessions_module._store = previous_store
        intel._tracker = previous_tracker
        arsis._service = previous_service
        intel._optimizer = previous_optimizer
        intel._hydrated.clear()
        intel._hydrated.update(previous_hydrated)


def _complete_session(client: TestClient, *, target_hz: float = 10.0, evs: float = 82.0) -> str:
    sid = client.post("/api/v1/sessions", json={"protocol_id": "alpha_10hz"}).json()["id"]
    recording = client.post(
        f"/api/v1/sessions/{sid}/recording",
        json={
            "samples": [
                {"t_s": 1.0, "target_hz": target_hz, "intensity": 0.6, "eeg_alpha": 0.5},
                {"t_s": 2.0, "target_hz": target_hz, "intensity": 0.6, "eeg_alpha": 0.55},
            ]
        },
    )
    assert recording.status_code == 200
    assert recording.json() == {"session_id": sid, "samples_added": 2}
    r = client.patch(
        f"/api/v1/sessions/{sid}",
        json={"duration_s": 600, "evs_avg": evs, "evs_grade": "B", "evs_peak": 90.0},
    )
    assert r.status_code == 200
    return cast("str", sid)


def test_completion_feeds_all_three_engines(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("alice")
    sid = _complete_session(client)
    assert client.get(f"/api/v1/sessions/{sid}").json()["state"]["intelligence_fed"] is True

    # Recommender's tracker received the real outcome.
    assert len(intel._lazy_tracker().list_recent(10)) == 1
    # Optimiser bandit recorded a reward at the delivered parameters.
    assert intel._lazy_optimizer().get_profile("alice").session_count == 1
    # ARSIS got the real effectiveness under the 10 Hz (alpha) band goal.
    stats = arsis.get_arsis_service().get_user_stats("alice")
    assert stats["score_summaries"]["session_evs"] == {"samples": 1, "mean": 0.82}
    assert stats["score_summaries"]["user_rating"]["samples"] == 0
    assert stats["average_effectiveness"] is None


def test_completion_is_idempotent(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("alice")
    sid = _complete_session(client)
    # A second PATCH carrying a score must not feed the engines again.
    replay = client.patch(f"/api/v1/sessions/{sid}", json={"evs_avg": 82.0})
    assert replay.status_code == 200
    stats = arsis.get_arsis_service().get_user_stats("alice")
    assert stats["score_summaries"]["session_evs"] == {"samples": 1, "mean": 0.82}
    assert intel._lazy_optimizer().get_profile("alice").session_count == 1
    assert len(intel._lazy_tracker().list_recent(10)) == 1


def test_session_is_attributed_to_creator(client: TestClient) -> None:
    sid = client.post("/api/v1/sessions", json={"protocol_id": "x"}).json()["id"]
    stored = sessions_module.get_store().get(sid)
    assert stored is not None
    assert stored.user_id == "alice"


def test_other_user_cannot_update_session(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    sid = client.post("/api/v1/sessions", json={"protocol_id": "x"}).json()["id"]
    bob = TestClient(client.app)
    bob.headers["Authorization"] = f"Bearer {create_token('bob', _AUTH_SECRET)}"
    grant_biometrics("bob")
    assert bob.patch(f"/api/v1/sessions/{sid}", json={"evs_avg": 50.0}).status_code == 404


def test_completion_without_recording_still_feeds_recommender(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    # No telemetry → no delivered frequency → optimiser/ARSIS skipped, but the
    # recommender's outcome tracker still records the session.
    sid = client.post("/api/v1/sessions", json={"protocol_id": "p"}).json()["id"]
    path = f"/api/v1/sessions/{sid}"
    recording = client.post(
        f"{path}/recording", json={"samples": [{"t_s": 1.0, "target_hz": 10.0, "eeg_alpha": 0.5}]}
    )
    assert recording.status_code == 403
    assert recording.json()["detail"]["reason"] == "missing_grant"
    assert client.get(f"{path}/recording").json()["sample_count"] == 0

    score = {"duration_s": 300, "evs_avg": 70.0}
    denied = client.patch(path, json=score)
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    assert not client.get(path).json()["state"].get("intelligence_fed")
    assert intel._lazy_tracker().list_recent(10) == []
    assert intel._lazy_optimizer().get_profile("alice").session_count == 0
    stats = arsis.get_arsis_service().get_user_stats("alice")
    assert stats["score_summaries"]["session_evs"]["samples"] == 0
    grant_biometrics("alice")
    assert client.patch(path, json=score).status_code == 200
    assert len(intel._lazy_tracker().list_recent(10)) == 1
    assert intel._lazy_optimizer().get_profile("alice").session_count == 0


def test_fed_outcome_is_owner_scoped_end_to_end(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    # The feed binds the outcome to the session's creator, so /insights and
    # /recommend read it back for that user only.
    grant_biometrics("alice")
    _complete_session(client)
    outcome_sid = intel._lazy_tracker().list_recent(1)[0].session_id

    owner = client.get(f"/api/v1/intelligence/insights/{outcome_sid}")
    assert owner.status_code == 200
    assert owner.json()["strengths"]

    bob = TestClient(client.app)
    bob.headers["Authorization"] = f"Bearer {create_token('bob', _AUTH_SECRET)}"
    assert bob.get(f"/api/v1/intelligence/insights/{outcome_sid}").status_code == 404
    # Bob's recommendations are the first-session default — alice's outcome does
    # not leak into them.
    assert bob.get("/api/v1/intelligence/recommend").json()["recommendations"] == [
        {"protocol_id": "instant_calm", "reason": "First session default", "confidence": 0.9}
    ]


def test_fed_outcome_persists_across_restart(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    grant_biometrics("alice")
    _complete_session(client)
    # Restart: drop the in-memory engines; hydration replays the persisted reward.
    intel._optimizer = None
    intel._hydrated.clear()
    client.post("/api/v1/intelligence/optimize", json={"goal": "maximize_entrainment"})
    assert ("alice", "maximize_entrainment") in intel._hydrated
    assert intel._lazy_optimizer().get_profile("alice").session_count == 1


def test_feed_is_noop_without_user_or_score(client: TestClient) -> None:
    from fluctara.db.engine import get_session
    from fluctara.db.sessions import SessionStore
    from fluctara.intelligence.session_feed import feed_completed_session

    assert client.get("/api/v1/intelligence/recommend").status_code == 200
    with get_session() as db:
        store = SessionStore()
        anonymous = store.create(protocol_id="anonymous", user_id=None)
        scored_anonymous = store.update(anonymous.id, evs_avg=80.0)
        assert scored_anonymous is not None
        unscored = store.create(protocol_id="unscored", user_id="noop-owner")
        feed_completed_session(db, store, scored_anonymous)
        feed_completed_session(db, store, unscored)
        store.close()
        assert arsis.get_arsis_service().get_user_stats("noop-owner")["score_summaries"] == {
            "user_rating": {"samples": 0, "mean": None},
            "session_evs": {"samples": 0, "mean": None},
            "legacy_unknown": {"samples": 0, "mean": None},
        }


@pytest.mark.parametrize(
    ("hz", "goal"),
    [(2.0, "sleep"), (6.0, "meditation"), (10.0, "relaxation"), (20.0, "focus"), (40.0, "focus")],
)
def test_band_to_goal(hz: float, goal: str) -> None:
    assert band_to_goal(hz) == goal
