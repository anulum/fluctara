# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ANS Authorisation
"""Cross-account authorisation tests for the ANS session surface.

An ANS session records a person's live autonomic state — their HRV
metrics (LF/HF power, RMSSD, coherence, heart rate) captured during a
protocol run — so it is private to the authenticated user who started
it. These tests prove, with two real bearer tokens, that a session
started by one user cannot be read, updated, advanced or ended by
another, that a foreign session is refused byte-identically to a
missing one (no existence oracle), and that the stateless catalogue /
recommendation / breath-pattern / classifier surfaces stay shared.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.ans as ans_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_ALICE_METRICS = {
    "lf_power": 0.7,
    "hf_power": 0.2,
    "lf_hf_ratio": 3.5,
    "rmssd": 15.0,
    "coherence": 0.4,
    "heart_rate": 92.0,
    "respiratory_rate": 14.0,
}
_BOB_METRICS = {
    "lf_power": 0.1,
    "hf_power": 0.9,
    "lf_hf_ratio": 0.1,
    "rmssd": 80.0,
    "coherence": 0.99,
    "heart_rate": 55.0,
    "respiratory_rate": 6.0,
}


@pytest.fixture(autouse=True)
def _reset_sessions() -> Iterator[None]:
    """The session store is a module-level dict; keep each test hermetic."""
    ans_module._SESSIONS.clear()
    yield
    ans_module._SESSIONS.clear()


def _client(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _start(client: TestClient, protocol_type: str = "balanced") -> str:
    started = client.post("/api/v1/ans/session/start", json={"protocol_type": protocol_type})
    assert started.status_code == 200
    return cast("str", started.json()["session_id"])


def test_start_binds_owner_from_token(app: FastAPI) -> None:
    """The started session belongs to the caller; nobody else can read it."""
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _start(alice)

    own = alice.get(f"/api/v1/ans/session/{sid}/status")
    assert own.status_code == 200
    assert own.json()["session_id"] == sid

    assert bob.get(f"/api/v1/ans/session/{sid}/status").status_code == 404


def test_foreign_status_is_missing_byte_parity(app: FastAPI) -> None:
    """A foreign session id is indistinguishable from a missing one."""
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _start(alice)

    foreign = bob.get(f"/api/v1/ans/session/{sid}/status")
    missing = bob.get("/api/v1/ans/session/ans_absent00000/status")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content
    assert foreign.json() == missing.json() == {"detail": "Session not found"}


def test_foreign_update_rejected_record_untouched(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """bob cannot forge metrics into alice's session; her record is unchanged."""
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _start(alice)
    grant_biometrics("alice")
    updated = alice.post(
        "/api/v1/ans/session/update",
        json={"session_id": sid, "metrics": _ALICE_METRICS, "elapsed_seconds": 60.0},
    )

    assert updated.status_code == 200
    payload = {"session_id": sid, "metrics": _BOB_METRICS, "elapsed_seconds": 9999.0}
    refused = bob.post("/api/v1/ans/session/update", json=payload)
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"

    grant_biometrics("bob")
    forged = bob.post(
        "/api/v1/ans/session/update",
        json=payload,
    )
    assert forged.status_code == 404
    assert forged.json() == {"detail": "Session not found"}

    after = alice.get(f"/api/v1/ans/session/{sid}/status").json()
    assert after["elapsed_seconds"] == 60.0
    assert after["latest_metrics"]["heart_rate"] == 92.0


def test_foreign_advance_rejected_phase_unchanged(app: FastAPI) -> None:
    """bob cannot advance alice's phase; the owner still can."""
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _start(alice)

    assert bob.post(f"/api/v1/ans/session/{sid}/advance").status_code == 404
    assert alice.get(f"/api/v1/ans/session/{sid}/status").json()["current_phase_index"] == 0

    advanced = alice.post(f"/api/v1/ans/session/{sid}/advance")
    assert advanced.status_code == 200
    assert advanced.json()["current_phase_index"] == 1


def test_foreign_end_rejected_session_still_active(app: FastAPI) -> None:
    """bob cannot end alice's session; it stays active until she ends it."""
    alice = _client(app, "alice")
    bob = _client(app, "bob")
    sid = _start(alice)

    assert bob.post(f"/api/v1/ans/session/{sid}/end").status_code == 404
    assert alice.get(f"/api/v1/ans/session/{sid}/status").json()["status"] == "active"

    ended = alice.post(f"/api/v1/ans/session/{sid}/end")
    assert ended.status_code == 200
    assert ended.json()["status"] == "completed"


def test_owner_advances_through_completion(app: FastAPI) -> None:
    """The owner can advance a session all the way to completion."""
    alice = _client(app, "alice")
    sid = _start(alice, protocol_type="balanced")

    total = alice.get(f"/api/v1/ans/session/{sid}/status").json()["total_phases"]
    final = None
    for _ in range(total):
        final = alice.post(f"/api/v1/ans/session/{sid}/advance")
        assert final.status_code == 200
    assert final is not None
    assert final.json()["status"] == "completed"
    assert final.json()["current_phase"] is None


def test_unauthenticated_scoped_routes_reject(app: FastAPI) -> None:
    """Every session route requires a token; none is silently open."""
    anon = TestClient(app)
    start = anon.post("/api/v1/ans/session/start", json={"protocol_type": "balanced"})
    assert start.status_code == 401
    assert anon.get("/api/v1/ans/session/anyid/status").status_code == 401
    assert anon.post("/api/v1/ans/session/anyid/advance").status_code == 401
    assert anon.post("/api/v1/ans/session/anyid/end").status_code == 401
    assert (
        anon.post(
            "/api/v1/ans/session/update",
            json={"session_id": "anyid", "metrics": _ALICE_METRICS, "elapsed_seconds": 0.0},
        ).status_code
        == 401
    )


def test_shared_surfaces_stay_open_to_any_user(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """Only classification of readings requires a grant among these requests."""
    bob = _client(app, "bob")
    assert bob.get("/api/v1/ans/protocols").status_code == 200
    assert bob.get("/api/v1/ans/protocols/balanced").status_code == 200
    assert bob.post("/api/v1/ans/recommend", json={"goal": "calm"}).status_code == 200
    assert bob.get("/api/v1/ans/breath-patterns").status_code == 200
    grant_biometrics("bob")
    classified = bob.post(
        "/api/v1/ans/classify", json={"lf_hf_ratio": 1.2, "rmssd": 40, "heart_rate": 70}
    )
    assert classified.status_code == 200
