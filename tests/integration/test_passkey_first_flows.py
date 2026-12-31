# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passkey-first signup, discoverable sign-in, recovery, and MDS3 tests
"""End-to-end cryptographic WebAuthn HTTP tests for passkey-first accounts."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import cbor2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

import fluctara.platform.user_store_provider as provider
from fluctara.db.engine import sqlite_url_for_path
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.account_recovery_service import PASSKEY_RECOVERY_PURPOSE
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.passkey_mds3 import reset_mds3_high_water_cache
from fluctara.server import create_app
from tests.orm_tenant_support import OrmTenantStorage

_RP_ID = "fluctara.test"
_ORIGIN = "https://app.fluctara.test"
_CERTIFIED_AAGUID = "2fc0579f-8113-47ea-b116-bb5a8db9202a"
_FIDO_AAGUID_OID = x509.ObjectIdentifier("1.3.6.1.4.1.45724.1.1.4")


def _b64(value: bytes) -> str:
    """Encode bytes as unpadded base64url."""
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _client_data(kind: str, challenge: str, *, origin: str = _ORIGIN) -> bytes:
    """Build WebAuthn clientDataJSON bytes."""
    return json.dumps(
        {"type": kind, "challenge": challenge, "origin": origin},
        separators=(",", ":"),
    ).encode("utf-8")


def _cose_es256(private_key: ec.EllipticCurvePrivateKey) -> bytes:
    """Encode an ES256 public key in COSE_Key CBOR form."""
    numbers = private_key.public_key().public_numbers()
    return cbor2.dumps(
        {
            1: 2,
            3: -7,
            -1: 1,
            -2: numbers.x.to_bytes(32, "big"),
            -3: numbers.y.to_bytes(32, "big"),
        }
    )


def _registration_credential(
    options: dict[str, Any],
    private_key: ec.EllipticCurvePrivateKey,
    credential_id: bytes,
    *,
    rp_id: str = _RP_ID,
    origin: str = _ORIGIN,
    aaguid_bytes: bytes = bytes(16),
    transports: list[str] | None = None,
) -> dict[str, Any]:
    """Construct a valid ``fmt='none'`` WebAuthn registration response."""
    cose_key = _cose_es256(private_key)
    authenticator_data = (
        hashlib.sha256(rp_id.encode()).digest()
        + bytes([0x45])  # UP + UV + AT
        + (0).to_bytes(4, "big")
        + aaguid_bytes
        + len(credential_id).to_bytes(2, "big")
        + credential_id
        + cose_key
    )
    attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": authenticator_data})
    raw_id = _b64(credential_id)
    return {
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


def _build_attestation_chain(
    aaguid_str: str,
) -> tuple[ec.EllipticCurvePrivateKey, bytes, bytes]:
    """Create a real X.509 attestation CA + leaf pair carrying the FIDO AAGUID extension."""
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Fluctara Test FIDO Root CA")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_subject)
        .issuer_name(ca_subject)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "CH"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Anulum Test Authenticator"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Authenticator Attestation"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Clinical Token"),
        ]
    )
    aaguid_raw = uuid.UUID(aaguid_str).bytes
    # ASN.1 OCTET STRING wrapping the 16-byte AAGUID per WebAuthn packed attestation spec.
    aaguid_ext_value = bytes([0x04, 0x10]) + aaguid_raw
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_subject)
        .issuer_name(ca_subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.UnrecognizedExtension(_FIDO_AAGUID_OID, aaguid_ext_value),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    return (
        leaf_key,
        leaf_cert.public_bytes(serialization.Encoding.DER),
        ca_cert.public_bytes(serialization.Encoding.DER),
    )


def _packed_registration_credential(
    options: dict[str, Any],
    credential_key: ec.EllipticCurvePrivateKey,
    credential_id: bytes,
    *,
    aaguid_str: str,
    attestation_key: ec.EllipticCurvePrivateKey,
    leaf_der: bytes,
    origin: str = _ORIGIN,
) -> dict[str, Any]:
    """Construct a real ``fmt='packed'`` full-attestation registration credential."""
    client_data = _client_data("webauthn.create", options["challenge"], origin=origin)
    aaguid_bytes = uuid.UUID(aaguid_str).bytes
    authenticator_data = (
        hashlib.sha256(_RP_ID.encode()).digest()
        + bytes([0x45])  # UP + UV + AT
        + (0).to_bytes(4, "big")
        + aaguid_bytes
        + len(credential_id).to_bytes(2, "big")
        + credential_id
        + _cose_es256(credential_key)
    )
    signature = attestation_key.sign(
        authenticator_data + hashlib.sha256(client_data).digest(),
        ec.ECDSA(hashes.SHA256()),
    )
    attestation = cbor2.dumps(
        {
            "fmt": "packed",
            "attStmt": {"alg": -7, "sig": signature, "x5c": [leaf_der]},
            "authData": authenticator_data,
        }
    )
    raw_id = _b64(credential_id)
    return {
        "id": raw_id,
        "rawId": raw_id,
        "type": "public-key",
        "authenticatorAttachment": "cross-platform",
        "clientExtensionResults": {},
        "response": {
            "clientDataJSON": _b64(client_data),
            "attestationObject": _b64(attestation),
            "transports": ["usb"],
        },
    }


def _authentication_credential(
    options: dict[str, Any],
    private_key: ec.EllipticCurvePrivateKey,
    credential_id: bytes,
    *,
    sign_count: int,
    origin: str = _ORIGIN,
    user_handle: str | None = None,
) -> dict[str, Any]:
    """Construct a valid WebAuthn assertion response."""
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
            "userHandle": user_handle,
        },
    }


def _latest_token_from_mail(mail_db: Path, template_key: str) -> str:
    """Extract the ``token`` query parameter from the newest queued outbox email."""
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        row = conn.execute(
            "SELECT text_body FROM mail_outbox WHERE template_key = ? ORDER BY rowid DESC LIMIT 1",
            (template_key,),
        ).fetchone()
    assert row is not None, f"missing outbox mail for {template_key}"
    body = str(row[0])
    url = next(word.rstrip(".") for word in body.split() if word.startswith("http"))
    query = parse_qs(urlparse(url).query)
    return query["token"][0]


@pytest.fixture(autouse=True)
def _isolated_auth(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Isolate auth/mail databases and configure the test WebAuthn trust boundary."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", _RP_ID)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", _ORIGIN)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_NAME", "Fluctara Test")
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "100")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "200")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_HMAC_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PEM", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_MDS3_MIN_NO", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", raising=False)
    reset_mds3_high_water_cache()
    provider.reset_user_store()
    reset_mail_provider(close_store=True)
    yield
    provider.reset_user_store()
    reset_mail_provider(close_store=True)


def _signup_passkey_only(
    client: TestClient,
    mail_db: Path,
    *,
    email: str = "nova@fluctara.test",
    display_name: str = "Nova",
    credential_id: bytes = b"passkey-only-cred-1",
) -> tuple[str, ec.EllipticCurvePrivateKey, bytes]:
    """Create and verify a passkey-only account with zero password."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    started = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": email, "display_name": display_name},
    )
    assert started.status_code == 200, started.text
    credential = _registration_credential(started.json()["options"], private_key, credential_id)
    created = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": started.json()["ceremony_token"],
            "credential": credential,
            "label": "Primary passkey",
        },
    )
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["verification_required"] is True
    assert payload["user"]["has_password"] is False
    token = _latest_token_from_mail(mail_db, "account.email_verification")
    verified = client.post("/api/v1/auth/email/verify", json={"email": email, "token": token})
    assert verified.status_code == 200, verified.text
    return str(payload["user"]["id"]), private_key, credential_id


