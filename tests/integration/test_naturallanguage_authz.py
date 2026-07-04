# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Natural Language Compat Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v2/natural-language/*.

The conversation store is a process-global dict behind the global
``AuthMiddleware``. Before the owner-namespacing fix it was keyed only by the
client-chosen ``session_id``, so any authenticated account could read, enumerate
(via the shared ``default`` bucket), or delete another account's free-text
wellness conversation. These tests pin the boundary: a foreign ``session_id`` is
indistinguishable from a missing one within the caller's own namespace, the
``default`` bucket no longer co-mingles across users, and ``status`` reports only
the caller's own active conversation count.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.naturallanguagecompat as nl_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_NL = "/api/v2/natural-language"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    nl_module._conversations.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _process(client: TestClient, uid: str, text: str, session_id: str) -> None:
    r = client.post(
        f"{_NL}/process",
        json={"text": text, "session_id": session_id},
        headers=_auth(uid),
    )
    assert r.status_code == 200


class TestConversationReadConfinement:
    def test_foreign_cannot_read_another_users_session(self, app_client: TestClient) -> None:
        _process(app_client, "alice", "I feel very stressed and cannot sleep", "alice-secret")
        r = app_client.get(f"{_NL}/conversation/alice-secret", headers=_auth("mallory"))
        assert r.status_code == 200
        # Foreign session id is indistinguishable from a missing one.
        assert r.json() == {"session_id": "alice-secret", "message_count": 0, "messages": []}

    def test_default_bucket_does_not_co_mingle(self, app_client: TestClient) -> None:
        _process(app_client, "alice", "sleep problems keep me up", "default")
        _process(app_client, "bob", "help with focus at work", "default")
        # Each owner sees only their own default-bucket text.
        r_alice = app_client.get(f"{_NL}/conversation/default", headers=_auth("alice"))
        alice_texts = [m["text"] for m in r_alice.json()["messages"] if m["role"] == "user"]
        assert alice_texts == ["sleep problems keep me up"]
        r_mallory = app_client.get(f"{_NL}/conversation/default", headers=_auth("mallory"))
        assert r_mallory.json()["message_count"] == 0


class TestConversationDeleteConfinement:
    def test_foreign_delete_is_a_no_op_and_leaves_owner_intact(
        self, app_client: TestClient
    ) -> None:
        _process(app_client, "alice", "start a relaxation session", "alice-secret")
        r = app_client.delete(f"{_NL}/conversation/alice-secret", headers=_auth("mallory"))
        assert r.json() == {
            "session_id": "alice-secret",
            "cleared": False,
            "messages_removed": 0,
        }
        # Alice's conversation survives the cross-user delete attempt (1 user + 1 assistant).
        r_alice = app_client.get(f"{_NL}/conversation/alice-secret", headers=_auth("alice"))
        assert r_alice.json()["message_count"] == 2


class TestOwnerLifecycle:
    def test_owner_writes_reads_and_deletes_own_conversation(self, app_client: TestClient) -> None:
        _process(app_client, "alice", "start a focus session", "work")
        r = app_client.get(f"{_NL}/conversation/work", headers=_auth("alice"))
        assert r.json()["message_count"] == 2
        r = app_client.delete(f"{_NL}/conversation/work", headers=_auth("alice"))
        assert r.json() == {"session_id": "work", "cleared": True, "messages_removed": 2}
        r = app_client.get(f"{_NL}/conversation/work", headers=_auth("alice"))
        assert r.json()["message_count"] == 0


class TestStatusScoping:
    def test_status_counts_only_the_callers_own_conversations(self, app_client: TestClient) -> None:
        _process(app_client, "alice", "start", "s1")
        _process(app_client, "alice", "focus", "s2")
        _process(app_client, "bob", "sleep", "s1")
        assert (
            app_client.get(f"{_NL}/status", headers=_auth("alice")).json()["active_conversations"]
            == 2
        )
        assert (
            app_client.get(f"{_NL}/status", headers=_auth("bob")).json()["active_conversations"]
            == 1
        )
        assert (
            app_client.get(f"{_NL}/status", headers=_auth("mallory")).json()["active_conversations"]
            == 0
        )


class TestUnauthenticated:
    def test_process_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_NL}/process", json={"text": "hello", "session_id": "s1"})
        assert r.status_code == 401

    def test_conversation_read_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.get(f"{_NL}/conversation/s1")
        assert r.status_code == 401
