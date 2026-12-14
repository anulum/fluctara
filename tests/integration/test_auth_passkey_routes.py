# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real WebAuthn route integration tests
"""Cryptographically valid browser-shaped passkey ceremonies over FastAPI HTTP."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

import fluctara.platform.user_store_provider as provider
from fluctara.api.v1.auth_passkeys import drain_pending_passkey_recovery_handoffs
from fluctara.config import load_config, webauthn_origin, webauthn_rp_id, webauthn_rp_name
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.account_recovery_service import PASSWORD_RESET_PURPOSE
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from tests.orm_tenant_support import OrmTenantStorage

_RP_ID = "localhost"
_ORIGIN = "http://localhost"


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _client_data(kind: str, challenge: str, *, origin: str = _ORIGIN) -> bytes:
    return json.dumps(
        {"type": kind, "challenge": challenge, "origin": origin},
        separators=(",", ":"),
    ).encode("utf-8")


def _registration_credential(
    options: dict[str, Any],
    private_key: ec.EllipticCurvePrivateKey,
    credential_id: bytes,
    *,
    origin: str = _ORIGIN,
    transports: object = None,
) -> dict[str, Any]:
    numbers = private_key.public_key().public_numbers()
    cose_key = cbor2.dumps(
        {
            1: 2,  # kty: EC2
            3: -7,  # alg: ES256
            -1: 1,  # crv: P-256
            -2: numbers.x.to_bytes(32, "big"),
            -3: numbers.y.to_bytes(32, "big"),
        }
    )
    authenticator_data = (
        hashlib.sha256(_RP_ID.encode()).digest()
        + bytes([0x45])  # UP + UV + attested credential data
        + (0).to_bytes(4, "big")
        + bytes(16)
        + len(credential_id).to_bytes(2, "big")
        + credential_id
        + cose_key
    )
    attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": authenticator_data})
    raw_id = _b64(credential_id)
    credential = {
        "id": raw_id,
        "rawId": raw_id,
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "clientExtensionResults": {},
        "response": {
            "clientDataJSON": _b64(
                _client_data("webauthn.create", options["challenge"], origin=origin)
            ),
            "attestationObject": _b64(attestation),
            "transports": ["internal"] if transports is None else transports,
        },
    }
    return credential


def _authentication_credential(
    options: dict[str, Any],
    private_key: ec.EllipticCurvePrivateKey,
    credential_id: bytes,
    *,
    sign_count: int,
    origin: str = _ORIGIN,
) -> dict[str, Any]:
    client_data = _client_data("webauthn.get", options["challenge"], origin=origin)
    authenticator_data = (
        hashlib.sha256(_RP_ID.encode()).digest()
        + bytes([0x05])  # UP + UV
        + sign_count.to_bytes(4, "big")
    )
    signature = private_key.sign(
        authenticator_data + hashlib.sha256(client_data).digest(),
        ec.ECDSA(hashes.SHA256()),
    )
    raw_id = _b64(credential_id)
    return {
        "id": raw_id,
        "rawId": raw_id,
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "clientExtensionResults": {},
        "response": {
            "clientDataJSON": _b64(client_data),
            "authenticatorData": _b64(authenticator_data),
            "signature": _b64(signature),
            "userHandle": None,
        },
    }


@pytest.fixture(autouse=True)
def _isolated_auth(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", _RP_ID)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", _ORIGIN)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_NAME", "Fluctara Test")
    provider.reset_user_store()
    reset_mail_provider(close_store=True)
    yield
    provider.reset_user_store()
    reset_mail_provider(close_store=True)


def _verified_user() -> str:
    return provider.get_user_store().create_user("alice@example.test", "Alice", "secret123").id


def _login(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.test", "password": "secret123"},
    )
    assert response.status_code == 200
    return str(response.json()["token"])


def _register_passkey(
    client: TestClient,
    token: str,
    *,
    credential_id: bytes = b"real-passkey-credential",
) -> tuple[ec.EllipticCurvePrivateKey, bytes]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert started.status_code == 200
    body = started.json()
    options = body["options"]
    assert options["rp"] == {"id": _RP_ID, "name": "Fluctara Test"}
    assert options["authenticatorSelection"]["residentKey"] == "required"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    credential = _registration_credential(options, private_key, credential_id)
    verified = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "ceremony_token": body["ceremony_token"],
            "credential": credential,
            "label": "Laptop passkey",
        },
    )
    assert verified.status_code == 201, verified.text
    assert verified.json() == {"registered": True, "credential_id": _b64(credential_id)}
    return private_key, credential_id


def test_real_registration_list_and_owner_scoped_delete() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    _, credential_id = _register_passkey(client, token)

    listed = client.get("/api/v1/auth/passkeys", headers={"Authorization": f"Bearer {token}"})
    assert listed.status_code == 200
    assert listed.json()["passkeys"] == [
        {
            "credential_id": _b64(credential_id),
            "label": "Laptop passkey",
            "device_type": "single_device",
            "backed_up": False,
            "transports": ["internal"],
            "created_at": listed.json()["passkeys"][0]["created_at"],
            "last_used_at": None,
            "aaguid": "00000000-0000-0000-0000-000000000000",
            "attestation_verified": False,
        }
    ]
    missing = client.request(
        "DELETE",
        "/api/v1/auth/passkeys/a",
        json={"password": "secret123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing.status_code == 404
    not_owned = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(b'another-account-credential')}",
        json={"password": "secret123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert not_owned.status_code == 404
    deleted = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(credential_id)}",
        json={"password": "secret123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    rotated_token = deleted.json()["token"]
    assert rotated_token
    assert (
        client.get(
            "/api/v1/auth/passkeys",
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 401
    )
    assert client.get(
        "/api/v1/auth/passkeys", headers={"Authorization": f"Bearer {rotated_token}"}
    ).json() == {"passkeys": []}


def test_password_reset_revokes_started_real_registration_ceremony(tmp_path: Path) -> None:
    """A pre-reset P-256 ceremony cannot establish durable post-reset access.

    Neither through the pre-reset session (its epoch is rotated) nor through a fresh
    post-reset one (the passkey epoch is rotated too).
    """
    user_id = _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    compromised_access = _login(client)
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {compromised_access}"},
        json={"password": "secret123"},
    )
    assert started.status_code == 200
    credential_id = b"must-not-survive-reset"
    credential = _registration_credential(
        started.json()["options"],
        ec.generate_private_key(ec.SECP256R1()),
        credential_id,
    )
    issued = provider.get_email_verification_store().issue(
        user_id=user_id,
        email="alice@example.test",
        purpose=PASSWORD_RESET_PURPOSE,
    )

    reset = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "email": "alice@example.test",
            "token": issued.raw_token,
            "password": "new-secret-456",
        },
    )
    assert reset.status_code == 200, reset.text
    ceremony = {
        "ceremony_token": started.json()["ceremony_token"],
        "credential": credential,
        "label": "Attacker credential",
    }
    # The reset rotates the session epoch: the pre-reset access token no longer authenticates.
    stale = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {compromised_access}"},
        json=ceremony,
    )
    assert stale.status_code == 401
    # It also rotates the passkey epoch: even a fresh post-reset session cannot finish the
    # ceremony started before the reset.
    fresh = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.test", "password": "new-secret-456"},
    )
    assert fresh.status_code == 200, fresh.text
    rejected = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {fresh.json()['token']}"},
        json=ceremony,
    )

    assert rejected.status_code == 400
    assert rejected.json()["detail"] == "Invalid or expired passkey ceremony"
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        credential_count = conn.execute(
            "SELECT COUNT(*) FROM passkey_credentials WHERE credential_id = ?",
            (credential_id,),
        ).fetchone()[0]
        challenge_count = conn.execute(
            "SELECT COUNT(*) FROM passkey_challenges "
            "WHERE user_id = ? AND purpose = 'registration'",
            (user_id,),
        ).fetchone()[0]
        epoch = conn.execute(
            "SELECT security_epoch FROM passkey_security_epochs WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
    assert credential_count == 0
    assert challenge_count == 0
    assert epoch == 1
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.test", "password": "new-secret-456"},
        ).status_code
        == 200
    )


def test_real_passwordless_passkey_issues_session_consumed_by_me() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key, credential_id = _register_passkey(client, token)
    client.cookies.clear()

    started = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    )
    assert started.status_code == 200
    assert started.json()["options"]["allowCredentials"] == []
    credential = _authentication_credential(
        started.json()["options"], private_key, credential_id, sign_count=1
    )
    verified = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": started.json()["ceremony_token"], "credential": credential},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == "alice@example.test"
    session_token = verified.json()["token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {session_token}"})
    assert me.status_code == 200
    assert me.json()["id"] == verified.json()["user"]["id"]


def test_password_step_requires_registered_passkey_and_accepts_valid_assertion() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    first_token = _login(client)
    private_key, credential_id = _register_passkey(client, first_token)
    client.cookies.clear()

    challenged = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.test", "password": "secret123"},
    )
    assert challenged.status_code == 200
    assert challenged.json() == {"mfa_required": True}
    started = client.post("/api/v1/auth/passkeys/authentication/options", json={})
    assert started.status_code == 200
    credential = _authentication_credential(
        started.json()["options"], private_key, credential_id, sign_count=1
    )
    completed = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": started.json()["ceremony_token"], "credential": credential},
    )
    assert completed.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200


def test_wrong_origin_registration_is_rejected_and_ceremony_cannot_replay() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    ).json()
    private_key = ec.generate_private_key(ec.SECP256R1())
    bad = _registration_credential(
        started["options"], private_key, b"wrong-origin", origin="https://attacker.test"
    )
    response = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"ceremony_token": started["ceremony_token"], "credential": bad},
    )
    assert response.status_code == 400
    corrected = _registration_credential(started["options"], private_key, b"wrong-origin")
    replay = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"ceremony_token": started["ceremony_token"], "credential": corrected},
    )
    assert replay.status_code == 400


def _remove_account_row_only(user_id: str) -> None:
    """Delete only the row, as an erasure landing after the session check would look.

    A completed erasure also tombstones the id, so the session check itself refuses
    the token (see ``test_an_erased_account_cannot_start_a_ceremony``); the ceremony
    rechecks below cover the window between that check and the ceremony.
    """
    conn = provider.get_user_store()._get_conn()
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()


def test_an_erased_account_cannot_start_a_ceremony() -> None:
    """An erased account cannot start a ceremony."""
    user_id = _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    assert provider.get_user_store().delete_user(user_id)
    refused = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert refused.status_code == 401


def test_registration_rechecks_account_at_both_ceremony_boundaries() -> None:
    user_id = _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    _remove_account_row_only(user_id)
    absent_at_start = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert absent_at_start.status_code == 404

    user_id = _verified_user()
    token = _login(client)
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    ).json()
    _remove_account_row_only(user_id)
    credential = _registration_credential(
        started["options"], ec.generate_private_key(ec.SECP256R1()), b"deleted-account"
    )
    absent_at_verify = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"ceremony_token": started["ceremony_token"], "credential": credential},
    )
    assert absent_at_verify.status_code == 403


def test_registration_normalises_transports_and_rejects_duplicate_credential() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key = ec.generate_private_key(ec.SECP256R1())
    credential_id = b"duplicate-credential"
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    ).json()
    credential = _registration_credential(
        started["options"], private_key, credential_id, transports="internal"
    )
    first = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={"ceremony_token": started["ceremony_token"], "credential": credential},
    )
    assert first.status_code == 201

    duplicate_start = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    ).json()
    assert duplicate_start["options"]["excludeCredentials"] == [
        {"id": _b64(credential_id), "type": "public-key"}
    ]
    duplicate = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "ceremony_token": duplicate_start["ceremony_token"],
            "credential": _registration_credential(
                duplicate_start["options"], private_key, credential_id
            ),
        },
    )
    assert duplicate.status_code == 409


def test_forged_assertion_and_counter_replay_are_rejected() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key, credential_id = _register_passkey(client, token)
    client.cookies.clear()

    forged_start = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    ).json()
    forged = _authentication_credential(
        forged_start["options"],
        ec.generate_private_key(ec.SECP256R1()),
        credential_id,
        sign_count=1,
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": forged_start["ceremony_token"],
                "credential": forged,
            },
        ).status_code
        == 401
    )

    valid_start = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    ).json()
    valid = _authentication_credential(
        valid_start["options"], private_key, credential_id, sign_count=1
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": valid_start["ceremony_token"], "credential": valid},
        ).status_code
        == 200
    )

    replay_start = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    ).json()
    replay = _authentication_credential(
        replay_start["options"], private_key, credential_id, sign_count=1
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": replay_start["ceremony_token"], "credential": replay},
        ).status_code
        == 401
    )


def test_malformed_and_unregistered_credential_ids_fail_closed() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    _register_passkey(client, token)
    client.cookies.clear()

    for raw_id in ("a", _b64(b"unregistered-credential")):
        started = client.post(
            "/api/v1/auth/passkeys/authentication/options",
            json={"email": "alice@example.test"},
        ).json()
        rejected = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": started["ceremony_token"],
                "credential": {"id": raw_id, "rawId": raw_id},
            },
        )
        assert rejected.status_code == 401


@pytest.mark.parametrize(
    ("trigger_sql", "expected_status"),
    [
        (
            "CREATE TRIGGER passkey_update_conflict "
            "BEFORE UPDATE ON passkey_credentials BEGIN SELECT RAISE(IGNORE); END",
            409,
        ),
        (
            "CREATE TRIGGER account_deleted_after_passkey "
            "AFTER UPDATE ON passkey_credentials BEGIN "
            "DELETE FROM users WHERE id = NEW.user_id; END",
            401,
        ),
    ],
)
def test_verified_assertion_fails_closed_on_concurrent_state_change(
    tmp_path: Path,
    trigger_sql: str,
    expected_status: int,
) -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key, credential_id = _register_passkey(client, token)
    client.cookies.clear()
    started = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    ).json()
    credential = _authentication_credential(
        started["options"], private_key, credential_id, sign_count=1
    )
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute(trigger_sql)
    response = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": started["ceremony_token"], "credential": credential},
    )
    assert response.status_code == expected_status


def test_unknown_account_options_are_nonenumerating_and_cannot_authenticate() -> None:
    client = TestClient(create_app(), base_url="https://localhost")
    known_shape = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "unknown@example.test"},
    )
    assert known_shape.status_code == 200
    assert set(known_shape.json()) == {"ceremony_token", "options"}
    assert known_shape.json()["options"]["allowCredentials"] == []
    response = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": known_shape.json()["ceremony_token"], "credential": {}},
    )
    assert response.status_code == 401


def test_passkey_options_budget_does_not_spend_sign_in_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Options exhaustion leaves login attempts, and login exhaustion leaves options."""
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "20")
    monkeypatch.setenv("FLUCTARA_PASSKEY_OPTIONS_RATE_LIMIT_REQUESTS", "2")
    client = TestClient(create_app(), base_url="https://localhost")
    options = "/api/v1/auth/passkeys/authentication/options"
    for _ in range(2):
        assert client.post(options, json={}).status_code == 200
    blocked_options = client.post(options, json={})
    assert blocked_options.status_code == 429
    assert blocked_options.headers["X-RateLimit-Scope"] == "client"
    body = {"email": "missing@example.test", "password": "secret123"}
    assert client.post("/api/v1/auth/login", json=body).status_code == 401
    sign_in = TestClient(create_app(), base_url="https://localhost")
    assert sign_in.post("/api/v1/auth/login", json=body).status_code == 401
    assert sign_in.post("/api/v1/auth/login", json=body).status_code == 401
    blocked_login = sign_in.post("/api/v1/auth/login", json=body)
    assert blocked_login.status_code == 429
    assert blocked_login.headers["X-RateLimit-Scope"] == "client"
    assert sign_in.post(options, json={}).status_code == 200
    verify = sign_in.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": "x", "credential": {}},
    )
    assert verify.status_code == 429