def _with_extensions(authenticator_data: bytes, extensions: bytes) -> bytes:
    """Append extension data and set its flag."""
    flags = bytes([authenticator_data[32] | 0x80])
    return authenticator_data[:32] + flags + authenticator_data[33:] + extensions


def test_an_answer_that_refers_to_its_own_parts_is_refused(tmp_path: Path) -> None:
    """Neither a sign-up nor a sign-in takes CBOR in which a value names another one."""
    levels = [cbor2.CBORTag(28, [1, 2])]
    levels += [cbor2.CBORTag(28, [cbor2.CBORTag(29, level)] * 2) for level in range(3)]
    client = TestClient(create_app(), base_url="https://localhost")
    honest, twice = cbor2.dumps({"credProtect": 2}), cbor2.dumps({"credProtect": levels})

    def sign_up(email: str, extensions: bytes) -> int:
        started = client.post(
            "/api/v1/auth/passkeys/signup/options", json={"email": email, "display_name": "Nova"}
        ).json()
        credential = _registration_credential(
            started["options"], ec.generate_private_key(ec.SECP256R1()), email.encode()
        )
        sent = credential["response"]["attestationObject"]
        statement = cbor2.loads(base64.urlsafe_b64decode(sent + "=" * (-len(sent) % 4)))
        statement["authData"] = _with_extensions(statement["authData"], extensions)
        credential["response"]["attestationObject"] = _b64(cbor2.dumps(statement))
        return client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": started["ceremony_token"],
                "credential": credential,
                "label": "Primary passkey",
            },
        ).status_code

    assert sign_up("twice@fluctara.test", twice) == 400
    assert sign_up("honest@fluctara.test", honest) == 201

    _, private_key, credential_id = _signup_passkey_only(client, tmp_path / "mail.db")

    def sign_in(extensions: bytes, sign_count: int) -> int:
        started = client.post(
            "/api/v1/auth/passkeys/authentication/options", json={"email": "nova@fluctara.test"}
        ).json()
        credential = _authentication_credential(
            started["options"], private_key, credential_id, sign_count=sign_count
        )
        plain = hashlib.sha256(_RP_ID.encode()).digest() + b"\x05" + sign_count.to_bytes(4, "big")
        data = _with_extensions(plain, extensions)
        client_data = _client_data("webauthn.get", started["options"]["challenge"])
        credential["response"]["authenticatorData"] = _b64(data)
        credential["response"]["signature"] = _b64(
            private_key.sign(data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        )
        return client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": started["ceremony_token"], "credential": credential},
        ).status_code

    assert sign_in(twice, 1) == 401
    assert sign_in(honest, 2) == 200


def test_passkey_only_signup_discoverable_signin_backup_passkey_and_delete_guard(
    tmp_path: Path,
) -> None:
    """Passkey-only signup, discoverable sign-in, backup enrolment, and delete guard."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"

    # Reject malformed email/blank display name before issuing a ceremony.
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/options",
            json={"email": "not-an-email", "display_name": "Nova"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/options",
            json={"email": "nova@fluctara.test", "display_name": "   "},
        ).status_code
        == 400
    )

    # Start signup and verify unverified account cannot sign in before email verification.
    key1 = ec.generate_private_key(ec.SECP256R1())
    cred1 = b"pk-only-1"
    start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "nova@fluctara.test", "display_name": "Nova"},
    )
    assert start.status_code == 200
    created = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": start.json()["ceremony_token"],
            "credential": _registration_credential(start.json()["options"], key1, cred1),
            "label": "Primary",
        },
    )
    assert created.status_code == 201
    user_id = str(created.json()["user"]["id"])

    # Duplicate email signup is rejected with 409.
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/options",
            json={"email": "nova@fluctara.test", "display_name": "Nova"},
        ).status_code
        == 409
    )

    # Unverified discoverable sign-in fails closed.
    unverified_auth = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": unverified_auth["ceremony_token"],
                "credential": _authentication_credential(
                    unverified_auth["options"],
                    key1,
                    cred1,
                    sign_count=1,
                    user_handle=_b64(user_id.encode("utf-8")),
                ),
            },
        ).status_code
        == 401
    )

    # Complete email verification.
    verify_token = _latest_token_from_mail(mail_db, "account.email_verification")
    assert (
        client.post(
            "/api/v1/auth/email/verify",
            json={"email": "nova@fluctara.test", "token": verify_token},
        ).status_code
        == 200
    )

    # Password login on passkey-only account ALWAYS fails closed.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "nova@fluctara.test", "password": "!passkey-only"},
        ).status_code
        == 401
    )

    # Mismatched userHandle or unknown-email-hint ceremony cannot authenticate Nova.
    mismatch_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": mismatch_start["ceremony_token"],
                "credential": _authentication_credential(
                    mismatch_start["options"],
                    key1,
                    cred1,
                    sign_count=1,
                    user_handle=_b64(b"other-user-id"),
                ),
            },
        ).status_code
        == 401
    )
    wrong_hint = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "nobody@fluctara.test"},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": wrong_hint["ceremony_token"],
                "credential": _authentication_credential(
                    wrong_hint["options"],
                    key1,
                    cred1,
                    sign_count=1,
                    user_handle=_b64(user_id.encode("utf-8")),
                ),
            },
        ).status_code
        == 401
    )

    # Discoverable / conditional-mediation passkey sign-in with ZERO email hint succeeds!
    disc_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    disc_verify = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": disc_start["ceremony_token"],
            "credential": _authentication_credential(
                disc_start["options"],
                key1,
                cred1,
                sign_count=1,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    )
    assert disc_verify.status_code == 200, disc_verify.text
    access = str(disc_verify.json()["token"])
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["has_password"] is False

    def _passkey_reauth_body(
        key: ec.EllipticCurvePrivateKey, cred_id: bytes, sign_count: int
    ) -> dict[str, Any]:
        opt = client.post(
            "/api/v1/auth/passkeys/reauthentication/options",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert opt.status_code == 200, opt.text
        return {
            "reauth_ceremony_token": opt.json()["ceremony_token"],
            "reauth_credential": _authentication_credential(
                opt.json()["options"], key, cred_id, sign_count=sign_count
            ),
        }

    # Deleting without fresh proof fails closed with 422.
    assert (
        client.request(
            "DELETE",
            f"/api/v1/auth/passkeys/{_b64(cred1)}",
            headers={"Authorization": f"Bearer {access}"},
            json={},
        ).status_code
        == 422
    )

    # Cannot delete the sole remaining passkey on a passwordless account (409),
    # while deleting a non-existent credential still returns 404.
    assert (
        client.request(
            "DELETE",
            f"/api/v1/auth/passkeys/{_b64(b'non-existent')}",
            headers={"Authorization": f"Bearer {access}"},
            json=_passkey_reauth_body(key1, cred1, sign_count=2),
        ).status_code
        == 404
    )
    assert (
        client.request(
            "DELETE",
            f"/api/v1/auth/passkeys/{_b64(cred1)}",
            headers={"Authorization": f"Bearer {access}"},
            json=_passkey_reauth_body(key1, cred1, sign_count=3),
        ).status_code
        == 409
    )

    # Missing proof on registration/options returns 400.
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers={"Authorization": f"Bearer {access}"},
            json={},
        ).status_code
        == 400
    )

    # Enrol a 2nd backup passkey via fresh passkey re-authentication (zero password!).
    reg2_start = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {access}"},
        json=_passkey_reauth_body(key1, cred1, sign_count=4),
    )
    assert reg2_start.status_code == 200, reg2_start.text
    key2 = ec.generate_private_key(ec.SECP256R1())
    cred2 = b"pk-only-2"
    reg2_verify = client.post(
        "/api/v1/auth/passkeys/registration/verify",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "ceremony_token": reg2_start.json()["ceremony_token"],
            "credential": _registration_credential(reg2_start.json()["options"], key2, cred2),
            "label": "Backup",
        },
    )
    assert reg2_verify.status_code == 201, reg2_verify.text

    # Deleting primary passkey #1 via fresh passkey re-auth succeeds; backup #2 signs in.
    del1 = client.request(
        "DELETE",
        f"/api/v1/auth/passkeys/{_b64(cred1)}",
        headers={"Authorization": f"Bearer {access}"},
        json=_passkey_reauth_body(key2, cred2, sign_count=1),
    )
    assert del1.status_code == 200, del1.text
    assert del1.json()["deleted"] is True
    client.cookies.clear()
    login2_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    login2_verify = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": login2_start["ceremony_token"],
            "credential": _authentication_credential(
                login2_start["options"],
                key2,
                cred2,
                sign_count=2,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    )
    assert login2_verify.status_code == 200


def test_verified_email_passkey_recovery_rotates_sessions_and_recovers_access(
    tmp_path: Path,
) -> None:
    """Verified-email recovery enrols a replacement passkey and invalidates prior sessions."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)

    # Sign in with original passkey to obtain an active session before recovery.
    auth_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    signed_in = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": auth_start["ceremony_token"],
            "credential": _authentication_credential(
                auth_start["options"],
                key1,
                cred1,
                sign_count=1,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    )
    assert signed_in.status_code == 200
    old_access = str(signed_in.json()["token"])

    # Non-enumerating recovery request for unknown & known addresses.
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/request",
            json={"email": "unknown@fluctara.test"},
        ).status_code
        == 202
    )
    req = client.post(
        "/api/v1/auth/passkeys/recovery/request",
        json={"email": "nova@fluctara.test"},
    )
    assert req.status_code == 202
    assert req.json() == {"status": "recovery_if_needed"}
    recovery_token = _latest_token_from_mail(mail_db, "account.passkey_recovery")

    # Wrong token fails closed.
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/options",
            json={"email": "nova@fluctara.test", "token": "wrong-token-value-1234"},
        ).status_code
        == 400
    )

    # Valid recovery token issues a replacement registration ceremony.
    rec_start = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": recovery_token},
    )
    assert rec_start.status_code == 200, rec_start.text
    key_recovered = ec.generate_private_key(ec.SECP256R1())
    cred_recovered = b"pk-recovered-replacement"
    rec_verify = client.post(
        "/api/v1/auth/passkeys/recovery/verify",
        json={
            "email": "nova@fluctara.test",
            "token": recovery_token,
            "ceremony_token": rec_start.json()["ceremony_token"],
            "credential": _registration_credential(
                rec_start.json()["options"], key_recovered, cred_recovered
            ),
            "label": "Recovered phone",
        },
    )
    assert rec_verify.status_code == 200, rec_verify.text
    assert rec_verify.json()["recovered"] is True

    # Prior access token is immediately rejected by rotated security_epoch.
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_access}"}).status_code
        == 401
    )

    # Replaying the consumed recovery token fails closed.
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/options",
            json={"email": "nova@fluctara.test", "token": recovery_token},
        ).status_code
        == 400
    )

    # Mandatory security alert was queued in the mail outbox.
    with closing(sqlite3.connect(mail_db)) as conn, conn:
        alert_count = conn.execute(
            "SELECT COUNT(*) FROM mail_outbox WHERE template_key = 'security.passkey_recovered'"
        ).fetchone()[0]
    assert alert_count == 1

    # Replacement passkey signs in cleanly and account stays passwordless.
    client.cookies.clear()
    new_auth = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    new_login = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": new_auth["ceremony_token"],
            "credential": _authentication_credential(
                new_auth["options"],
                key_recovered,
                cred_recovered,
                sign_count=1,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    )
    assert new_login.status_code == 200
    assert new_login.json()["user"]["has_password"] is False


