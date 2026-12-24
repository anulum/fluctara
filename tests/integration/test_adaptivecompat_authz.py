# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive-Session Authorisation Tests
"""Two-token BOLA regression for the /api/v2/adaptive session routes.

The adaptive-session store keys an in-memory EEG entrainment session by a
client-chosen session_id. It must be scoped to the authenticated owner: one
user's read or mutation against another user's session_id resolves only within
the caller's own namespace, so a foreign caller can neither read the owner's
session state nor mutate it (responsiveness / stop / sample). A foreign id and a
genuinely-missing id both return 404 — there is no existence oracle. Anonymous
callers get 401.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.intelligence import adaptive_session_compat as asc
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}
_BASE = "/api/v2/adaptive"
_CREATE_BODY = {"session_id": "x", "target_frequency": 10.0, "target_band": "alpha"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _reset_service() -> Iterator[None]:
    # The routes hold a module-level singleton service; reset it so each test
    # starts from an empty session store.
    asc._service = None
    yield
    asc._service = None


def _create(
    client: TestClient, headers: dict[str, str], session_id: str, band: str = "alpha"
) -> dict[str, object]:
    r = client.post(
        f"{_BASE}/session/create",
        json={"session_id": session_id, "target_frequency": 10.0, "target_band": band},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return cast("dict[str, object]", r.json())


def _state(client: TestClient, headers: dict[str, str], session_id: str) -> Response:
    return client.get(f"{_BASE}/session/{session_id}/state", headers=headers)


class TestAdaptiveSessionOwnerScoping:
    def test_foreign_state_read_is_indistinguishable_from_missing(self, client: TestClient) -> None:
        _create(client, _ALICE, "shared-id")
        # alice reads her own session.
        assert _state(client, _ALICE, "shared-id").status_code == 200
        foreign = _state(client, _BOB, "shared-id")
        genuinely_missing = _state(client, _BOB, "bob-never-made-this")
        assert foreign.status_code == 404
        assert genuinely_missing.status_code == 404
        assert (
            foreign.json() == genuinely_missing.json() == {"detail": "Adaptive session not found."}
        )

    def test_foreign_responsiveness_mutation_does_not_touch_owner(self, client: TestClient) -> None:
        _create(client, _ALICE, "mut-id")
        before = _state(client, _ALICE, "mut-id").json()["responsiveness"]
        # bob tries to drive alice's session — refused, and her value is untouched.
        r = client.put(f"{_BASE}/session/mut-id/responsiveness", json={"level": 0.99}, headers=_BOB)
        assert r.status_code == 404
        after = _state(client, _ALICE, "mut-id").json()["responsiveness"]
        assert after == before

    def test_foreign_stop_does_not_complete_owner_session(self, client: TestClient) -> None:
        _create(client, _ALICE, "stop-id")
        assert client.post(f"{_BASE}/session/stop-id/start", headers=_ALICE).status_code == 200
        # bob cannot force-complete alice's running session.
        assert client.post(f"{_BASE}/session/stop-id/stop", headers=_BOB).status_code == 404
        assert _state(client, _ALICE, "stop-id").json()["current_state"] != "completed"

    def test_foreign_start_and_baseline_are_refused(self, client: TestClient) -> None:
        _create(client, _ALICE, "drive-id")
        # bob can neither start alice's session nor collect a baseline on it.
        assert client.post(f"{_BASE}/session/drive-id/start", headers=_BOB).status_code == 404
        assert (
            client.post(
                f"{_BASE}/session/drive-id/baseline", json={"duration_seconds": 2}, headers=_BOB
            ).status_code
            == 404
        )
        # alice's session is still fresh — never started, no baseline.
        state = _state(client, _ALICE, "drive-id").json()
        assert state["current_state"] == "not_started"
        assert state["baseline_ready"] is False

    def test_foreign_sample_does_not_advance_owner_session(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        _create(client, _ALICE, "sample-id")
        grant_biometrics("alice")
        path = f"{_BASE}/session/sample-id"
        assert client.post(path + "/start", headers=_ALICE).status_code == 200
        baseline = client.post(path + "/baseline", json={"duration_seconds": 2}, headers=_ALICE)
        assert baseline.status_code == 200
        body = {"eeg_data": {"band_powers": {"alpha": 20.0, "beta": 10.0}}}
        assert client.post(path + "/sample", json=body, headers=_ALICE).status_code == 200
        before = _state(client, _ALICE, "sample-id").json()["samples_processed"]
        assert before == 1
        refused = client.post(path + "/sample", json=body, headers=_BOB)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("bob")
        assert client.post(path + "/sample", json=body, headers=_BOB).status_code == 404
        # bob's sample against alice's id is refused (his namespace has no session).
        assert (
            client.post(f"{_BASE}/session/sample-id/sample", json={}, headers=_BOB).status_code
            == 404
        )
        after = _state(client, _ALICE, "sample-id").json()["samples_processed"]
        assert after == before

    def test_two_owners_hold_the_same_session_id_independently(self, client: TestClient) -> None:
        _create(client, _ALICE, "dup", band="alpha")
        _create(client, _BOB, "dup", band="beta")
        assert _state(client, _ALICE, "dup").json()["target_band"] == "alpha"
        assert _state(client, _BOB, "dup").json()["target_band"] == "beta"
        svc = asc.get_adaptive_session_service()
        owners = sorted(
            s.owner for s in svc.sessions.values() if s.session_id == "dup" and s.owner is not None
        )
        assert owners == ["alice", "bob"]

    def test_owner_drives_own_session_end_to_end(self, client: TestClient) -> None:
        _create(client, _ALICE, "mine")
        assert client.post(f"{_BASE}/session/mine/start", headers=_ALICE).status_code == 200
        assert (
            client.post(
                f"{_BASE}/session/mine/baseline", json={"duration_seconds": 2}, headers=_ALICE
            ).status_code
            == 200
        )
        assert (
            client.post(f"{_BASE}/session/mine/sample", json={}, headers=_ALICE).status_code == 200
        )
        state = _state(client, _ALICE, "mine").json()
        assert state["session_id"] == "mine"
        assert state["baseline_ready"] is True
        assert state["samples_processed"] == 1


class TestUnauthenticated:
    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("post", f"{_BASE}/session/create", _CREATE_BODY),
            ("post", f"{_BASE}/session/x/start", None),
            ("post", f"{_BASE}/session/x/baseline", {}),
            ("post", f"{_BASE}/session/x/sample", {}),
            ("get", f"{_BASE}/session/x/state", None),
            ("put", f"{_BASE}/session/x/responsiveness", {"level": 0.5}),
            ("post", f"{_BASE}/session/x/stop", None),
        ],
    )
    def test_anonymous_is_rejected(
        self, client: TestClient, method: str, path: str, body: object
    ) -> None:
        r = client.request(method.upper(), path, json=body)
        assert r.status_code == 401
