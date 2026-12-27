# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration tests for authentication, WebSocket, and input-validation hardening
"""Verify authentication step-up, epoch rotation, WebSocket expiry, and input-validation bounds."""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import json
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyotp
import pytest
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient

from fluctara.api.v1 import auth as auth_routes
from fluctara.api.v1.auth import MFA_COOKIE
from fluctara.mail.provider import reset_mail_provider
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.middleware.ws_epoch import WebSocketEpochGuard
from fluctara.platform import store as store_mod
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.login_guard import MAX_FAILURES
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.user_store_provider import (
    get_mfa_store,
    get_passkey_store,
    get_user_store,
    reset_user_store,
)
from fluctara.privacy.adapters import SQLiteAuthRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.server import create_app
from fluctara.ws.auth import authenticate_ws

_TOTP_INSTANT = datetime(2026, 11, 20, 12, 0, 15, tzinfo=UTC)
_CROCKFORD_PATTERN = re.compile(r"^[0-9A-HJKMNP-TV-Z]{4}(?:-[0-9A-HJKMNP-TV-Z]{4}){3}$")


def _totp(secret: str, steps_from_now: int = 0) -> str:
    """Return a deterministic TOTP code relative to ``_TOTP_INSTANT``."""
    return pyotp.TOTP(secret).at(_TOTP_INSTANT + timedelta(seconds=30 * steps_from_now))


def _b64(data: bytes) -> str:
    """Encode bytes as unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


@pytest.fixture(autouse=True)
def _isolated_auth_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Path, Path]]:
    """Provide isolated SQLite auth and mail databases with deterministic TOTP clock."""
    auth_db = tmp_path / "auth" / "auth.db"
    mail_db = tmp_path / "mail" / "mail.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "localhost")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://localhost")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    monkeypatch.setattr(auth_routes, "_totp_clock", lambda: _TOTP_INSTANT)
    reset_user_store()
    reset_mail_provider(close_store=True)
    yield auth_db, mail_db
    reset_user_store()
    reset_mail_provider(close_store=True)


def _create_and_login(
    client: TestClient,
    email: str,
    password: str = "correct-horse-9",
) -> tuple[str, str]:
    """Create a verified user and return ``(user_id, access_token)``."""
    user = get_user_store().create_user(email, "Owner", password)
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return user.id, str(res.json()["token"])


def test_mfa_enrollment_refuses_active_overwrite_requires_reauth_and_rotates_epoch(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Active TOTP cannot be silently overwritten and MFA enable/disable rotate session epoch."""
    _auth_db, mail_db = _isolated_auth_env
    client = TestClient(create_app(), base_url="https://localhost")
    user_id, first_token = _create_and_login(client, "mfa-guard@example.test")
    second_login = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa-guard@example.test", "password": "correct-horse-9"},
    )
    other_device_token = str(second_login.json()["token"])

    # Wrong password is rejected before enrollment begins.
    bad_pw = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "wrong-password-1"},
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert bad_pw.status_code == 401
    assert get_mfa_store().pending_secret(user_id) is None

    # Valid password starts enrollment and enabling rotates the security epoch.
    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "correct-horse-9"},
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert enrolled.status_code == 200
    original_secret = str(enrolled.json()["secret"])
    original_eid = str(enrolled.json()["enrollment_id"])

    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(original_secret, -1), "enrollment_id": original_eid},
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert enabled.status_code == 200
    body = enabled.json()
    rotated_token = str(body["token"])
    recovery_codes = list(body["recovery_codes"])
    assert len(recovery_codes) == 10
    assert all(_CROCKFORD_PATTERN.match(code) for code in recovery_codes)

    # Prior access tokens on other devices stop working immediately.
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {other_device_token}"},
        ).status_code
        == 401
    )

    # Attempting to re-enrol while MFA is active returns 409 Conflict and preserves secret.
    overwrite = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "correct-horse-9"},
        headers={"Authorization": f"Bearer {rotated_token}"},
    )
    assert overwrite.status_code == 409
    assert get_mfa_store().active_secret(user_id) == original_secret
    assert get_mfa_store().pending_secret(user_id) is None

    # Store-level guard also refuses silent overwrite.
    with pytest.raises(ValueError, match="already enabled"):
        get_mfa_store().start_enrollment(user_id, pyotp.random_base32())

    # Disabling rotates epoch again and queues the notice post-commit.
    disabled = client.post(
        "/api/v1/auth/mfa/disable",
        json={"code": _totp(original_secret, 1)},
        headers={"Authorization": f"Bearer {rotated_token}"},
    )
    assert disabled.status_code == 200
    post_disable_token = str(disabled.json()["token"])
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {rotated_token}"},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {post_disable_token}"},
        ).status_code
        == 200
    )
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        keys = [
            row[0]
            for row in conn.execute(
                "SELECT template_key FROM mail_outbox WHERE user_id = ? ORDER BY rowid",
                (user_id,),
            ).fetchall()
        ]
    assert "security.mfa_enabled" in keys
    assert "security.mfa_disabled" in keys