def test_password_only_account_remains_unchanged(tmp_path: Path) -> None:
    """A password-only account still registers, verifies, and signs in identically."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "classic@fluctara.test",
            "display_name": "Classic",
            "password": "secret-password-9",
        },
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["has_password"] is True
    token = _latest_token_from_mail(mail_db, "account.email_verification")
    assert (
        client.post(
            "/api/v1/auth/email/verify",
            json={"email": "classic@fluctara.test", "token": token},
        ).status_code
        == 200
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "classic@fluctara.test", "password": "secret-password-9"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["has_password"] is True


def test_passkey_lockout_and_rate_limits_hold(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Per-account lockout (429) and auth rate limits hold across passkey routes."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, _real_key, cred_id = _signup_passkey_only(client, mail_db)
    wrong_key = ec.generate_private_key(ec.SECP256R1())

    # 5 consecutive forged assertions trigger LoginGuard account lockout (429 + Retry-After).
    for attempt in range(5):
        start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
        res = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": start["ceremony_token"],
                "credential": _authentication_credential(
                    start["options"],
                    wrong_key,
                    cred_id,
                    sign_count=attempt + 1,
                    user_handle=_b64(user_id.encode("utf-8")),
                ),
            },
        )
        if attempt < 4:
            assert res.status_code == 401
        else:
            assert res.status_code == 429
            assert int(res.headers["Retry-After"]) > 0

    # Subsequent authentication options with email hint are immediately locked (429).
    locked_opts = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "nova@fluctara.test"},
    )
    assert locked_opts.status_code == 429

    # Rate limits hold on passkey signup & recovery endpoints.
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "20")
    rl_client = TestClient(create_app(), base_url=_ORIGIN)
    for _ in range(2):
        assert (
            rl_client.post(
                "/api/v1/auth/passkeys/recovery/request",
                json={"email": "nova@fluctara.test"},
            ).status_code
            == 202
        )
    blocked = rl_client.post(
        "/api/v1/auth/passkeys/recovery/request",
        json={"email": "nova@fluctara.test"},
    )
    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "client"


def test_native_host_origin_allowlist_accepts_android_and_desktop_and_rejects_unlisted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Configured native APK key-hash and subdomain origins succeed while unlisted fail closed."""
    apk_hash = _b64(hashlib.sha256(b"fluctara-android-release-cert").digest())
    android_origin = f"android:apk-key-hash:{apk_hash}"
    desktop_origin = "https://desktop.fluctara.test"
    monkeypatch.setenv(
        "FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS",
        f"{desktop_origin},{android_origin}",
    )

    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    key_android = ec.generate_private_key(ec.SECP256R1())
    cred_android = b"android-native-cred"

    # Signup from native Android Credential Manager origin.
    start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "mobile@fluctara.test", "display_name": "Mobile"},
    ).json()
    created = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": start["ceremony_token"],
            "credential": _registration_credential(
                start["options"], key_android, cred_android, origin=android_origin
            ),
            "label": "Android host",
        },
    )
    assert created.status_code == 201, created.text
    mobile_uid = str(created.json()["user"]["id"])
    verify_token = _latest_token_from_mail(mail_db, "account.email_verification")
    assert (
        client.post(
            "/api/v1/auth/email/verify",
            json={"email": "mobile@fluctara.test", "token": verify_token},
        ).status_code
        == 200
    )

    # Authenticate from allowed desktop subdomain origin and Android native origin.
    for allowed_origin, count in ((android_origin, 1), (desktop_origin, 2)):
        auth_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
        res = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": auth_start["ceremony_token"],
                "credential": _authentication_credential(
                    auth_start["options"],
                    key_android,
                    cred_android,
                    sign_count=count,
                    origin=allowed_origin,
                    user_handle=_b64(mobile_uid.encode("utf-8")),
                ),
            },
        )
        assert res.status_code == 200, res.text

    # Unlisted origin fails closed.
    rogue_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    rogue = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": rogue_start["ceremony_token"],
            "credential": _authentication_credential(
                rogue_start["options"],
                key_android,
                cred_android,
                sign_count=3,
                origin="https://rogue.fluctara.test",
            ),
        },
    )
    assert rogue.status_code == 401


