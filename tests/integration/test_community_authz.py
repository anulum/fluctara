# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community Route Authorisation Tests
"""Cross-user authorisation for /api/v1/community group-session transcripts.

Before this suite the read route bound no caller identity and neither the read
nor the send route checked membership: any authenticated account could read
another circle's whole chat transcript by id and inject messages into it. These
tests drive a host (alice), an outsider (bob) and a joiner (carol), each with
their own bearer token, and confirm the transcript is participant-private — the
outsider reads an empty list (exactly as if the session did not exist, no
existence oracle) and is refused 404 on send, the refused send never reaches the
transcript, and a member who joins regains full read/post access. The host
retains full use of the session.

Runs against an isolated in-memory database (a dependency override) with a table
reset between tests, so its data neither sees nor pollutes the session-scoped DB.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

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


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


_BASE = "/api/v1/community"


def _host_session(host: TestClient) -> str:
    r = host.post(
        f"{_BASE}/sessions",
        json={"host_name": "Alice", "title": "Private circle"},
    )
    assert r.status_code == 200
    return str(r.json()["session_id"])


def _post_message(client: TestClient, sid: str, name: str, content: str) -> Any:
    return client.post(
        f"{_BASE}/sessions/{sid}/messages",
        json={"user_name": name, "content": content},
    )


class TestTranscriptConfinement:
    def test_outsider_cannot_read_transcript(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        sid = _host_session(alice)
        assert _post_message(alice, sid, "Alice", "my confession").status_code == 200

        r = bob.get(f"{_BASE}/sessions/{sid}/messages")
        assert r.status_code == 200
        assert r.json()["messages"] == []

    def test_foreign_session_reads_like_missing(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        sid = _host_session(alice)
        _post_message(alice, sid, "Alice", "secret")

        # An existing session the caller has not joined and a wholly unknown id
        # are indistinguishable at the boundary: both an empty transcript.
        existing = bob.get(f"{_BASE}/sessions/{sid}/messages")
        missing = bob.get(f"{_BASE}/sessions/deadbeefdeadbeef/messages")
        assert existing.status_code == missing.status_code == 200
        assert existing.json() == missing.json() == {"messages": []}

    def test_outsider_cannot_inject_message(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        sid = _host_session(alice)
        _post_message(alice, sid, "Alice", "one")

        assert _post_message(bob, sid, "Bob", "injected").status_code == 404
        # the refused injection never reached the transcript
        r = alice.get(f"{_BASE}/sessions/{sid}/messages")
        assert [m["content"] for m in r.json()["messages"]] == ["one"]


class TestParticipantAccess:
    def test_host_reads_and_posts_own_session(self) -> None:
        alice = _as("alice")
        sid = _host_session(alice)
        assert _post_message(alice, sid, "Alice", "hello").status_code == 200
        r = alice.get(f"{_BASE}/sessions/{sid}/messages")
        assert [m["content"] for m in r.json()["messages"]] == ["hello"]
        assert alice.get(f"{_BASE}/sessions/{sid}/messages", params={"limit": 0}).status_code == 422
        assert (
            alice.get(f"{_BASE}/sessions/{sid}/messages", params={"limit": 201}).status_code == 422
        )

    def test_joiner_gains_read_and_post(self) -> None:
        alice, carol = _as("alice"), _as("carol")
        sid = _host_session(alice)
        _post_message(alice, sid, "Alice", "welcome")

        # before joining, carol sees nothing
        assert carol.get(f"{_BASE}/sessions/{sid}/messages").json()["messages"] == []
        # once joined, carol reads the transcript and may post
        assert carol.post(f"{_BASE}/sessions/{sid}/join").status_code == 200
        seen = carol.get(f"{_BASE}/sessions/{sid}/messages").json()["messages"]
        assert [m["content"] for m in seen] == ["welcome"]
        assert _post_message(carol, sid, "Carol", "hi all").status_code == 200
        # both participants now see the appended message
        final = alice.get(f"{_BASE}/sessions/{sid}/messages").json()["messages"]
        assert [m["content"] for m in final] == ["welcome", "hi all"]


class TestSessionControlBranches:
    """The host-only start/end and the missing-session join/leave error branches."""

    def test_join_and_leave_missing_session_are_404(self) -> None:
        alice = _as("alice")
        assert alice.post(f"{_BASE}/sessions/nope/join").status_code == 404
        assert alice.post(f"{_BASE}/sessions/nope/leave").status_code == 404

    def test_leave_own_session(self) -> None:
        alice, carol = _as("alice"), _as("carol")
        sid = _host_session(alice)
        assert carol.post(f"{_BASE}/sessions/{sid}/join").status_code == 200
        assert carol.post(f"{_BASE}/sessions/{sid}/leave").status_code == 200

    def test_start_and_end_require_the_host(self) -> None:
        alice, mallory = _as("alice"), _as("mallory")
        sid = _host_session(alice)
        # a non-host (and a missing session) cannot start or end -> 403
        assert mallory.post(f"{_BASE}/sessions/{sid}/start").status_code == 403
        assert mallory.post(f"{_BASE}/sessions/{sid}/end").status_code == 403
        assert alice.post(f"{_BASE}/sessions/nope/start").status_code == 403
        # the host controls the lifecycle
        assert alice.post(f"{_BASE}/sessions/{sid}/start").status_code == 200
        assert alice.post(f"{_BASE}/sessions/{sid}/end").status_code == 200


class TestUnauthenticated:
    def test_read_requires_authentication(self) -> None:
        alice = _as("alice")
        sid = _host_session(alice)
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/sessions/{sid}/messages").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/sessions/{sid}/messages",
                json={"user_name": "X", "content": "y"},
            ).status_code
            == 401
        )


def test_terminal_group_session_keeps_the_first_end_and_transcript() -> None:
    """Neither a host retry nor a participant can reopen a closed v1 conversation."""
    host, guest = _as("host"), _as("guest")
    sid = _host_session(host)
    path = f"{_BASE}/sessions/{sid}"
    assert guest.post(f"{path}/join").is_success
    assert host.post(f"{path}/start").is_success
    assert _post_message(guest, sid, "Guest", "before").is_success
    transcript = guest.get(f"{path}/messages").json()
    first = host.post(f"{path}/end").json()
    assert first["status"] == "ended"
    assert host.post(f"{path}/end").json() == first
    assert guest.post(f"{path}/end").status_code == 403
    assert host.post(f"{path}/start").status_code == 403
    assert _post_message(guest, sid, "Guest", "after").status_code == 404
    assert guest.get(f"{path}/messages").json() == transcript
    assert guest.post(f"{path}/leave").is_success
    assert guest.get(f"{path}/messages").json() == {"messages": []}