def test_passkey_deletion_requires_password_rotates_epoch_and_queues_security_notice(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Deleting a passkey enforces password step-up, locks brute force, and rotates epoch."""
    _auth_db, mail_db = _isolated_auth_env
    client = TestClient(create_app(), base_url="https://localhost")
    user_id, token = _create_and_login(client, "passkey-del@example.test")
    cred_id = b"passkey-step-up-credential"
    get_passkey_store().add_credential(
        credential_id=cred_id,
        user_id=user_id,
        public_key=b"\xa5\x01\x02",
        sign_count=0,
        device_type="single_device",
        backed_up=False,
        transports=["internal"],
        label="Security Key",
    )

    # Wrong password is refused and repeated attempts trigger account lockout (429).
    for _ in range(4):
        denied = client.request(
            "DELETE",
            f"/api/v1/auth/passkeys/{_b64(cred_id)}",
            json={"password": "bad-password-attempt"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert denied.status_code == 401
    locked = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(cred_id)}",
        json={"password": "bad-password-attempt"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    assert get_passkey_store().get_credential(cred_id) is not None

    # Fresh user succeeds with valid password, rotates epoch, and queues security.passkey_removed.
    user2_id, token2 = _create_and_login(client, "passkey-del-ok@example.test")
    cred2 = b"passkey-step-up-credential-2"
    get_passkey_store().add_credential(
        credential_id=cred2,
        user_id=user2_id,
        public_key=b"\xa5\x01\x02",
        sign_count=0,
        device_type="single_device",
        backed_up=False,
        transports=["internal"],
        label="Desk Key",
    )
    deleted = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(cred2)}",
        json={"password": "correct-horse-9"},
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    rotated_token = str(deleted.json()["token"])
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token2}"}).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {rotated_token}"}
        ).status_code
        == 200
    )
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        templates = [
            row[0]
            for row in conn.execute(
                "SELECT template_key FROM mail_outbox WHERE user_id = ? ORDER BY rowid",
                (user2_id,),
            ).fetchall()
        ]
    assert "security.passkey_removed" in templates


def test_logout_all_immediately_revokes_active_access_tokens_and_open_websockets() -> None:
    """``POST /api/v1/auth/logout-all`` bumps security_epoch, killing other access tokens and WS."""
    app = create_app()

    @app.websocket("/ws/test-epoch-ping")
    async def ws_epoch_ping(ws: WebSocket) -> None:
        user_id = await authenticate_ws(ws)
        if user_id is None:
            return
        await ws.send_json({"ok": True, "user_id": user_id})
        try:
            while True:
                msg = await ws.receive_json()
                await ws.send_json({"echo": msg})
        except WebSocketDisconnect:
            return

    client = TestClient(app, base_url="https://localhost")
    _user_id, device_a = _create_and_login(client, "logout-all-ws@example.test")
    device_b = str(
        client.post(
            "/api/v1/auth/login",
            json={"email": "logout-all-ws@example.test", "password": "correct-horse-9"},
        ).json()["token"]
    )

    with client.websocket_connect(
        f"/ws/test-epoch-ping?token={device_b}",
    ) as ws:
        assert ws.receive_json()["ok"] is True
        # Device A invokes logout-all while Device B holds an open socket and valid access token.
        res = client.post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {device_a}"},
        )
        assert res.status_code == 200
        # Device B's access token is immediately rejected over HTTP.
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {device_b}"},
            ).status_code
            == 401
        )
        # Device B's live WebSocket closes with 1008 on the next message.
        ws.send_json({"ping": 1})
        close_msg = ws.receive()
        assert close_msg["type"] == "websocket.close"
        assert close_msg["code"] == 1008


def test_websocket_closes_with_4401_once_access_token_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An authenticated WebSocket closes with code 4401 when its JWT ``exp`` passes."""
    now = 1_800_000_000.0
    monkeypatch.setattr("fluctara.platform.auth.time.time", lambda: now)
    monkeypatch.setattr("fluctara.middleware.ws_epoch.time.time", lambda: now)

    app = FastAPI()
    app.add_middleware(WebSocketEpochGuard)
    received_payloads: list[object] = []

    @app.websocket("/ws/test-exp")
    async def ws_exp(ws: WebSocket) -> None:
        user_id = await authenticate_ws(ws)
        if user_id is None:
            return
        await ws.send_json({"ready": True})
        try:
            while True:
                payload = await ws.receive_json()
                received_payloads.append(payload)
                await ws.send_json({"pong": payload})
        except WebSocketDisconnect:
            return

    user = get_user_store().create_user("ws-exp@example.test", "Expiry", "correct-horse-9")
    token = create_token(user.id, get_auth_secret(), ttl_s=10, token_type="access")
    client = TestClient(app, base_url="https://localhost")
    with client.websocket_connect(
        f"/ws/test-exp?token={token}",
    ) as ws:
        assert ws.receive_json() == {"ready": True}
        ws.send_json({"step": 1})
        assert ws.receive_json() == {"pong": {"step": 1}}

        # Advance clock past exp; next frame must close with 4401.
        monkeypatch.setattr("fluctara.middleware.ws_epoch.time.time", lambda: now + 15.0)
        ws.send_json({"step": 2})
        close_msg = ws.receive()
        assert close_msg["type"] == "websocket.close"
        assert close_msg["code"] == 4401

    # Also verify expiry that elapses during the off-loop epoch lookup closes with 4401.
    from fluctara.middleware import ws_epoch as ws_epoch_mod

    clock = [now]
    monkeypatch.setattr("fluctara.platform.auth.time.time", lambda: clock[0])
    monkeypatch.setattr("fluctara.middleware.ws_epoch.time.time", lambda: clock[0])
    token2 = create_token(user.id, get_auth_secret(), ttl_s=10, token_type="access")
    real_lookup = ws_epoch_mod._lookup_session_epoch

    def _advancing_lookup(uid: str) -> int:
        epoch_val = real_lookup(uid)
        clock[0] = now + 15.0
        return epoch_val

    with client.websocket_connect(f"/ws/test-exp?token={token2}") as ws2:
        assert ws2.receive_json() == {"ready": True}
        monkeypatch.setattr(ws_epoch_mod, "_lookup_session_epoch", _advancing_lookup)
        ws2.send_json({"step": 3})
        close_msg2 = ws2.receive()
        assert close_msg2["type"] == "websocket.close"
        assert close_msg2["code"] == 4401
    assert received_payloads == [{"step": 1}]


def test_input_validator_case_insensitive_media_type_and_non_json_body_cap() -> None:
    """Uppercase Content-Type still validates and non-JSON bodies enforce max_body_bytes."""
    app = FastAPI()
    app.add_middleware(InputValidatorMiddleware, max_body_bytes=64)

    @app.post("/echo")
    async def echo(request: Request) -> dict[str, int]:
        body = await request.body()
        return {"length": len(body)}

    client = TestClient(app)

    # Uppercase APPLICATION/JSON must still run suspicious-pattern validation.
    sqli = client.post(
        "/echo",
        content=b'{"q": "1 UNION SELECT password FROM users"}',
        headers={"Content-Type": "APPLICATION/JSON; charset=utf-8"},
    )
    assert sqli.status_code == 400

    # Oversized application/octet-stream without Content-Length (chunked) must return 413.
    def _oversized_chunks() -> Iterator[bytes]:
        yield b"A" * 40
        yield b"B" * 40

    too_big = client.post(
        "/echo",
        content=_oversized_chunks(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert too_big.status_code == 413

    # Negative control: valid binary payload within limit succeeds.
    small = client.post(
        "/echo",
        content=b"\x00\x01\x02\x03",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert small.status_code == 200
    assert small.json() == {"length": 4}


def test_recovery_code_hmac_v2_concurrency_and_single_use_mfa_challenge_jti(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Recovery codes use keyed HMAC-SHA256, resist races, and fl_mfa jti is single-use."""
    auth_db, _mail_db = _isolated_auth_env
    client = TestClient(create_app(), base_url="https://localhost")
    user_id, token = _create_and_login(client, "mfa-replay@example.test")

    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "correct-horse-9"},
        headers={"Authorization": f"Bearer {token}"},
    )
    secret = str(enrolled.json()["secret"])
    eid = str(enrolled.json()["enrollment_id"])
    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={"code": _totp(secret, -1), "enrollment_id": eid},
        headers={"Authorization": f"Bearer {token}"},
    )
    recovery_codes = list(enabled.json()["recovery_codes"])

    # Stored recovery digests must use keyed v2 HMAC (never raw unsalted SHA-256).
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        stored = json.loads(
            conn.execute("SELECT recovery_json FROM mfa WHERE user_id = ?", (user_id,)).fetchone()[
                0
            ]
        )
    assert all(entry.startswith("v2:") for entry in stored)
    unsalted = hashlib.sha256(recovery_codes[0].replace("-", "").encode()).hexdigest()
    assert unsalted not in stored

    # Concurrent recovery-code consumption on a single code succeeds at most once.
    target_code = recovery_codes[0]

    def _spend_once(_idx: int) -> bool:
        worker_store = MFAStore(auth_db)
        try:
            return worker_store.consume_recovery(user_id, target_code)
        finally:
            worker_store.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_spend_once, range(6)))
    assert outcomes.count(True) == 1

    # Single-use fl_mfa challenge jti cannot be replayed across two clients.
    client.post("/api/v1/auth/logout")
    chal = client.post(
        "/api/v1/auth/login",
        json={"email": "mfa-replay@example.test", "password": "correct-horse-9"},
    )
    assert chal.json() == {"mfa_required": True}
    captured_mfa_cookie = client.cookies.get(MFA_COOKIE)
    assert captured_mfa_cookie is not None

    first_verify = client.post("/api/v1/auth/mfa/verify", json={"code": recovery_codes[1]})
    assert first_verify.status_code == 200

    replay_client = TestClient(create_app(), base_url="https://localhost")
    replay_client.cookies.set(MFA_COOKIE, captured_mfa_cookie)
    second_verify = replay_client.post("/api/v1/auth/mfa/verify", json={"code": recovery_codes[2]})
    assert second_verify.status_code == 401

    # GDPR rights adapter exports and erases mfa_used_challenges cleanly.
    adapter = SQLiteAuthRightsAdapter(str(auth_db))
    exported = adapter.process(RightsOperation.ACCESS, user_id, "job-mfa-jti-export")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    assert "mfa_used_challenges" in exported.artifact
    erased = adapter.process(RightsOperation.ERASURE, user_id, "job-mfa-jti-erase")
    assert erased.status in {ComponentStatus.COMPLETED, ComponentStatus.RETAINED}
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM mfa_used_challenges WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            == 0
        )


def _answers_to_simultaneous_guesses(
    app: FastAPI, path: str, bodies: list[dict[str, str]], cookies: dict[str, str]
) -> list[int]:
    """Post every body at the same moment, each from an address of its own."""
    start = threading.Barrier(len(bodies))

    def guess(index: int) -> int:
        client = TestClient(
            app,
            base_url="https://localhost",
            client=(f"203.0.113.{index + 1}", 443),
            cookies=cookies,
        )
        start.wait(120)
        return client.post(path, json=bodies[index]).status_code

    with concurrent.futures.ThreadPoolExecutor(len(bodies)) as pool:
        return list(pool.map(guess, range(len(bodies))))


def test_simultaneous_wrong_passwords_share_the_limit_of_the_account(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Of guesses sent together from many addresses, five are checked and one lock follows."""
    auth_db, _mail_db = _isolated_auth_env
    email, password = "many-guesses@example.test", "correct-horse-9"
    get_user_store().create_user(email, "Owner", password)
    app = create_app()
    bodies = [{"email": email, "password": f"wrong-guess-{n}"} for n in range(4 * MAX_FAILURES)]

    codes = _answers_to_simultaneous_guesses(app, "/api/v1/auth/login", bodies, {})

    assert set(codes) <= {401, 429}
    with closing(sqlite3.connect(auth_db)) as conn:
        reasons = [
            json.loads(row[0])["reason"]
            for row in conn.execute(
                "SELECT metadata_json FROM auth_audit_events WHERE event_type = 'login_failed'"
            )
        ]
        record = conn.execute("SELECT failures, lockouts FROM login_attempts").fetchall()
    assert reasons.count("invalid_credentials") == MAX_FAILURES
    assert reasons.count("account_lockout") == len(bodies) - MAX_FAILURES
    assert record == [(0, 1)]
    owner = TestClient(app, base_url="https://localhost")
    refused = owner.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0


def test_simultaneous_wrong_codes_share_the_limit_of_the_second_factor(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Codes sent together with one challenge cause one lock, which a right code cannot pass."""
    auth_db, _mail_db = _isolated_auth_env
    app = create_app()
    owner = TestClient(app, base_url="https://localhost")
    email, password = "many-codes@example.test", "correct-horse-9"
    _user_id, token = _create_and_login(owner, email, password)
    headers = {"Authorization": f"Bearer {token}"}
    enrolled = owner.post("/api/v1/auth/mfa/enroll", json={"password": password}, headers=headers)
    enabled = owner.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(str(enrolled.json()["secret"]), -1),
            "enrollment_id": str(enrolled.json()["enrollment_id"]),
        },
        headers=headers,
    )
    recovery_code = str(enabled.json()["recovery_codes"][0])
    owner.post("/api/v1/auth/logout")
    challenged = owner.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert challenged.json() == {"mfa_required": True}
    challenge = str(owner.cookies.get(MFA_COOKIE))
    bodies = [{"code": f"WRONG-CODE-{n:04d}"} for n in range(4 * MAX_FAILURES)]

    codes = _answers_to_simultaneous_guesses(
        app, "/api/v1/auth/mfa/verify", bodies, {MFA_COOKIE: challenge}
    )

    assert set(codes) <= {401, 429}
    with closing(sqlite3.connect(auth_db)) as conn:
        record = conn.execute(
            "SELECT failures, lockouts FROM mfa_attempts WHERE action = 'verify'"
        ).fetchall()
    assert record == [(0, 1)]
    refused = owner.post("/api/v1/auth/mfa/verify", json={"code": recovery_code})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0


def test_unknown_email_login_runs_constant_work_pbkdf2_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown-email password checks execute PBKDF2 dummy verification to remove timing oracle."""
    calls: list[str] = []
    real_verify = store_mod._verify_hash

    def _spy(password: str, stored: str) -> bool:
        calls.append(stored)
        return real_verify(password, stored)

    monkeypatch.setattr(store_mod, "_verify_hash", _spy)
    assert get_user_store().verify_password("nobody@example.test", "wrong-pass") is None
    assert len(calls) == 1
    assert ":" in calls[0]


def test_auth_rate_limits_cover_mfa_refresh_email_verify_and_sqlite_wal(
    _isolated_auth_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MFA, refresh, and email-verify share auth rate limits and auth SQLite stores enable WAL."""
    auth_db, _mail_db = _isolated_auth_env
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "2")
    client = TestClient(create_app(), base_url="https://localhost")

    # /mfa/verify, /refresh, and /email/verify all draw from the tight auth budget.
    assert client.post("/api/v1/auth/mfa/verify", json={"code": "123456"}).status_code == 401
    assert client.post("/api/v1/auth/refresh").status_code == 401
    throttled = client.post(
        "/api/v1/auth/email/verify",
        json={"email": "nobody@example.test", "token": "bad-token"},
    )
    assert throttled.status_code == 429

    # LoginGuard protects passkey registration options password reauthentication.
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "50")
    client2 = TestClient(create_app(), base_url="https://localhost")
    _uid, token = _create_and_login(client2, "pk-reg-guard@example.test")
    for _ in range(4):
        res = client2.post(
            "/api/v1/auth/passkeys/registration/options",
            json={"password": "wrong-password-1"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 401
    res5 = client2.post(
        "/api/v1/auth/passkeys/registration/options",
        json={"password": "wrong-password-1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res5.status_code == 429

    # MFAStore and RefreshTokenStore configure WAL mode and close cleanly.
    mfa_store = MFAStore(auth_db)
    refresh_store = RefreshTokenStore(auth_db)
    mem_mfa = MFAStore(":memory:")
    mem_ref = RefreshTokenStore(":memory:")
    try:
        mfa_mode = str(mfa_store._conn().execute("PRAGMA journal_mode").fetchone()[0]).lower()
        ref_mode = str(refresh_store._conn().execute("PRAGMA journal_mode").fetchone()[0]).lower()
        assert mfa_mode == "wal"
        assert ref_mode == "wal"
        # Legacy unsalted SHA-256 recovery digests stay verifiable once.
        legacy_eid = mem_mfa.start_enrollment("legacy-u", pyotp.random_base32())
        mem_mfa.confirm_enrollment(
            "legacy-u", ["ABCD-EFGH-JKMN-PQRS"], expected_enrollment_id=legacy_eid
        )
        legacy_digest = hashlib.sha256(b"legacycode").hexdigest()
        mem_mfa._conn().execute(
            "UPDATE mfa SET recovery_json = ? WHERE user_id = ?",
            (json.dumps([legacy_digest]), "legacy-u"),
        )
        mem_mfa._conn().commit()
        assert mem_mfa.consume_recovery("legacy-u", "legacy-code") is True
        assert mem_mfa.consume_recovery("legacy-u", "legacy-code") is False
        with pytest.raises(ValueError, match="already enabled"):
            mem_mfa.confirm_enrollment(
                "legacy-u", ["XXXX-YYYY-ZZZZ-2345"], expected_enrollment_id=legacy_eid
            )
        with pytest.raises(ValueError, match="jti"):
            create_token("u", get_auth_secret(), jti="   ")
    finally:
        mfa_store.close()
        refresh_store.close()
        mem_mfa.close()
        mem_ref.close()


def test_mfa_enrollment_id_binding_prevents_promoting_replaced_pending_secret() -> None:
    """Confirming MFA with a stale enrollment_id after pending refresh returns 409."""
    pw = "correct-horse-9"
    app = create_app()
    client = TestClient(app, base_url="https://localhost")
    user_id, token = _create_and_login(client, "enr-race@example.test", pw)
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post("/api/v1/auth/mfa/enroll", json={"password": pw}, headers=headers)
    assert first.status_code == 200
    first_data = first.json()
    assert first_data["enrollment_id"]

    # Refreshing pending enrollment while MFA is still disabled issues a new enrollment_id.
    second = client.post("/api/v1/auth/mfa/enroll", json={"password": pw}, headers=headers)
    assert second.status_code == 200
    second_data = second.json()
    assert second_data["enrollment_id"] != first_data["enrollment_id"]

    # Proof bound to the first enrollment_id must be refused with 409 rather than promoting #2.
    stale = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(str(first_data["secret"]), -1),
            "enrollment_id": first_data["enrollment_id"],
        },
        headers=headers,
    )
    assert stale.status_code == 409
    assert not get_mfa_store().is_enabled(user_id)

    # Confirming with the current enrollment_id succeeds atomically and revokes old refresh tokens.
    old_refresh = client.cookies.get("fl_refresh")
    assert old_refresh is not None
    ok = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(str(second_data["secret"]), 0),
            "enrollment_id": second_data["enrollment_id"],
        },
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["enabled"] is True
    assert ok.json()["notification_queued"] is True

    # Prior refresh cookie from before atomic MFA enable must now be revoked.
    stale_client = TestClient(app, base_url="https://localhost")
    stale_client.cookies.set("fl_refresh", old_refresh)
    assert stale_client.post("/api/v1/auth/refresh").status_code == 401


def test_mfa_recovery_code_survives_secret_rotation_and_replayed_challenge_does_not_burn_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keyed recovery codes survive auth secret rotation and replayed challenges never burn them."""
    pw = "correct-horse-9"
    old_secret = "old-rotation-auth-secret-0123456789abcdef"
    new_secret = "new-rotation-auth-secret-fedcba9876543210"
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", old_secret)
    monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS", raising=False)
    app = create_app()
    client = TestClient(app, base_url="https://localhost")
    _user_id, token = _create_and_login(client, "rot-rec@example.test", pw)
    headers = {"Authorization": f"Bearer {token}"}

    enrolled = client.post("/api/v1/auth/mfa/enroll", json={"password": pw}, headers=headers).json()
    enabled = client.post(
        "/api/v1/auth/mfa/enable",
        json={
            "code": _totp(str(enrolled["secret"]), -1),
            "enrollment_id": enrolled["enrollment_id"],
        },
        headers=headers,
    )
    assert enabled.status_code == 200
    recovery_codes: list[str] = enabled.json()["recovery_codes"]
    assert len(recovery_codes) >= 2

    # Rotate FLUCTARA_AUTH_SECRET while keeping old_secret in FLUCTARA_AUTH_SECRET_PREVIOUS.
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", new_secret)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", old_secret)
    reset_user_store()
    app2 = create_app()
    client2 = TestClient(app2, base_url="https://localhost")

    # Challenge #1: log in and complete with recovery_codes[0].
    chal1 = client2.post(
        "/api/v1/auth/login",
        json={"email": "rot-rec@example.test", "password": pw},
    )
    assert chal1.status_code == 200 and chal1.json().get("mfa_required") is True
    mfa_cookie_1 = client2.cookies.get("fl_mfa")
    assert mfa_cookie_1 is not None

    verified1 = client2.post("/api/v1/auth/mfa/verify", json={"code": recovery_codes[0]})
    assert verified1.status_code == 200, "Keyed recovery code must work across secret rotation"

    # Replaying the spent fl_mfa cookie with recovery_codes[1] must fail WITHOUT burning code[1].
    replay_client = TestClient(app2, base_url="https://localhost")
    replay_client.cookies.set("fl_mfa", mfa_cookie_1)
    replayed = replay_client.post("/api/v1/auth/mfa/verify", json={"code": recovery_codes[1]})
    assert replayed.status_code == 401

    # Fresh challenge #2 must STILL accept recovery_codes[1] (proving it was not burned!).
    client3 = TestClient(app2, base_url="https://localhost")
    chal2 = client3.post(
        "/api/v1/auth/login",
        json={"email": "rot-rec@example.test", "password": pw},
    )
    assert chal2.status_code == 200 and chal2.json().get("mfa_required") is True
    verified2 = client3.post("/api/v1/auth/mfa/verify", json={"code": recovery_codes[1]})
    assert verified2.status_code == 200


def test_step_up_failure_header_and_delete_body_cap_enforcement() -> None:
    """Wrong step-up password carries X-Fluctara-Auth-Error and DELETE enforces body caps."""
    pw = "correct-horse-9"
    app = create_app()
    client = TestClient(app, base_url="https://localhost")
    _user_id, token = _create_and_login(client, "stepup-del@example.test", pw)
    headers = {"Authorization": f"Bearer {token}"}

    bad_step_up = client.post(
        "/api/v1/auth/mfa/enroll",
        json={"password": "wrong-step-up-password"},
        headers=headers,
    )
    assert bad_step_up.status_code == 401
    assert bad_step_up.headers.get("X-Fluctara-Auth-Error") == "step_up_failed"

    # Oversized DELETE body is refused with 413 by InputValidatorMiddleware.
    oversized = client.request(
        "DELETE",
        "/api/v1/auth/passkeys/dGVzdA",
        content=b'{"password":"' + (b"a" * 1_100_000) + b'"}',
        headers={**headers, "Content-Type": "application/json"},
    )
    assert oversized.status_code == 413

    # XSS payload in DELETE JSON body is refused with 400 by InputValidatorMiddleware.
    xss_del = client.request(
        "DELETE",
        "/api/v1/auth/passkeys/dGVzdA",
        json={"password": "<script>alert(1)</script>"},
        headers=headers,
    )
    assert xss_del.status_code == 400


def test_legacy_unbound_pending_mfa_retired_while_enabled_factors_preserved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Migration retires legacy pending rows without enrollment_id and preserves enabled MFA."""
    from fluctara.platform.mfa_store import _seal

    auth_db = tmp_path / "legacy_mfa.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "legacy-mfa-test-secret-0123456789abcdef")

    # Seed pre-v2 schema table lacking pending_enrollment_id with one pending and one enabled row.
    with closing(sqlite3.connect(auth_db)) as conn, conn:
        conn.execute(
            """
            CREATE TABLE mfa (
                user_id TEXT PRIMARY KEY,
                secret_sealed TEXT,
                secret_version INTEGER NOT NULL DEFAULT 1,
                pending_sealed TEXT,
                pending_version INTEGER NOT NULL DEFAULT 1,
                enabled INTEGER NOT NULL DEFAULT 0,
                recovery_json TEXT NOT NULL DEFAULT '[]',
                last_totp_step INTEGER
            )
            """
        )
        conn.execute(
            "INSERT INTO mfa (user_id, pending_sealed, enabled) VALUES (?, ?, 0)",
            ("legacy-pending-user", _seal(pyotp.random_base32())),
        )
        active_secret = pyotp.random_base32()
        conn.execute(
            "INSERT INTO mfa (user_id, secret_sealed, enabled, recovery_json) "
            "VALUES (?, ?, 1, '[]')",
            ("legacy-enabled-user", _seal(active_secret)),
        )
        conn.commit()

    store = MFAStore(str(auth_db))
    try:
        assert store.pending_enrollment("legacy-pending-user") is None
        assert store.is_enabled("legacy-enabled-user") is True
        assert store.active_secret("legacy-enabled-user") == active_secret
        with pytest.raises(ValueError, match="enrollment_id is required"):
            store.confirm_enrollment(
                "legacy-pending-user", ["AAAA-BBBB"], expected_enrollment_id=""
            )
    finally:
        store.close()


def test_transactional_outbox_durable_retry_no_false_audit_and_enrollment_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failed notice persists outbox; dropped enable recovers; failed delete omits audit."""
    from fluctara.platform.auth_tx import (
        drain_pending_security_notices,
        list_pending_security_notices,
    )

    auth_db = tmp_path / "auth.db"
    mail_db = tmp_path / "mail.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "v3-outbox-recovery-secret-0123456789")
    reset_user_store()
    reset_mail_provider(close_store=True)
    try:
        app = create_app()
        client = TestClient(app, base_url="https://localhost")
        user = get_user_store().create_user("outbox@example.test", "Outbox", "correct-horse-99")
        get_user_store().mark_email_verified(user.id)
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "outbox@example.test", "password": "correct-horse-99"},
        )
        assert login.status_code == 200
        csrf = login.json()["csrf"]
        hdrs = {"X-CSRF-Token": csrf}

        # 1. Missing enrollment_id on /mfa/enable is refused with 422.
        no_eid = client.post("/api/v1/auth/mfa/enable", json={"code": "123456"}, headers=hdrs)
        assert no_eid.status_code == 422

        # 2. Failed passkey delete (404) must NOT record a passkey_deleted success audit row.
        bad_del = client.request(
            "DELETE",
            "/api/v1/auth/passkeys/nonexistent-cred",
            json={"password": "correct-horse-99"},
            headers=hdrs,
        )
        assert bad_del.status_code == 404
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            del_audits = conn.execute(
                "SELECT COUNT(*) FROM auth_audit_events WHERE event_type = 'passkey_deleted'"
            ).fetchone()[0]
            assert del_audits == 0

        # 3. Simulate mail dispatch outage during /mfa/enable -> durable outbox row remains pending.
        enr = client.post(
            "/api/v1/auth/mfa/enroll",
            json={"password": "correct-horse-99"},
            headers=hdrs,
        )
        assert enr.status_code == 200
        secret = enr.json()["secret"]
        eid = enr.json()["enrollment_id"]

        from fluctara.api.v1 import auth as auth_api

        class _BrokenMail:
            def queue_mfa_enabled(self, **_kwargs: Any) -> None:
                raise RuntimeError("smtp down")

        monkeypatch.setattr(auth_api, "_security_notification_flow", lambda: _BrokenMail())
        en = client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": _totp(secret, -1), "enrollment_id": eid},
            headers=hdrs,
        )
        assert en.status_code == 200
        body = en.json()
        assert body["enabled"] is True
        assert body["notification_queued"] is False
        assert body["security_notice_status"] == "queued"
        first_codes = body["recovery_codes"]
        hdrs = {"X-CSRF-Token": body["csrf"]}

        with closing(sqlite3.connect(auth_db)) as conn, conn:
            pending = list_pending_security_notices(conn, user_id=user.id)
            assert len(pending) == 1
            assert pending[0]["event_type"] == "mfa_enabled"

        # 4. Retry same enrollment_id after mail recovers -> safe handoff + outbox sent.
        sent_events: list[str] = []

        class _OkMail:
            def queue_mfa_enabled(self, *, user: Any, event_id: str) -> None:
                del user
                sent_events.append(event_id)

            def queue_mfa_recovery_codes_regenerated(self, *, user: Any, event_id: str) -> None:
                del user
                sent_events.append(event_id)

        monkeypatch.setattr(auth_api, "_security_notification_flow", lambda: _OkMail())
        recovered = client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": _totp(secret, 0), "enrollment_id": eid},
            headers=hdrs,
        )
        assert recovered.status_code == 200
        rec_body = recovered.json()
        assert rec_body["recovered"] is True
        assert rec_body["recovery_codes"] == first_codes
        assert rec_body["security_notice_status"] == "sent"
        assert len(sent_events) == 1
        hdrs = {"X-CSRF-Token": rec_body["csrf"]}

        # Different enrollment_id is still refused 409 Conflict.
        other_eid = client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": _totp(secret, 0), "enrollment_id": "different-eid"},
            headers=hdrs,
        )
        assert other_eid.status_code == 409

        # 5. Authenticated recovery-code regeneration works and replaces prior codes.
        regen = client.post(
            "/api/v1/auth/mfa/recovery-codes/regenerate",
            json={"password": "correct-horse-99", "code": _totp(secret, 1)},
            headers=hdrs,
        )
        assert regen.status_code == 200
        assert regen.json()["recovery_codes"] != first_codes
        assert regen.json()["security_notice_status"] == "sent"

        # 6. Drain helper delivers any pending outbox items cleanly.
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            assert list_pending_security_notices(conn, user_id=user.id) == []
            assert drain_pending_security_notices(conn, lambda _item: True) == (0, 0)

        # 7. Expired MFA challenge fails at tx boundary without burning recovery code or jti.
        mfa_store = get_mfa_store()
        expired_ok, reason = mfa_store.complete_mfa_challenge(
            user.id,
            expected_security_epoch=get_user_store().session_epoch(user.id),
            challenge_jti="expired-jti-1",
            challenge_exp=int(time.time()) - 10,
            recovery_code=regen.json()["recovery_codes"][0],
        )
        assert (expired_ok, reason) == (False, "challenge_expired")
        # Recovery code is STILL valid after the rejected expired challenge!
        fresh_ok, fresh_reason = mfa_store.complete_mfa_challenge(
            user.id,
            expected_security_epoch=get_user_store().session_epoch(user.id),
            challenge_jti="fresh-jti-1",
            challenge_exp=int(time.time()) + 300,
            recovery_code=regen.json()["recovery_codes"][0],
        )
        assert (fresh_ok, fresh_reason) == (True, "ok")
    finally:
        reset_user_store()
        reset_mail_provider(close_store=True)


def test_lost_mfa_enable_response_reauth_continuation_and_distinct_regen_mail(
    _isolated_auth_env: tuple[Path, Path],
) -> None:
    """Lost /mfa/enable response keeps revocation effective; reauth recovers & regen sends mail."""
    from fluctara.mail.provider import get_mail_store

    app = create_app()
    client = TestClient(app, base_url="https://localhost")
    email = "lost-resp@example.test"
    password = "correct-horse-9"
    user_id, first_token = _create_and_login(client, email, password)
    headers = {"Authorization": f"Bearer {first_token}"}

    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        headers=headers,
        json={"password": password},
    )
    assert enrolled.status_code == 200
    secret = enrolled.json()["secret"]
    enrollment_id = enrolled.json()["enrollment_id"]

    # Commit MFA enablement, then discard the entire response (simulating lost HTTP response).
    first = client.post(
        "/api/v1/auth/mfa/enable",
        headers=headers,
        json={"code": _totp(secret, -1), "enrollment_id": enrollment_id},
    )
    assert first.status_code == 200
    original_codes = first.json()["recovery_codes"]
    assert len(original_codes) == 10

    # Caller's old session MUST stay revoked (401) — session revocation remains effective.
    stale_retry = client.post(
        "/api/v1/auth/mfa/enable",
        headers=headers,
        json={"code": _totp(secret, -1), "enrollment_id": enrollment_id},
    )
    assert stale_retry.status_code == 401

    # Standard reauthentication: /login -> mfa_required -> /mfa/verify -> fresh epoch token.
    fresh_client = TestClient(app, base_url="https://localhost")
    login_resp = fresh_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["mfa_required"] is True

    verify_resp = fresh_client.post(
        "/api/v1/auth/mfa/verify",
        json={"code": _totp(secret, 0)},
    )
    assert verify_resp.status_code == 200
    fresh_headers = {"Authorization": f"Bearer {verify_resp.json()['token']}"}

    # With the fresh reauthenticated session, saved enrollment_id recovers the exact 10 codes.
    recovered = fresh_client.post(
        "/api/v1/auth/mfa/enable",
        headers=fresh_headers,
        json={"code": _totp(secret, 0), "enrollment_id": enrollment_id},
    )
    assert recovered.status_code == 200
    assert recovered.json()["recovered"] is True
    assert recovered.json()["recovery_codes"] == original_codes

    # Recovery-code regeneration emits its own distinct mail template & subject (not mfa_enabled).
    regen_headers = {"Authorization": f"Bearer {recovered.json()['token']}"}
    regen = fresh_client.post(
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        headers=regen_headers,
        json={"password": password, "code": _totp(secret, 1)},
    )
    assert regen.status_code == 200
    assert len(regen.json()["recovery_codes"]) == 10
    assert regen.json()["recovery_codes"] != original_codes

    outbox = get_mail_store().list_outbox()
    regen_rows = [
        row
        for row in outbox
        if row["user_id"] == user_id
        and row["template_key"] == "security.mfa_recovery_codes_regenerated"
    ]
    assert len(regen_rows) == 1
    assert "recovery codes were regenerated" in regen_rows[0]["subject"].lower()
    assert "was enabled" not in regen_rows[0]["subject"].lower()