def test_optional_fido2_mds3_attestation_for_clinical_and_research_tenants(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Enforce real X.509 packed FIDO2 MDS3 attestation for clinical/research tenants only."""
    leaf_key, leaf_der, ca_der = _build_attestation_chain(_CERTIFIED_AAGUID)
    untrusted_leaf_key, untrusted_leaf_der, _ = _build_attestation_chain(_CERTIFIED_AAGUID)

    other_aaguid = "fa2b99dc-9e39-4257-8f92-4a30d23c4118"
    other_leaf_key, other_leaf_der, other_ca_der = _build_attestation_chain(_CERTIFIED_AAGUID)
    mds_file = tmp_path / "mds3.json"
    mds_doc: dict[str, Any] = {
        "no": 10,
        "nextUpdate": "2099-12-31",
        "entries": [
            {
                "aaguid": _CERTIFIED_AAGUID,
                "statusReports": [{"status": "FIDO_CERTIFIED_L2", "effectiveDate": "2025-01-01"}],
                "metadataStatement": {
                    "description": "Anulum Clinical Hardware Key",
                    "attestationRootCertificates": [base64.b64encode(ca_der).decode("ascii")],
                },
            },
            {
                "aaguid": other_aaguid,
                "statusReports": [{"status": "FIDO_CERTIFIED_L2", "effectiveDate": "2025-01-01"}],
                "metadataStatement": {
                    "description": "Other Vendor Hardware Key",
                    "attestationRootCertificates": [base64.b64encode(other_ca_der).decode("ascii")],
                },
            },
        ],
    }
    mds_file.write_text(json.dumps(mds_doc), encoding="utf-8")
    mds_sha = hashlib.sha256(mds_file.read_bytes()).hexdigest()

    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", str(mds_file))
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", mds_sha)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "clinical,research")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", f"{_CERTIFIED_AAGUID},{other_aaguid}")

    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"

    # 1. Consumer deployment ignores untrusted client-supplied tenant_profile on signup.
    consumer_start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={
            "email": "consumer@fluctara.test",
            "display_name": "Consumer",
            "tenant_profile": "clinical",
        },
    )
    assert consumer_start.status_code == 200
    assert consumer_start.json()["options"]["attestation"] == "none"

    # 2. Server-authoritative clinical profile enforces direct attestation.
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "clinical")
    clinical_none = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={
            "email": "clinician@fluctara.test",
            "display_name": "Dr. Vera",
            "tenant_profile": "personal",
        },
    )
    assert clinical_none.status_code == 200
    assert clinical_none.json()["options"]["attestation"] == "direct"
    cred_key = ec.generate_private_key(ec.SECP256R1())
    denied_none = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": clinical_none.json()["ceremony_token"],
            "credential": _registration_credential(
                clinical_none.json()["options"], cred_key, b"clin-none"
            ),
            "label": "Unattested key",
        },
    )
    assert denied_none.status_code == 403

    # 2b. Packed self-attestation (no x5c) MUST be rejected with 403!
    clinical_self = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "clinician@fluctara.test", "display_name": "Dr. Vera"},
    ).json()
    self_cose = _cose_es256(cred_key)
    self_auth_data = (
        hashlib.sha256(_RP_ID.encode()).digest()
        + bytes([0x45])
        + (0).to_bytes(4, "big")
        + uuid.UUID(_CERTIFIED_AAGUID).bytes
        + len(b"clin-self").to_bytes(2, "big")
        + b"clin-self"
        + self_cose
    )
    self_cd = _client_data("webauthn.create", clinical_self["options"]["challenge"])
    self_sig = cred_key.sign(
        self_auth_data + hashlib.sha256(self_cd).digest(), ec.ECDSA(hashes.SHA256())
    )
    self_att = cbor2.dumps(
        {"fmt": "packed", "attStmt": {"alg": -7, "sig": self_sig}, "authData": self_auth_data}
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": clinical_self["ceremony_token"],
                "credential": {
                    "id": _b64(b"clin-self"),
                    "rawId": _b64(b"clin-self"),
                    "type": "public-key",
                    "authenticatorAttachment": "cross-platform",
                    "clientExtensionResults": {},
                    "response": {
                        "clientDataJSON": _b64(self_cd),
                        "attestationObject": _b64(self_att),
                        "transports": ["usb"],
                    },
                },
            },
        ).status_code
        == 403
    )

    # 3. Cross-AAGUID root substitution (other_ca_der belongs to other_aaguid) fails 400.
    clinical_cross_ca = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "clinician@fluctara.test", "display_name": "Dr. Vera"},
    ).json()
    cross_chain_cred = _packed_registration_credential(
        clinical_cross_ca["options"],
        cred_key,
        b"clin-cross-ca",
        aaguid_str=_CERTIFIED_AAGUID,
        attestation_key=other_leaf_key,
        leaf_der=other_leaf_der,
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": clinical_cross_ca["ceremony_token"],
                "credential": cross_chain_cred,
            },
        ).status_code
        == 400
    )

    # 3b. Completely untrusted X.509 root certificate also fails chain verification (400).
    clinical_bad_ca = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "clinician@fluctara.test", "display_name": "Dr. Vera"},
    ).json()
    bad_chain_cred = _packed_registration_credential(
        clinical_bad_ca["options"],
        cred_key,
        b"clin-bad-ca",
        aaguid_str=_CERTIFIED_AAGUID,
        attestation_key=untrusted_leaf_key,
        leaf_der=untrusted_leaf_der,
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": clinical_bad_ca["ceremony_token"],
                "credential": bad_chain_cred,
            },
        ).status_code
        == 400
    )

    # 4. Certified MDS3 X.509 packed attestation succeeds and records attestation_verified=True.
    clinical_ok = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "clinician@fluctara.test", "display_name": "Dr. Vera"},
    ).json()
    good_cred = _packed_registration_credential(
        clinical_ok["options"],
        cred_key,
        b"clin-verified-key",
        aaguid_str=_CERTIFIED_AAGUID,
        attestation_key=leaf_key,
        leaf_der=leaf_der,
    )
    created = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": clinical_ok["ceremony_token"],
            "credential": good_cred,
            "label": "Clinical Token",
        },
    )
    assert created.status_code == 201, created.text
    clin_uid = str(created.json()["user"]["id"])
    verify_token = _latest_token_from_mail(mail_db, "account.email_verification")
    assert (
        client.post(
            "/api/v1/auth/email/verify",
            json={"email": "clinician@fluctara.test", "token": verify_token},
        ).status_code
        == 200
    )
    auth_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    signed = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": auth_start["ceremony_token"],
            "credential": _authentication_credential(
                auth_start["options"],
                cred_key,
                b"clin-verified-key",
                sign_count=1,
                user_handle=_b64(clin_uid.encode("utf-8")),
            ),
        },
    )
    assert signed.status_code == 200
    bearer = {"Authorization": f"Bearer {signed.json()['token']}"}
    listed = client.get(
        "/api/v1/auth/passkeys",
        headers=bearer,
    )
    assert listed.status_code == 200
    assert listed.json()["passkeys"][0]["aaguid"] == _CERTIFIED_AAGUID
    assert listed.json()["passkeys"][0]["attestation_verified"] is True

    # 4b. PATCH /preferences CANNOT weaken server-authoritative tenant attestation policy!
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", raising=False)
    assert (
        client.patch(
            "/api/v1/auth/preferences",
            headers=bearer,
            json={"preferences": {"tenant_profile": "personal"}},
        ).status_code
        == 200
    )
    reauth = client.post("/api/v1/auth/passkeys/reauthentication/options", headers=bearer).json()
    reg_after_pref = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers=bearer,
        json={
            "reauth_ceremony_token": reauth["ceremony_token"],
            "reauth_credential": _authentication_credential(
                reauth["options"], cred_key, b"clin-verified-key", sign_count=2
            ),
        },
    )
    assert reg_after_pref.status_code == 200
    assert reg_after_pref.json()["options"]["attestation"] == "direct"
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/verify",
            headers=bearer,
            json={
                "ceremony_token": reg_after_pref.json()["ceremony_token"],
                "credential": _registration_credential(
                    reg_after_pref.json()["options"],
                    ec.generate_private_key(ec.SECP256R1()),
                    b"bypass-attempt",
                ),
            },
        ).status_code
        == 403
    )

    # 5. Revoking the authenticator in MDS3 denies new research registrations (403).
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "research")
    mds_doc["no"] = 11
    mds_doc["entries"][0]["statusReports"].append(
        {"status": "REVOKED", "effectiveDate": "2025-06-01"}
    )
    mds_file.write_text(json.dumps(mds_doc), encoding="utf-8")
    monkeypatch.setenv(
        "FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", hashlib.sha256(mds_file.read_bytes()).hexdigest()
    )
    research_start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "researcher@fluctara.test", "display_name": "Prof. K"},
    ).json()
    revoked_cred = _packed_registration_credential(
        research_start["options"],
        ec.generate_private_key(ec.SECP256R1()),
        b"revoked-research-key",
        aaguid_str=_CERTIFIED_AAGUID,
        attestation_key=leaf_key,
        leaf_der=leaf_der,
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": research_start["ceremony_token"],
                "credential": revoked_cred,
            },
        ).status_code
        == 403
    )

    # 6. Missing or tampered MDS3 policy file fails closed with 503.
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", str(tmp_path / "missing.json"))
    broken_start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "researcher2@fluctara.test", "display_name": "Prof. M"},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": broken_start["ceremony_token"],
                "credential": _registration_credential(
                    broken_start["options"], ec.generate_private_key(ec.SECP256R1()), b"broken"
                ),
            },
        ).status_code
        == 503
    )


def test_passkey_recovery_and_reauth_error_branches(tmp_path: Path) -> None:
    """Exercise malformed tenant profile, unverified/missing reauth, duplicate key, and lockout."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"

    # Unverified user cannot call reauthentication/options (403); user without passkeys gets 400.
    unverified = provider.get_user_store().create_user(
        "unv@fluctara.test", "Unv", "secret123", email_verified=False
    )
    unv_tok = create_token(unverified.id, get_auth_secret())
    assert (
        client.post(
            "/api/v1/auth/passkeys/reauthentication/options",
            headers={"Authorization": f"Bearer {unv_tok}"},
        ).status_code
        == 403
    )
    no_pk = provider.get_user_store().create_user("nopk@fluctara.test", "NoPK", "secret123")
    nopk_tok = create_token(no_pk.id, get_auth_secret())
    assert (
        client.post(
            "/api/v1/auth/passkeys/reauthentication/options",
            headers={"Authorization": f"Bearer {nopk_tok}"},
        ).status_code
        == 400
    )

    # Signup with duplicate credential ID already owned by another account fails 409 cleanly.
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)
    dup_start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "second@fluctara.test", "display_name": "Second"},
    ).json()
    dup_verify = client.post(
        "/api/v1/auth/passkeys/signup/verify",
        json={
            "ceremony_token": dup_start["ceremony_token"],
            "credential": _registration_credential(dup_start["options"], key1, cred1),
        },
    )
    assert dup_verify.status_code == 409
    assert provider.get_user_store().get_by_email("second@fluctara.test") is None

    # Expired/unknown ceremony token on signup/verify & recovery/verify fails 400.
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={"ceremony_token": "x" * 24, "credential": {}},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": "t" * 24,
                "ceremony_token": "x" * 24,
                "credential": {},
            },
        ).status_code
        == 400
    )

    # Invalid reauth assertion returns 401.
    auth_start = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    access = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": auth_start["ceremony_token"],
            "credential": _authentication_credential(
                auth_start["options"],
                key1,
                cred1,
                sign_count=1,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    ).json()["token"]
    reauth_start = client.post(
        "/api/v1/auth/passkeys/reauthentication/options",
        headers={"Authorization": f"Bearer {access}"},
    ).json()
    bad_reauth = client.post(
        "/api/v1/auth/passkeys/registration/options",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "reauth_ceremony_token": reauth_start["ceremony_token"],
            "reauth_credential": _authentication_credential(
                reauth_start["options"],
                ec.generate_private_key(ec.SECP256R1()),
                cred1,
                sign_count=2,
            ),
        },
    )
    assert bad_reauth.status_code == 401
    assert bad_reauth.json()["detail"] == "Passkey reauthentication failed"

    # Recovery verify with mismatched token against ceremony fails 400.
    issued = provider.get_email_verification_store().issue(
        user_id=user_id,
        email="nova@fluctara.test",
        purpose=PASSKEY_RECOVERY_PURPOSE,
    )
    rec_opts = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": issued.raw_token},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": "mismatched-recovery-token-9999",
                "ceremony_token": rec_opts["ceremony_token"],
                "credential": {},
            },
        ).status_code
        == 400
    )

    # Five failed recovery/options attempts lock the account out (429).
    for idx in range(5):
        res = client.post(
            "/api/v1/auth/passkeys/recovery/options",
            json={"email": "lockrec@fluctara.test", "token": f"bad-recovery-token-{idx:04d}"},
        )
        assert res.status_code == (429 if idx == 4 else 400)


