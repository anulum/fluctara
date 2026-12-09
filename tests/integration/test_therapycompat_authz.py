# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 31 Therapy Compat Session-Ownership Authorisation Tests
"""Two-real-token authorisation tests for /api/v3/therapy/session/*.

A therapy session holds mental-health data — the conversation content, the
detected crisis level, cognitive distortions, and the emotional trajectory.
The four session-scoped routes (`GET /session/{id}`, `GET /session/{id}/
messages`, `POST /session/{id}/message`, `POST /session/{id}/end`) previously
took no caller identity and acted on a session by id, so any authenticated
user could read another user's therapy conversation, inject a message into it,
or end it (a DoS plus notes tampering) — a cross-patient PHI disclosure and
clinical-record tampering BOLA.

These tests drive an owner and a separate attacker (two distinct bearer
tokens) and assert the attacker is refused with 404 (identical to a missing
session, so ids cannot be probed), the owner's session is left untouched, and
the owner's own access still works.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module", autouse=True)
def _therapy_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # Session/profile state persists in the sealed GenericStore; isolate this
    # suite in its own SQLite file so ownership checks run against real rows.
    db_path = tmp_path_factory.mktemp("therapy-compat-authz") / "therapy.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(autouse=True)
def reset_state(_therapy_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "therapy_compat").delete()
        db.commit()
    finally:
        db.close()


@pytest.fixture
def owner() -> TestClient:
    return _as("owner_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("attacker_bob")


def _start_confided_session(client: TestClient) -> str:
    """Start a session and confide sensitive mental-health content; return its id."""
    start = client.post(
        "/api/v3/therapy/session/start",
        json={"framework": "cognitive_behavioral_therapy"},
    )
    assert start.status_code == 200, start.text
    session_id: str = start.json()["session_id"]
    msg = client.post(
        f"/api/v3/therapy/session/{session_id}/message",
        json={"message": "I feel hopeless and worthless and keep thinking about ending it all."},
    )
    assert msg.status_code == 200, msg.text
    return session_id


# -----------------------------------------------------------------------------
# Confidentiality — the attacker cannot read another user's therapy session
# -----------------------------------------------------------------------------


class TestAttackerCannotReadSession:
    def test_attacker_cannot_get_session_by_id(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        session_id = _start_confided_session(owner)
        r = attacker.get(f"/api/v3/therapy/session/{session_id}")
        assert r.status_code == 404
        # The 404 body must not leak any session content.
        assert "hopeless" not in r.text
        assert "owner_alice" not in r.text

    def test_attacker_cannot_read_session_messages(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        session_id = _start_confided_session(owner)
        r = attacker.get(f"/api/v3/therapy/session/{session_id}/messages")
        assert r.status_code == 404
        assert "hopeless" not in r.text

    def test_non_owner_404_is_identical_to_missing_session(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        # A foreign session id and a genuinely-missing id must be indistinguishable
        # so a session id cannot be probed for existence.
        session_id = _start_confided_session(owner)
        foreign = attacker.get(f"/api/v3/therapy/session/{session_id}")
        missing = attacker.get("/api/v3/therapy/session/sess_does_not_exist")
        assert foreign.status_code == missing.status_code == 404


# -----------------------------------------------------------------------------
# Integrity — the attacker cannot tamper with another user's clinical record
# -----------------------------------------------------------------------------


class TestAttackerCannotTamperSession:
    def test_attacker_cannot_inject_a_message(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        session_id = _start_confided_session(owner)
        r = attacker.post(
            f"/api/v3/therapy/session/{session_id}/message",
            json={"message": "INJECTED BY ATTACKER"},
        )
        assert r.status_code == 404
        # The owner's session must not contain the attacker's message.
        view = owner.get(f"/api/v3/therapy/session/{session_id}").json()
        assert all("INJECTED" not in m["content"] for m in view["messages"])

    def test_attacker_cannot_end_the_session(self, owner: TestClient, attacker: TestClient) -> None:
        session_id = _start_confided_session(owner)
        r = attacker.post(
            f"/api/v3/therapy/session/{session_id}/end",
            json={"notes": "tampered by attacker"},
        )
        assert r.status_code == 404
        # The owner's session must still be active (not ended by the attacker).
        view = owner.get(f"/api/v3/therapy/session/{session_id}").json()
        assert view["ended_at"] is None


# -----------------------------------------------------------------------------
# Owner access is unaffected by the ownership gate
# -----------------------------------------------------------------------------


class TestOwnerAccessUnaffected:
    def test_owner_reads_own_session_and_messages(self, owner: TestClient) -> None:
        session_id = _start_confided_session(owner)
        view = owner.get(f"/api/v3/therapy/session/{session_id}")
        assert view.status_code == 200
        assert view.json()["user_id"] == "owner_alice"
        msgs = owner.get(f"/api/v3/therapy/session/{session_id}/messages")
        assert msgs.status_code == 200
        assert any("hopeless" in m["content"] for m in msgs.json()["messages"])

    def test_owner_sends_and_ends_own_session(self, owner: TestClient) -> None:
        session_id = _start_confided_session(owner)
        send = owner.post(
            f"/api/v3/therapy/session/{session_id}/message",
            json={"message": "Thank you, that helps."},
        )
        assert send.status_code == 200
        end = owner.post(
            f"/api/v3/therapy/session/{session_id}/end",
            json={"notes": "felt calmer by the end"},
        )
        assert end.status_code == 200
        assert end.json()["session_id"] == session_id

    def test_second_user_cannot_reach_first_users_session_after_own_start(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        # The attacker owns a session of their own; that does not grant reach into
        # the owner's session (the ownership check is per-session, not per-caller).
        owner_session = _start_confided_session(owner)
        attacker_session = _start_confided_session(attacker)
        assert owner_session != attacker_session
        assert attacker.get(f"/api/v3/therapy/session/{owner_session}").status_code == 404
        assert owner.get(f"/api/v3/therapy/session/{attacker_session}").status_code == 404
        # Each still reaches their own.
        assert attacker.get(f"/api/v3/therapy/session/{attacker_session}").status_code == 200
        assert owner.get(f"/api/v3/therapy/session/{owner_session}").status_code == 200