def test_deferred_security_notice_outbox_drains_via_worker_and_auth_routes(
    _isolated_auth_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mail failure leaves pending row; recovery drains via CLI worker & /mfa/status."""
    from fluctara.cli import main as cli_main
    from fluctara.mail.provider import get_mail_store
    from fluctara.platform.auth_tx import (
        enqueue_security_notice_in_tx,
        list_pending_security_notices,
        security_notice_status,
    )
    from fluctara.platform.security_notice_drain import drain_auth_security_notice_outbox

    app = create_app()
    client = TestClient(app, base_url="https://localhost")
    password = "correct-horse-9"
    user_id, first_token = _create_and_login(client, "outbox-drain@example.test", password)
    headers = {"Authorization": f"Bearer {first_token}"}

    enrolled = client.post(
        "/api/v1/auth/mfa/enroll",
        headers=headers,
        json={"password": password},
    )
    secret = enrolled.json()["secret"]
    enrollment_id = enrolled.json()["enrollment_id"]

    # Simulate temporary mail store outage during MFA enablement.
    monkeypatch.setattr(
        "fluctara.api.v1.auth._security_notification_flow",
        lambda: (_ for _ in ()).throw(RuntimeError("mail_db_locked")),
    )
    res = client.post(
        "/api/v1/auth/mfa/enable",
        headers=headers,
        json={"code": _totp(secret, 0), "enrollment_id": enrollment_id},
    )
    assert res.status_code == 200
    assert res.json()["security_notice_status"] == "queued"
    new_headers = {"Authorization": f"Bearer {res.json()['token']}"}

    conn = get_mfa_store()._conn()
    pending_before = list_pending_security_notices(conn, user_id=user_id)
    assert len(pending_before) == 1
    ev_id = pending_before[0]["event_id"]
    assert pending_before[0]["attempts"] == 1

    # Restore mail store; continuing authenticated activity (/mfa/status) drains the pending notice.
    monkeypatch.undo()
    status_resp = client.get("/api/v1/auth/mfa/status", headers=new_headers)
    assert status_resp.status_code == 200
    assert security_notice_status(conn, ev_id) == "sent"
    assert list_pending_security_notices(conn, user_id=user_id) == []

    # Also verify `fluctara ops mail-deliver` drains deferred auth notices idempotently.
    ev2 = f"mfa-recovery-regenerated:{user_id}:999"
    enqueue_security_notice_in_tx(
        conn,
        event_id=ev2,
        user_id=user_id,
        event_type="mfa_recovery_codes_regenerated",
    )
    conn.commit()
    assert security_notice_status(conn, ev2) == "pending"

    ret = cli_main(["ops", "mail-deliver", "--limit", "50"])
    assert ret == 0
    assert security_notice_status(conn, ev2) == "sent"

    sent_mail = [
        row for row in get_mail_store().list_outbox(status="sent") if row["user_id"] == user_id
    ]
    keys = [row["idempotency_key"] for row in sent_mail]
    assert f"security.mfa_enabled:{ev_id}" in keys
    assert f"security.mfa_recovery_codes_regenerated:{ev2}" in keys
    # Re-running mail-deliver never duplicates already-sent notices.
    assert cli_main(["ops", "mail-deliver", "--limit", "50"]) == 0
    sent_mail_after = [
        row for row in get_mail_store().list_outbox(status="sent") if row["user_id"] == user_id
    ]
    assert len(sent_mail_after) == len(sent_mail)

    # Bounded retry retires permanently failing notices to dead_letter after max_attempts.
    ev_bad = f"mfa-enabled:{user_id}:deadletter"
    enqueue_security_notice_in_tx(
        conn,
        event_id=ev_bad,
        user_id=user_id,
        event_type="mfa_enabled",
    )
    conn.commit()
    monkeypatch.setattr(
        "fluctara.platform.security_notice_drain.get_mail_store",
        lambda: (_ for _ in ()).throw(RuntimeError("persistent_mail_failure")),
    )
    r1 = drain_auth_security_notice_outbox(user_id=user_id, max_attempts=2)
    assert r1.retried == 1 and r1.dead_lettered == 0
    assert security_notice_status(conn, ev_bad) == "pending"
    r2 = drain_auth_security_notice_outbox(user_id=user_id, max_attempts=2)
    assert r2.dead_lettered == 1
    assert security_notice_status(conn, ev_bad) == "dead_letter"


def test_security_notice_outbox_sent_status_is_monotonic_across_overlapping_workers(
    tmp_path: Path,
) -> None:
    """Late worker failures never rewind a sent notice to pending or inflate attempt counts."""
    import sqlite3

    from fluctara.platform.auth_tx import (
        enqueue_security_notice_in_tx,
        ensure_security_notice_outbox,
        list_pending_security_notices,
        mark_security_notice_result,
    )

    db_path = tmp_path / "overlapping_outbox.db"
    conn_a = sqlite3.connect(str(db_path), timeout=120)
    conn_b = sqlite3.connect(str(db_path), timeout=120)
    try:
        ensure_security_notice_outbox(conn_a)
        enqueue_security_notice_in_tx(
            conn_a,
            event_id="evt-overlap-sent",
            user_id="usr-overlap",
            event_type="mfa_enabled",
        )
        conn_a.commit()

        # Both workers observe the same pending notice concurrently.
        pending_a = list_pending_security_notices(conn_a)
        pending_b = list_pending_security_notices(conn_b)
        assert [row["event_id"] for row in pending_a] == ["evt-overlap-sent"]
        assert [row["event_id"] for row in pending_b] == ["evt-overlap-sent"]

        # Worker A delivers successfully first.
        assert (
            mark_security_notice_result(conn_a, event_id="evt-overlap-sent", delivered=True)
            == "sent"
        )
        row_after_send = conn_a.execute(
            (
                "SELECT status, attempts, sent_at, last_error "
                "FROM security_notice_outbox WHERE event_id = ?"
            ),
            ("evt-overlap-sent",),
        ).fetchone()
        assert row_after_send is not None
        assert row_after_send[0] == "sent"
        assert row_after_send[1] == 1
        assert row_after_send[2] is not None
        assert row_after_send[3] is None

        # Worker B reports a late transient failure, a late permanent failure, and a duplicate send.
        assert (
            mark_security_notice_result(
                conn_b,
                event_id="evt-overlap-sent",
                delivered=False,
                error="late_transient_timeout",
            )
            == "sent"
        )
        assert (
            mark_security_notice_result(
                conn_b,
                event_id="evt-overlap-sent",
                delivered=False,
                error="late_permanent_error",
                permanent_failure=True,
            )
            == "sent"
        )
        assert (
            mark_security_notice_result(conn_b, event_id="evt-overlap-sent", delivered=True)
            == "sent"
        )

        row_after_late = conn_a.execute(
            (
                "SELECT status, attempts, sent_at, last_error "
                "FROM security_notice_outbox WHERE event_id = ?"
            ),
            ("evt-overlap-sent",),
        ).fetchone()
        assert row_after_late == row_after_send
        assert list_pending_security_notices(conn_a) == []

        # Separate event: overlapping failures preserve cumulative attempts until sent.
        enqueue_security_notice_in_tx(
            conn_a,
            event_id="evt-overlap-retry",
            user_id="usr-overlap",
            event_type="mfa_recovery_codes_regenerated",
        )
        conn_a.commit()
        assert (
            mark_security_notice_result(
                conn_a,
                event_id="evt-overlap-retry",
                delivered=False,
                error="fail_1",
                max_attempts=4,
            )
            == "pending"
        )
        assert (
            mark_security_notice_result(
                conn_b,
                event_id="evt-overlap-retry",
                delivered=False,
                error="fail_2",
                max_attempts=4,
            )
            == "pending"
        )
        assert (
            mark_security_notice_result(conn_a, event_id="evt-overlap-retry", delivered=True)
            == "sent"
        )
        assert (
            mark_security_notice_result(
                conn_b,
                event_id="evt-overlap-retry",
                delivered=False,
                error="late_fail_3",
                max_attempts=4,
            )
            == "sent"
        )
        retry_row = conn_a.execute(
            "SELECT status, attempts, last_error FROM security_notice_outbox WHERE event_id = ?",
            ("evt-overlap-retry",),
        ).fetchone()
        assert retry_row == ("sent", 3, None)
    finally:
        conn_a.close()
        conn_b.close()