def test_passkey_edge_branches_for_complete_coverage(tmp_path: Path) -> None:
    """Exercise remaining defensive branches in signup, reauth, auth, and recovery routes."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)

    # 1. Authentication verify edge branches: unknown ceremony, non-str rawId, non-dict response,
    # invalid base64 userHandle, 5 failed unknown-hint & wrong-cred attempts triggering lockout,
    # and locked account at verify time.
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": "x" * 24, "credential": {}},
        ).status_code
        == 401
    )
    start_non_str = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": start_non_str["ceremony_token"], "credential": {"rawId": 123}},
        ).status_code
        == 401
    )
    start_bad_resp = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": start_bad_resp["ceremony_token"],
                "credential": {"id": _b64(cred1), "rawId": _b64(cred1), "response": "not-a-dict"},
            },
        ).status_code
        == 401
    )
    start_bad_handle = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": start_bad_handle["ceremony_token"],
                "credential": _authentication_credential(
                    start_bad_handle["options"], key1, cred1, sign_count=1, user_handle="a"
                ),
            },
        ).status_code
        == 401
    )
    # Non-discoverable ceremony with no user_id and no hint_email fails closed cleanly (401).
    unbound_tok, _ = provider.get_passkey_store().begin_challenge(
        "authentication", None, metadata={}
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": unbound_tok, "credential": {}},
        ).status_code
        == 401
    )
    # 5 failed unknown-email-hint verifies trigger lockout on hint_email (ceremony.user_id is None).
    for idx in range(5):
        s = client.post(
            "/api/v1/auth/passkeys/authentication/options",
            json={"email": "ghost-lock@fluctara.test"},
        ).json()
        r = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": s["ceremony_token"], "credential": {}},
        )
        assert r.status_code == (429 if idx == 4 else 401)
    provider.get_login_guard().record_success("nova@fluctara.test")
    # 5 failed known-email-hint verifies with unknown credential trigger lockout on hint_email.
    for idx in range(5):
        s = client.post(
            "/api/v1/auth/passkeys/authentication/options",
            json={"email": "nova@fluctara.test"},
        ).json()
        r = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={"ceremony_token": s["ceremony_token"], "credential": {"id": _b64(b"other")}},
        )
        assert r.status_code == (429 if idx == 4 else 401)
    # Now Nova is locked: discoverable verify also fails with 429 before checking signature!
    disc_locked = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": disc_locked["ceremony_token"],
                "credential": _authentication_credential(
                    disc_locked["options"],
                    key1,
                    cred1,
                    sign_count=1,
                    user_handle=_b64(user_id.encode("utf-8")),
                ),
            },
        ).status_code
        == 429
    )
    # Clear lockout for subsequent checks.
    provider.get_login_guard().record_success("nova@fluctara.test")

    # 2. Signup verify edge branches: missing metadata and concurrent duplicate email.
    bad_meta_tok, _ = provider.get_passkey_store().begin_challenge(
        "signup", "uid-meta", metadata={}
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={"ceremony_token": bad_meta_tok, "credential": {}},
        ).status_code
        == 400
    )
    race_start = client.post(
        "/api/v1/auth/passkeys/signup/options",
        json={"email": "race@fluctara.test", "display_name": "Race"},
    ).json()
    provider.get_user_store().create_user("race@fluctara.test", "Taken", "secret123")
    assert (
        client.post(
            "/api/v1/auth/passkeys/signup/verify",
            json={
                "ceremony_token": race_start["ceremony_token"],
                "credential": _registration_credential(
                    race_start["options"], ec.generate_private_key(ec.SECP256R1()), b"race-cred"
                ),
            },
        ).status_code
        == 409
    )

    # 3. Reauthentication edge branches: invalid token, unowned cred, counter race.
    auth_ok = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    access = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": auth_ok["ceremony_token"],
            "credential": _authentication_credential(
                auth_ok["options"],
                key1,
                cred1,
                sign_count=1,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    ).json()["token"]
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers={"Authorization": f"Bearer {access}"},
            json={"reauth_ceremony_token": "x" * 24, "reauth_credential": {}},
        ).status_code
        == 401
    )
    reauth_unowned = client.post(
        "/api/v1/auth/passkeys/reauthentication/options",
        headers={"Authorization": f"Bearer {access}"},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "reauth_ceremony_token": reauth_unowned["ceremony_token"],
                "reauth_credential": {"id": _b64(b"unknown-cred")},
            },
        ).status_code
        == 401
    )
    reauth_race = client.post(
        "/api/v1/auth/passkeys/reauthentication/options",
        headers={"Authorization": f"Bearer {access}"},
    ).json()
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER ignore_reauth_update BEFORE UPDATE ON passkey_credentials "
            "BEGIN SELECT RAISE(IGNORE); END"
        )
    assert (
        client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers={"Authorization": f"Bearer {access}"},
            json={
                "reauth_ceremony_token": reauth_race["ceremony_token"],
                "reauth_credential": _authentication_credential(
                    reauth_race["options"], key1, cred1, sign_count=2
                ),
            },
        ).status_code
        == 409
    )
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute("DROP TRIGGER ignore_reauth_update")

    # 4. Recovery verify edge branches: locked at options & verify, duplicate credential (409),
    # concurrently consumed token (400), blank label (409), email mismatch/deleted user (400).
    for _ in range(5):
        provider.get_login_guard().record_failure("nova@fluctara.test")
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/options",
            json={"email": "nova@fluctara.test", "token": "t" * 24},
        ).status_code
        == 429
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": "t" * 24,
                "ceremony_token": "c" * 24,
                "credential": {},
            },
        ).status_code
        == 429
    )
    provider.get_login_guard().record_success("nova@fluctara.test")

    rec_tok1 = provider.get_email_verification_store().issue(
        user_id=user_id, email="nova@fluctara.test", purpose=PASSKEY_RECOVERY_PURPOSE
    )
    rec_opt_dup = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok1.raw_token},
    ).json()
    # Email mismatch on verify against ceremony user returns 400.
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "wrong@fluctara.test",
                "token": rec_tok1.raw_token,
                "ceremony_token": rec_opt_dup["ceremony_token"],
                "credential": {},
            },
        ).status_code
        == 400
    )
    # Duplicate credential returns 409 without burning the recovery token.
    rec_opt_dup2 = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok1.raw_token},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": rec_tok1.raw_token,
                "ceremony_token": rec_opt_dup2["ceremony_token"],
                "credential": _registration_credential(rec_opt_dup2["options"], key1, cred1),
            },
        ).status_code
        == 409
    )
    # Blank label on recovery/verify triggers add_credential ValueError -> 409.
    rec_opt_lbl = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok1.raw_token},
    ).json()
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": rec_tok1.raw_token,
                "ceremony_token": rec_opt_lbl["ceremony_token"],
                "credential": _registration_credential(
                    rec_opt_lbl["options"],
                    ec.generate_private_key(ec.SECP256R1()),
                    b"blank-lbl-cred",
                ),
                "label": "   ",
            },
        ).status_code
        == 409
    )
    # Concurrently consumed recovery token between options & verify returns 400.
    rec_tok2 = provider.get_email_verification_store().issue(
        user_id=user_id, email="nova@fluctara.test", purpose=PASSKEY_RECOVERY_PURPOSE
    )
    rec_opt_race = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok2.raw_token},
    ).json()
    provider.get_email_verification_store().consume(
        raw_token=rec_tok2.raw_token,
        user_id=user_id,
        email="nova@fluctara.test",
        purpose=PASSKEY_RECOVERY_PURPOSE,
    )
    assert (
        client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": rec_tok2.raw_token,
                "ceremony_token": rec_opt_race["ceremony_token"],
                "credential": _registration_credential(
                    rec_opt_race["options"],
                    ec.generate_private_key(ec.SECP256R1()),
                    b"race-rec-cred",
                ),
            },
        ).status_code
        == 400
    )

    # 5. Missing user row on reauthentication/options returns 404.
    ghost_user = provider.get_user_store().create_user("ghost@fluctara.test", "Ghost", "secret123")
    ghost_tok = create_token(ghost_user.id, get_auth_secret())
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        conn.execute("DELETE FROM users WHERE id = ?", (ghost_user.id,))
    assert (
        client.post(
            "/api/v1/auth/passkeys/reauthentication/options",
            headers={"Authorization": f"Bearer {ghost_tok}"},
        ).status_code
        == 404
    )


def test_discoverable_requires_user_handle_while_hinted_allows_omission(tmp_path: Path) -> None:
    """Discoverable assertions require userHandle; hinted ceremonies keep it optional."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)

    # Discoverable sign-in with None or empty userHandle MUST fail closed with 401.
    for omitted in (None, ""):
        disc = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
        res = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": disc["ceremony_token"],
                "credential": _authentication_credential(
                    disc["options"], key1, cred1, sign_count=1, user_handle=omitted
                ),
            },
        )
        assert res.status_code == 401

    # Email-hinted sign-in without userHandle succeeds (pre-identified user).
    hinted = client.post(
        "/api/v1/auth/passkeys/authentication/options",
        json={"email": "nova@fluctara.test"},
    ).json()
    res_hinted = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": hinted["ceremony_token"],
            "credential": _authentication_credential(
                hinted["options"], key1, cred1, sign_count=1, user_handle=None
            ),
        },
    )
    assert res_hinted.status_code == 200
    assert res_hinted.json()["user"]["id"] == user_id

    # Discoverable sign-in WITH exact matching userHandle succeeds.
    disc_ok = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
    res_disc = client.post(
        "/api/v1/auth/passkeys/authentication/verify",
        json={
            "ceremony_token": disc_ok["ceremony_token"],
            "credential": _authentication_credential(
                disc_ok["options"],
                key1,
                cred1,
                sign_count=2,
                user_handle=_b64(user_id.encode("utf-8")),
            ),
        },
    )
    assert res_disc.status_code == 200