def test_registration_requires_authenticated_verified_account() -> None:
    client = TestClient(create_app(), base_url="https://localhost")
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/options", json={"password": "secret123"}
        ).status_code
        == 401
    )
    unverified = provider.get_user_store().create_user(
        "new@example.test", "New", "secret123", email_verified=False
    )
    token = create_token(unverified.id, get_auth_secret())
    response = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert response.status_code == 403


def test_registration_requires_fresh_password_proof() -> None:
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    denied = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "wrong-password"},
    )
    assert denied.status_code == 401
    assert denied.json()["detail"] == "Password reauthentication failed"


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("FLUCTARA_WEBAUTHN_RP_ID", "https://example.test", "bare domain"),
        ("FLUCTARA_WEBAUTHN_RP_ID", "bad_domain.test", "bare domain"),
        ("FLUCTARA_WEBAUTHN_ORIGIN", "https://example.test:bad", "invalid port"),
        ("FLUCTARA_WEBAUTHN_ORIGIN", "http://example.test", "HTTPS"),
        ("FLUCTARA_WEBAUTHN_ORIGIN", "https://other.test", "RP ID"),
        ("FLUCTARA_WEBAUTHN_RP_NAME", "x" * 129, "1 to 128"),
    ],
)
def test_invalid_webauthn_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
    message: str,
) -> None:
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "example.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://example.test")
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=message):
        load_config()


