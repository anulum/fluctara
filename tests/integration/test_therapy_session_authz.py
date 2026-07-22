# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Session Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v1/therapy/session/{session_id}/*.

A therapy session is a per-account resource — it holds a mental-health
conversation history, presenting concerns and an emotional trajectory, created
for the caller by ``/session/start``. Before the ownership fix the session-id
routes resolved the session by the path id alone, so any authenticated account
could read another account's therapy conversation (confidentiality) and inject
a message into it or end it (integrity) simply by naming the victim's session
id in the URL. These tests pin the boundary — the token subject must own the
session, and a session owned by another account is indistinguishable from a
missing one (404, no existence oracle).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_S = "/api/v1/therapy/session"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(_app)


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    # A fresh schema per test so sessions do not leak across tests.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _open_alice_session(client: TestClient) -> str:
    r = client.post(f"{_S}/start", json={"framework": "cbt"}, headers=_auth("alice"))
    assert r.status_code == 200
    sid = r.json()["id"]
    msg = client.post(
        f"{_S}/{sid}/message",
        json={"text": "I feel sad and hopeless and miserable"},
        headers=_auth("alice"),
    )
    assert msg.status_code == 200
    return cast("str", sid)


class TestSessionReadConfinement:
    def test_foreign_read_is_404_not_the_victim_session(self, app_client: TestClient) -> None:
        sid = _open_alice_session(app_client)
        # alice reads her own session — the conversation is there.
        mine = app_client.get(f"{_S}/{sid}", headers=_auth("alice"))
        assert mine.status_code == 200
        assert mine.json()["user_id"] == "alice"
        assert len(mine.json()["messages"]) >= 1

        # bob names alice's session id — indistinguishable from a missing one.
        bob = app_client.get(f"{_S}/{sid}", headers=_auth("bob"))
        assert bob.status_code == 404

    def test_foreign_read_indistinguishable_from_missing(self, app_client: TestClient) -> None:
        sid = _open_alice_session(app_client)
        via_victim = app_client.get(f"{_S}/{sid}", headers=_auth("bob"))
        via_missing = app_client.get(f"{_S}/nonexistent999", headers=_auth("bob"))
        assert via_victim.status_code == via_missing.status_code == 404
        assert via_victim.json() == via_missing.json()


class TestSessionMessageConfinement:
    def test_foreign_message_is_rejected_and_leaves_victim_untouched(
        self, app_client: TestClient
    ) -> None:
        sid = _open_alice_session(app_client)
        before = app_client.get(f"{_S}/{sid}", headers=_auth("alice"))
        before_count = len(before.json()["messages"])

        inject = app_client.post(
            f"{_S}/{sid}/message",
            json={"text": "injected by bob"},
            headers=_auth("bob"),
        )
        assert inject.status_code == 404

        after = app_client.get(f"{_S}/{sid}", headers=_auth("alice"))
        assert len(after.json()["messages"]) == before_count


class TestSessionEndConfinement:
    def test_foreign_end_is_rejected_and_victim_stays_open(self, app_client: TestClient) -> None:
        sid = _open_alice_session(app_client)
        end = app_client.post(f"{_S}/{sid}/end", headers=_auth("bob"))
        assert end.status_code == 404

        # alice's session is still open — bob could not close it.
        after = app_client.get(f"{_S}/{sid}", headers=_auth("alice"))
        assert after.status_code == 200
        assert after.json()["ended_at"] is None


class TestOwnerCanUseOwnSession:
    def test_owner_reads_messages_and_ends_own_session(self, app_client: TestClient) -> None:
        sid = _open_alice_session(app_client)
        read = app_client.get(f"{_S}/{sid}", headers=_auth("alice"))
        assert read.status_code == 200
        follow_up = app_client.post(
            f"{_S}/{sid}/message",
            json={"text": "I am doing a little better"},
            headers=_auth("alice"),
        )
        assert follow_up.status_code == 200
        ended = app_client.post(f"{_S}/{sid}/end", headers=_auth("alice"))
        assert ended.status_code == 200
        assert ended.json()["ended_at"] is not None


class TestUnauthenticated:
    def test_session_routes_require_a_token(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_S}/whatever").status_code == 401
        assert app_client.post(f"{_S}/whatever/message", json={"text": "x"}).status_code == 401
        assert app_client.post(f"{_S}/whatever/end").status_code == 401