def test_atomic_passkey_recovery_rollback_and_idempotent_durable_handoff(tmp_path: Path) -> None:
    """Failed recovery insert rolls back token and epochs; handoff drains idempotently."""
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)

    snap_before = provider.get_user_store().session_identity_snapshot(user_id)
    assert snap_before is not None
    epoch_before = snap_before[1]
    pk_epoch_before = provider.get_passkey_store().security_epoch(user_id)

    rec_tok = provider.get_email_verification_store().issue(
        user_id=user_id, email="nova@fluctara.test", purpose=PASSKEY_RECOVERY_PURPOSE
    )
    # 1. Duplicate credential insertion MUST fail 409 and roll back token consumption + both epochs!
    rec_opts = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok.raw_token},
    ).json()
    dup = client.post(
        "/api/v1/auth/passkeys/recovery/verify",
        json={
            "email": "nova@fluctara.test",
            "token": rec_tok.raw_token,
            "ceremony_token": rec_opts["ceremony_token"],
            "credential": _registration_credential(rec_opts["options"], key1, cred1),
            "label": "Duplicate",
        },
    )
    assert dup.status_code == 409
    snap_after_dup = provider.get_user_store().session_identity_snapshot(user_id)
    assert snap_after_dup is not None
    assert snap_after_dup[1] == epoch_before
    assert provider.get_passkey_store().security_epoch(user_id) == pk_epoch_before
    assert (
        provider.get_email_verification_store().is_valid(
            raw_token=rec_tok.raw_token,
            user_id=user_id,
            email="nova@fluctara.test",
            purpose=PASSKEY_RECOVERY_PURPOSE,
        )
        is True
    )

    # 2. Same recovery link still completes cleanly with a fresh replacement credential.
    rec_opts2 = client.post(
        "/api/v1/auth/passkeys/recovery/options",
        json={"email": "nova@fluctara.test", "token": rec_tok.raw_token},
    ).json()
    new_key = ec.generate_private_key(ec.SECP256R1())
    ok = client.post(
        "/api/v1/auth/passkeys/recovery/verify",
        json={
            "email": "nova@fluctara.test",
            "token": rec_tok.raw_token,
            "ceremony_token": rec_opts2["ceremony_token"],
            "credential": _registration_credential(rec_opts2["options"], new_key, b"atomic-repl"),
            "label": "Replacement Key",
        },
    )
    assert ok.status_code == 200
    snap_after_ok = provider.get_user_store().session_identity_snapshot(user_id)
    assert snap_after_ok is not None
    assert snap_after_ok[1] == epoch_before + 1
    assert provider.get_passkey_store().security_epoch(user_id) == pk_epoch_before + 1

    # 3. Durable handoff row exists and repeated drainer runs are strictly idempotent.
    with closing(sqlite3.connect(tmp_path / "auth.db")) as conn, conn:
        row = conn.execute(
            "SELECT token_id, refresh_revoked_at, alert_queued_at "
            "FROM passkey_recovery_handoffs WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        assert row is not None
        assert row[1] is not None and row[2] is not None
        # Simulate crash between commit and handoff completion by clearing completion timestamps.
        conn.execute(
            "UPDATE passkey_recovery_handoffs "
            "SET refresh_revoked_at = NULL, alert_queued_at = NULL WHERE token_id = ?",
            (row[0],),
        )
        conn.commit()

    from fluctara.api.v1.auth import (
        _account_recovery_flow,
        _refresh_store,
        _security_notification_flow,
    )

    drained = _account_recovery_flow().drain_passkey_recovery_handoffs(
        refresh_store=_refresh_store(),
        security_notifications=_security_notification_flow(),
        user_id=user_id,
    )
    assert drained == 1
    assert (
        _account_recovery_flow().drain_passkey_recovery_handoffs(
            refresh_store=_refresh_store(),
            security_notifications=_security_notification_flow(),
            user_id=user_id,
        )
        == 0
    )
    with closing(sqlite3.connect(mail_db)) as mconn, mconn:
        alert_count = mconn.execute(
            "SELECT COUNT(*) FROM mail_outbox WHERE template_key = 'security.passkey_recovered'"
        ).fetchone()[0]
    assert alert_count == 1


def test_orm_tenant_membership_enforces_mds3_and_survives_mid_ceremony_removal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Authoritative ORMTenantStore membership enforces MDS3 independently of preferences."""
    from fluctara.db.engine import get_session, init_db
    from fluctara.multitenant.orm_tenants import ORMTenantStore

    leaf_key, leaf_der, ca_der = _build_attestation_chain(_CERTIFIED_AAGUID)
    mds_file = tmp_path / "mds3_orm.json"
    mds_doc: dict[str, Any] = {
        "no": 2,
        "nextUpdate": "2099-12-31",
        "entries": [
            {
                "aaguid": _CERTIFIED_AAGUID,
                "statusReports": [{"status": "FIDO_CERTIFIED_L2", "effectiveDate": "2025-01-01"}],
                "metadataStatement": {
                    "description": "ORM Clinical Key",
                    "attestationRootCertificates": [base64.b64encode(ca_der).decode("ascii")],
                },
            }
        ],
    }
    mds_file.write_text(json.dumps(mds_doc), encoding="utf-8")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", str(mds_file))
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "clinical")
    orm_db_path = tmp_path / "orm.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(orm_db_path))
    init_db(sqlite_url_for_path(orm_db_path))

    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    user_id, key1, cred1 = _signup_passkey_only(client, mail_db)

    # Create authoritative ORM tenant whose config designates attestation_profile = "clinical".
    db = get_session()
    try:
        t_store = ORMTenantStore(db=db)
        tenant = t_store.create_tenant("Zurich Lab", owner_id=user_id)
        t_store.set_tenant_config(str(tenant["tenant_id"]), {"attestation_profile": "clinical"})

        auth_opts = client.post("/api/v1/auth/passkeys/authentication/options", json={}).json()
        signed = client.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": auth_opts["ceremony_token"],
                "credential": _authentication_credential(
                    auth_opts["options"],
                    key1,
                    cred1,
                    sign_count=1,
                    user_handle=_b64(user_id.encode("utf-8")),
                ),
            },
        )
        assert signed.status_code == 200
        bearer = {"Authorization": f"Bearer {signed.json()['token']}"}

        reauth = client.post(
            "/api/v1/auth/passkeys/reauthentication/options", headers=bearer
        ).json()
        reg_opts = client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers=bearer,
            json={
                "reauth_ceremony_token": reauth["ceremony_token"],
                "reauth_credential": _authentication_credential(
                    reauth["options"], key1, cred1, sign_count=2
                ),
            },
        ).json()
        assert reg_opts["options"]["attestation"] == "direct"

        # Even if tenant is deleted before verify, ceremony-bound mds3_enforced stays enforced!
        t_store.delete_tenant(str(tenant["tenant_id"]))
        assert (
            client.post(
                "/api/v1/auth/passkeys/registration/verify",
                headers=bearer,
                json={
                    "ceremony_token": reg_opts["ceremony_token"],
                    "credential": _registration_credential(
                        reg_opts["options"],
                        ec.generate_private_key(ec.SECP256R1()),
                        b"unattested-after-delete",
                    ),
                },
            ).status_code
            == 403
        )

        # Re-add tenant and verify real X.509 packed attestation succeeds cleanly.
        tenant2 = t_store.create_tenant("Zurich Lab 2", owner_id=user_id)
        t_store.set_tenant_config(str(tenant2["tenant_id"]), {"attestation_profile": "clinical"})
        reauth2 = client.post(
            "/api/v1/auth/passkeys/reauthentication/options", headers=bearer
        ).json()
        reg_opts2 = client.post(
            "/api/v1/auth/passkeys/registration/options",
            headers=bearer,
            json={
                "reauth_ceremony_token": reauth2["ceremony_token"],
                "reauth_credential": _authentication_credential(
                    reauth2["options"], key1, cred1, sign_count=3
                ),
            },
        ).json()
        good_backup = _packed_registration_credential(
            reg_opts2["options"],
            ec.generate_private_key(ec.SECP256R1()),
            b"orm-clinical-backup",
            aaguid_str=_CERTIFIED_AAGUID,
            attestation_key=leaf_key,
            leaf_der=leaf_der,
        )
        ok = client.post(
            "/api/v1/auth/passkeys/registration/verify",
            headers=bearer,
            json={
                "ceremony_token": reg_opts2["ceremony_token"],
                "credential": good_backup,
                "label": "ORM Hardware Key",
            },
        )
        assert ok.status_code == 201, ok.text
    finally:
        db.close()


def test_passkey_recovery_commits_on_mail_outage_and_lifespan_restart_drains_alert(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Committed recovery returns 200 on mail failure and drains alert after real restart."""
    from fluctara.mail.provider import get_mail_store, reset_mail_provider
    from fluctara.platform import user_store_provider as provider
    from fluctara.platform.account_recovery_service import PASSKEY_RECOVERY_PURPOSE

    auth_db = tmp_path / "auth.db"
    mail_db = tmp_path / "mail.db"
    monkeypatch.setenv("FLUCTARA_PASSKEY_RECOVERY_DRAIN_INTERVAL_SECONDS", "60")

    app1 = create_app()
    with TestClient(app1, base_url=_ORIGIN) as client:
        user_id, _key1, _cred1 = _signup_passkey_only(client, mail_db)
        rec_tok = provider.get_email_verification_store().issue(
            user_id=user_id,
            email="nova@fluctara.test",
            purpose=PASSKEY_RECOVERY_PURPOSE,
        )
        rec_opts = client.post(
            "/api/v1/auth/passkeys/recovery/options",
            json={"email": "nova@fluctara.test", "token": rec_tok.raw_token},
        )
        assert rec_opts.status_code == 200, rec_opts.text
        rec_data = rec_opts.json()
        key2 = ec.generate_private_key(ec.SECP256R1())

        # Induce temporary mail-store outage during verify_passkey_recovery.
        real_mail_store = get_mail_store()
        orig_enqueue = real_mail_store.enqueue_message

        def _failing_enqueue(*args: Any, **kwargs: Any) -> Any:
            raise sqlite3.OperationalError("simulated temporary mail store outage")

        monkeypatch.setattr(real_mail_store, "enqueue_message", _failing_enqueue)
        verify_resp = client.post(
            "/api/v1/auth/passkeys/recovery/verify",
            json={
                "email": "nova@fluctara.test",
                "token": rec_tok.raw_token,
                "ceremony_token": rec_data["ceremony_token"],
                "credential": _registration_credential(
                    rec_data["options"], key2, b"restart-new-cred"
                ),
                "label": "Recovered Key",
            },
        )
        # Committed recovery MUST reflect HTTP 200 even when post-commit alert enqueue defers.
        assert verify_resp.status_code == 200, verify_resp.text
        assert verify_resp.json()["recovered"] is True

        with closing(sqlite3.connect(auth_db)) as conn, conn:
            row = conn.execute(
                "SELECT refresh_revoked_at, alert_queued_at "
                "FROM passkey_recovery_handoffs WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        assert row is not None
        assert row[0] is not None
        assert row[1] is None

        monkeypatch.setattr(real_mail_store, "enqueue_message", orig_enqueue)

    # Simulate clean server restart with real lifespan enabled -> pending alert drains on startup.
    provider.reset_user_store()
    reset_mail_provider()
    app2 = create_app()
    with TestClient(app2, base_url=_ORIGIN) as client2:
        with closing(sqlite3.connect(auth_db)) as conn, conn:
            row2 = conn.execute(
                "SELECT refresh_revoked_at, alert_queued_at "
                "FROM passkey_recovery_handoffs WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        assert row2 is not None
        assert row2[0] is not None
        assert row2[1] is not None

        with closing(sqlite3.connect(mail_db)) as mconn, mconn:
            count1 = mconn.execute(
                "SELECT COUNT(*) FROM mail_outbox WHERE template_key = 'security.passkey_recovered'"
            ).fetchone()[0]
        assert count1 == 1

        # Replacement passkey authenticates cleanly after restart.
        auth_opts = client2.post(
            "/api/v1/auth/passkeys/authentication/options",
            json={"email": "nova@fluctara.test"},
        )
        assert auth_opts.status_code == 200
        auth_ver = client2.post(
            "/api/v1/auth/passkeys/authentication/verify",
            json={
                "ceremony_token": auth_opts.json()["ceremony_token"],
                "credential": _authentication_credential(
                    auth_opts.json()["options"], key2, b"restart-new-cred", sign_count=1
                ),
            },
        )
        assert auth_ver.status_code == 200, auth_ver.text

    # Subsequent restart is strictly idempotent (zero duplicate alerts).
    provider.reset_user_store()
    reset_mail_provider()
    app3 = create_app()
    with TestClient(app3, base_url=_ORIGIN):
        with closing(sqlite3.connect(mail_db)) as mconn, mconn:
            count2 = mconn.execute(
                "SELECT COUNT(*) FROM mail_outbox WHERE template_key = 'security.passkey_recovered'"
            ).fetchone()[0]
        assert count2 == 1


def test_recovery_fails_closed_while_tenant_lookup_is_broken_and_keeps_the_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, orm_tenant_storage: OrmTenantStorage
) -> None:
    """A broken tenant lookup refuses both recovery steps with 503 and consumes nothing.

    Passkey-only signup, the recovery mail from the real outbox, both recovery
    ceremony steps and the replacement credential all run through the real app.
    After the ORM tables are back, the same mailed token completes recovery.
    """
    client = TestClient(create_app(), base_url=_ORIGIN)
    mail_db = tmp_path / "mail.db"
    _signup_passkey_only(client, mail_db)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "clinical")
    requested = client.post(
        "/api/v1/auth/passkeys/recovery/request", json={"email": "nova@fluctara.test"}
    )
    assert requested.status_code == 202
    token = _latest_token_from_mail(mail_db, "account.passkey_recovery")
    recovery = {"email": "nova@fluctara.test", "token": token}

    orm_tenant_storage.break_tenant_lookup()
    refused_start = client.post("/api/v1/auth/passkeys/recovery/options", json=recovery)
    assert refused_start.status_code == 503
    assert refused_start.json()["detail"] == "Passkey tenant attestation policy is unavailable"

    orm_tenant_storage.restore()
    started = client.post("/api/v1/auth/passkeys/recovery/options", json=recovery)
    assert started.status_code == 200, started.text
    orm_tenant_storage.break_tenant_lookup()
    refused_verify = client.post(
        "/api/v1/auth/passkeys/recovery/verify",
        json={
            **recovery,
            "ceremony_token": started.json()["ceremony_token"],
            "credential": _registration_credential(
                started.json()["options"], ec.generate_private_key(ec.SECP256R1()), b"pk-refused"
            ),
            "label": "Refused phone",
        },
    )
    assert refused_verify.status_code == 503

    orm_tenant_storage.restore()
    restarted = client.post("/api/v1/auth/passkeys/recovery/options", json=recovery)
    assert restarted.status_code == 200, restarted.text
    recovered = client.post(
        "/api/v1/auth/passkeys/recovery/verify",
        json={
            **recovery,
            "ceremony_token": restarted.json()["ceremony_token"],
            "credential": _registration_credential(
                restarted.json()["options"],
                ec.generate_private_key(ec.SECP256R1()),
                b"pk-recovered-after-restore",
            ),
            "label": "Recovered phone",
        },
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["recovered"] is True
