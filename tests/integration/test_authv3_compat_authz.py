# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth v3 Compat Authorisation Tests
"""Two-token authorisation tests for the /api/v3/auth/* compat surface.

These reproduce the token-minting-oracle / impersonation defect and prove
its closure: because the global ``AuthMiddleware`` trusts any access token
signed with the shared secret, ``/login`` must never mint a token whose
subject is the caller-chosen username. Each shim account is instead given a
random, namespaced subject (``authv3compat:<uuid>``) resolved back through
``_subject_index`` — so a v3 token can never authenticate as a real platform
user id, and a real platform token can never read a same-named shim account.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.authv3compat as auth_module
from fluctara.api.v1.authv3compat import _SUBJECT_PREFIX
from fluctara.platform.auth import create_token, verify_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct identities against the surface.
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    auth_module._users.clear()
    auth_module._username_index.clear()
    auth_module._email_index.clear()
    auth_module._refresh_tokens.clear()
    auth_module._subject_index.clear()


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


# Mallory reaches the (non-exempt) register/login routes with her own token.
MALLORY = _auth("mallory")


def _register(
    client: TestClient,
    headers: dict[str, str],
    username: str,
    *,
    email: str | None = None,
    password: str = "secret123",
) -> None:
    r = client.post(
        "/api/v3/auth/register",
        json={
            "username": username,
            "email": email or f"{username}@x.test",
            "password": password,
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text


def _login(
    client: TestClient,
    headers: dict[str, str],
    username: str,
    *,
    password: str = "secret123",
) -> tuple[str, str]:
    r = client.post(
        "/api/v3/auth/login",
        json={"username": username, "password": password},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    return body["access_token"], body["refresh_token"]


def _subject_of(access: str) -> str:
    decoded = verify_token(access, _AUTH_SECRET, expected_type="access")
    assert decoded is not None
    return str(decoded["user_id"])


class TestNoTokenMintingOracle:
    def test_login_subject_is_namespaced_not_caller_choice(self, client: TestClient) -> None:
        # Mallory registers an account under a subject she does not own and
        # tries to mint a platform token aimed at it.
        _register(client, MALLORY, "enterprise-admin-007")
        access, _ = _login(client, MALLORY, "enterprise-admin-007")
        subject = _subject_of(access)
        # The minted token can never carry the attacker-chosen id.
        assert subject != "enterprise-admin-007"
        assert subject.startswith(_SUBJECT_PREFIX)

    def test_distinct_accounts_get_distinct_subjects(self, client: TestClient) -> None:
        _register(client, MALLORY, "acct-one")
        _register(client, MALLORY, "acct-two")
        sub_one = _subject_of(_login(client, MALLORY, "acct-one")[0])
        sub_two = _subject_of(_login(client, MALLORY, "acct-two")[0])
        assert sub_one != sub_two
        assert sub_one != "acct-one"
        assert sub_two != "acct-two"
        assert sub_one.startswith(_SUBJECT_PREFIX)
        assert sub_two.startswith(_SUBJECT_PREFIX)

    def test_refresh_reissues_namespaced_subject(self, client: TestClient) -> None:
        _register(client, MALLORY, "rotating-user")
        _, refresh = _login(client, MALLORY, "rotating-user")
        r = client.post(
            "/api/v3/auth/refresh",
            json={"refresh_token": refresh},
            headers=MALLORY,
        )
        assert r.status_code == 200
        subject = _subject_of(r.json()["access_token"])
        assert subject != "rotating-user"
        assert subject.startswith(_SUBJECT_PREFIX)


class TestPlatformTokenCannotReadShimAccount:
    def test_plain_named_token_does_not_resolve_to_shim_account(self, client: TestClient) -> None:
        # Alice owns a shim account (record keyed "alice").
        _register(client, MALLORY, "alice", email="alice@x.test")
        # Bob presents a real platform token whose subject is literally "alice"
        # (a real platform user id, or a forged same-name subject). It must NOT
        # read alice's shim profile — pre-fix this returned 200 with her data.
        r = client.get("/api/v3/auth/me", headers=_auth("alice"))
        assert r.status_code == 404

    def test_plain_named_token_cannot_mutate_shim_account(self, client: TestClient) -> None:
        _register(client, MALLORY, "alice", email="alice@x.test")
        as_alice = _auth("alice")
        put = client.put(
            "/api/v3/auth/me",
            json={"display_name": "hijacked"},
            headers=as_alice,
        )
        assert put.status_code == 404
        pwd = client.put(
            "/api/v3/auth/me/password",
            json={"current_password": "secret123", "new_password": "attacker99"},
            headers=as_alice,
        )
        assert pwd.status_code == 404
        # Alice's record is untouched.
        assert auth_module._users["alice"]["display_name"] == "alice"

    def test_plain_named_token_gets_guest_usage_not_target_tier(self, client: TestClient) -> None:
        _register(client, MALLORY, "pro-user")
        auth_module._users["pro-user"]["tier"] = "pro"
        # A plain token subject "pro-user" must fall back to guest defaults,
        # never read the pro account's unlimited quota.
        body = client.get("/api/v3/auth/session-usage", headers=_auth("pro-user")).json()
        assert body["tier"] == "free"
        assert body["limit"] == 5


class TestOwnTokenStillRoundTrips:
    def test_v3_access_token_resolves_to_own_account(self, client: TestClient) -> None:
        _register(client, MALLORY, "carol")
        access, _ = _login(client, MALLORY, "carol")
        me = client.get("/api/v3/auth/me", headers={"Authorization": f"Bearer {access}"})
        assert me.status_code == 200
        assert me.json()["username"] == "carol"

    def test_v3_access_token_reports_own_session_usage(self, client: TestClient) -> None:
        _register(client, MALLORY, "dave")
        access, _ = _login(client, MALLORY, "dave")
        auth_module._users["dave"]["tier"] = "pro"
        body = client.get(
            "/api/v3/auth/session-usage",
            headers={"Authorization": f"Bearer {access}"},
        ).json()
        assert body["tier"] == "pro"
        assert body["limit"] == "unlimited"