def test_webauthn_origin_with_a_path_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "example.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://example.test/login")

    with pytest.raises(RuntimeError, match="absolute origin"):
        load_config()


def test_webauthn_configuration_defaults_and_subdomain_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_ID")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ORIGIN")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_NAME")
    assert (webauthn_rp_id(), webauthn_origin(), webauthn_rp_name()) == (
        "localhost",
        "http://localhost",
        "Fluctara",
    )
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "example.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://app.example.test/")
    assert webauthn_origin() == "https://app.example.test"


def test_production_requires_explicit_webauthn_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_ID")
    with pytest.raises(RuntimeError, match="RP_ID"):
        webauthn_rp_id()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "example.test")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ORIGIN")
    with pytest.raises(RuntimeError, match="ORIGIN"):
        webauthn_origin()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "localhost")
    with pytest.raises(RuntimeError, match="cannot be localhost"):
        webauthn_rp_id()


def test_sign_in_refuses_unusable_user_handles_through_the_real_route() -> None:
    """The sign-in route refuses a non-text userHandle, and a handle decoding to nothing is absent.

    An absent handle fails a discoverable ceremony, where the handle names the
    account, and is accepted for an email-hinted ceremony, which already names it.
    """
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key, credential_id = _register_passkey(client, token)
    client.cookies.clear()

    def _sign_in(options_body: dict[str, Any], user_handle: object, sign_count: int) -> int:
        """Run one real assertion ceremony with ``user_handle`` and return the status."""
        started = client.post("/api/v1/auth/passkeys/authentication/options", json=options_body)
        assert started.status_code == 200
        credential = _authentication_credential(
            started.json()["options"], private_key, credential_id, sign_count=sign_count
        )
        credential["response"]["userHandle"] = user_handle
        verified = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": started.json()["ceremony_token"], "credential": credential},
        )
        return int(verified.status_code)

    hinted = {"email": "alice@example.test"}
    assert _sign_in(hinted, 42, sign_count=1) == 401
    assert _sign_in({}, "=", sign_count=1) == 401
    assert _sign_in(hinted, "=", sign_count=1) == 200


def test_default_profile_and_orm_tenants_drive_the_registration_ceremony(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, orm_tenant_storage: OrmTenantStorage
) -> None:
    """The real registration route asks for direct attestation from the default profile.

    The stored ceremony records every authoritative profile: the configured default,
    and a visible ORM tenant's name and id even when that tenant has no configuration.
    """
    from fluctara.db.engine import get_session
    from fluctara.multitenant.orm_tenants import ORMTenantStore

    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "clinical")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "Clinical")
    user_id = _verified_user()
    db = get_session()
    try:
        tenant_store = ORMTenantStore(db=db)
        tenant = tenant_store.create_tenant("Bare Lab", owner_id=user_id)
        tenant_store._store(
            "tenant",
            "legacy-blank",
            {"tenant_id": "", "name": "Legacy Blank", "owner_id": user_id},
            user_id=user_id,
        )
    finally:
        db.close()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)

    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )

    assert started.status_code == 200
    assert started.json()["options"]["attestation"] == "direct"
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn:
        row = conn.execute(
            "SELECT metadata_json FROM passkey_challenges WHERE purpose = 'registration'"
        ).fetchone()
    metadata = json.loads(row[0])
    assert metadata["mds3_enforced"] is True
    assert {"clinical", "bare lab", "legacy blank", str(tenant["tenant_id"]).lower()} <= set(
        metadata["tenant_profiles"]
    )


def test_recovery_drain_defers_when_the_auth_database_cannot_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A drain pass over an unopenable auth database is logged, deferred and reports zero."""
    unopenable = tmp_path / "auth-db-is-a-directory"
    unopenable.mkdir()
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(unopenable))
    provider.reset_user_store()
    with caplog.at_level(logging.WARNING, logger="fluctara.api.v1.auth_passkeys"):
        assert drain_pending_passkey_recovery_handoffs() == 0
    assert "Passkey recovery handoff drain pass deferred" in caplog.text


def test_passkey_delete_refuses_a_missing_account_and_a_delete_that_changes_no_row(
    tmp_path: Path,
) -> None:
    """Deletion 404s once the account row is gone, and when the guarded DELETE removes nothing."""
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    _, credential_id = _register_passkey(client, token)
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER keep_passkeys BEFORE DELETE ON passkey_credentials "
            "BEGIN SELECT RAISE(IGNORE); END"
        )
    kept = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(credential_id)}",
        json={"password": "secret123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert kept.status_code == 404
    assert kept.json()["detail"] == "Passkey not found"
    listed = client.get("/api/v1/auth/passkeys", headers={"Authorization": f"Bearer {token}"})
    assert [item["credential_id"] for item in listed.json()["passkeys"]] == [_b64(credential_id)]

    user_id = provider.get_user_store().get_by_email("alice@example.test")
    assert user_id is not None
    _remove_account_row_only(user_id.id)
    gone = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(credential_id)}",
        json={"password": "secret123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert gone.status_code == 404
    assert gone.json()["detail"] == "User not found"


def _commit_before(
    original: Callable[..., Any], sql: str, params: tuple[object, ...]
) -> Callable[..., Any]:
    """Wrap ``original`` so a concurrent writer commits ``sql`` just before it runs."""

    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        """Land the concurrent write in the window, then run the production call."""
        conn = provider.get_user_store()._get_conn()
        conn.execute(sql, params)
        conn.commit()
        return original(*args, **kwargs)

    return _wrapped


def test_registration_options_refuse_an_epoch_rotated_during_reauthentication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A security-epoch rotation landing after the password proof ends the ceremony with 409."""
    user_id = _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    store = provider.get_user_store()
    original = store.verify_password

    def _verify_then_rotate(email: str, password: str) -> Any:
        """Verify the password, then let a concurrent recovery rotate the account epochs."""
        verified = original(email, password)
        assert store.rotate_security_epoch(user_id) is not None
        return verified

    monkeypatch.setattr(store, "verify_password", _verify_then_rotate)
    refused = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Account security state changed; reauthenticate"


def test_authentication_refuses_an_email_changed_between_account_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An email change committed between the account read and the snapshot refuses sign-in."""
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    private_key, credential_id = _register_passkey(client, token)
    client.cookies.clear()
    started = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "alice@example.test"},
    ).json()
    credential = _authentication_credential(
        started["options"], private_key, credential_id, sign_count=1
    )
    store = provider.get_user_store()
    monkeypatch.setattr(
        store,
        "session_identity_snapshot",
        _commit_before(
            store.session_identity_snapshot,
            "UPDATE users SET email = ? WHERE email = ?",
            ("moved@example.test", "alice@example.test"),
        ),
    )
    refused = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={"ceremony_token": started["ceremony_token"], "credential": credential},
    )
    assert refused.status_code == 401
    assert refused.json()["detail"] == "Account identity changed during authentication"


def _registration_challenges(tmp_path: Path) -> int:
    """Count stored registration ceremonies in the auth database."""
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM passkey_challenges WHERE purpose = 'registration'"
        ).fetchone()
    return int(row[0])


def test_registration_fails_closed_when_tenant_lookup_breaks_and_tenants_require_mds3(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, orm_tenant_storage: OrmTenantStorage
) -> None:
    """With MDS3 tenants named, a broken tenant lookup refuses both ceremony steps with 503.

    The chain runs through the real app: password login, fresh password proof,
    tenant policy, ceremony storage and attestation verification. Once the ORM
    tables are back, the same account registers normally.
    """
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "clinical")
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    headers = {"Authorization": f"Bearer {token}"}

    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers=headers,
        json={"password": "secret123"},
    )
    assert started.status_code == 200
    assert _registration_challenges(tmp_path) == 1

    orm_tenant_storage.break_tenant_lookup()
    refused_start = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers=headers,
        json={"password": "secret123"},
    )
    assert refused_start.status_code == 503
    assert refused_start.json()["detail"] == "Passkey tenant attestation policy is unavailable"
    assert _registration_challenges(tmp_path) == 1

    body = started.json()
    credential = _registration_credential(
        body["options"], ec.generate_private_key(ec.SECP256R1()), b"tenant-policy-credential"
    )
    refused_verify = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers=headers,
        json={"ceremony_token": body["ceremony_token"], "credential": credential},
    )
    assert refused_verify.status_code == 503
    listed = client.get("/api/v1/auth/passkeys", headers=headers)
    assert listed.json() == {"passkeys": []}

    orm_tenant_storage.restore()
    _register_passkey(client, token, credential_id=b"after-orm-restored")
    listed = client.get("/api/v1/auth/passkeys", headers=headers)
    assert [item["credential_id"] for item in listed.json()["passkeys"]] == [
        _b64(b"after-orm-restored")
    ]


@pytest.mark.parametrize("required_tenants", ["", "*"])
def test_broken_tenant_lookup_cannot_change_policy_without_named_mds3_tenants(
    monkeypatch: pytest.MonkeyPatch, orm_tenant_storage: OrmTenantStorage, required_tenants: str
) -> None:
    """Without named MDS3 tenants a broken lookup leaves the policy as configured.

    With no tenant requiring MDS3 the whole registration chain still succeeds on
    the account and default profiles; with ``*`` every ceremony asks for direct
    attestation whether or not the lookup works.
    """
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", required_tenants)
    _verified_user()
    client = TestClient(create_app(), base_url="https://localhost")
    token = _login(client)
    orm_tenant_storage.break_tenant_lookup()

    if required_tenants == "":
        _, credential_id = _register_passkey(client, token)
        listed = client.get("/api/v1/auth/passkeys", headers={"Authorization": f"Bearer {token}"})
        assert [item["credential_id"] for item in listed.json()["passkeys"]] == [
            _b64(credential_id)
        ]
        return
    started = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "secret123"},
    )
    assert started.status_code == 200
    assert started.json()["options"]["attestation"] == "direct"
