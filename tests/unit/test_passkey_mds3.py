# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline FIDO2 MDS3 & WebAuthn origin policy unit tests
"""Unit tests for offline FIDO2 MDS3 validation and native WebAuthn origin config."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
from webauthn.helpers.structs import AttestationFormat

from fluctara.config import (
    load_config,
    webauthn_allowed_aaguids,
    webauthn_allowed_origins,
    webauthn_default_tenant_profile,
    webauthn_mds3_hmac_key,
    webauthn_mds3_min_no,
    webauthn_mds3_policy_path,
    webauthn_mds3_policy_sha256,
    webauthn_mds3_public_key_pem,
    webauthn_mds3_required_tenants,
)
from fluctara.platform.passkey_aaguid import (
    ZERO_AAGUID,
    PasskeyAttestationPolicyError,
    normalise_aaguid,
)
from fluctara.platform.passkey_mds3 import (
    MDS3AuthenticatorEntry,
    PasskeyAttestationChainError,
    evaluate_mds3_attestation,
    load_mds3_entries,
    mds3_required_for_profile,
    mds3_root_certs_by_fmt,
    reset_mds3_high_water_cache,
)

_TEST_AAGUID = "2fc0579f-8113-47ea-b116-bb5a8db9202a"
_OTHER_AAGUID = "fa2b99dc-9e39-4257-8f92-4a30d23c4118"
_SAMPLE_DER_B64 = base64.b64encode(b"sample-der-cert-bytes").decode("ascii")


def _write_mds3(path: Path, payload: object) -> Path:
    """Write an offline MDS3 JSON document to ``path``."""
    reset_mds3_high_water_cache()
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _make_x509_pair(common_name: str) -> tuple[bytes, bytes, bytes]:
    """Create a real self-signed CA + leaf cert pair returning ``(ca_der, ca_pem, leaf_der)``."""
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{common_name} Root")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{common_name} Leaf")])
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_name)
        .issuer_name(ca_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    return (
        ca_cert.public_bytes(serialization.Encoding.DER),
        ca_cert.public_bytes(serialization.Encoding.PEM),
        leaf_cert.public_bytes(serialization.Encoding.DER),
    )


def test_normalise_aaguid_handles_empty_valid_and_invalid() -> None:
    """Normalise blank/valid AAGUID values and reject malformed strings."""
    assert normalise_aaguid(None) == ZERO_AAGUID
    assert normalise_aaguid("   ") == ZERO_AAGUID
    assert normalise_aaguid(_TEST_AAGUID.upper()) == _TEST_AAGUID
    with pytest.raises(PasskeyAttestationPolicyError, match="Invalid authenticator AAGUID"):
        normalise_aaguid("not-a-uuid")


def test_load_mds3_entries_parses_valid_and_skips_u2f_without_aaguid(tmp_path: Path) -> None:
    """Load certified entries, convert DER roots to PEM, and ignore non-AAGUID U2F entries."""
    mds_path = _write_mds3(
        tmp_path / "mds3.json",
        {
            "no": 12,
            "nextUpdate": "2099-12-31",
            "entries": [
                {"aaid": "1234#5678", "statusReports": [{"status": "FIDO_CERTIFIED"}]},
                {
                    "aaguid": _TEST_AAGUID.upper(),
                    "statusReports": [
                        {"status": "NOT_FIDO_CERTIFIED"},
                        {"status": "FIDO_CERTIFIED_L2"},
                    ],
                    "metadataStatement": {
                        "description": "Clinical Security Key",
                        "attestationRootCertificates": [_SAMPLE_DER_B64],
                    },
                },
            ],
        },
    )
    entries = load_mds3_entries(mds_path)
    assert list(entries) == [_TEST_AAGUID]
    entry = entries[_TEST_AAGUID]
    assert entry.description == "Clinical Security Key"
    assert entry.latest_status == "FIDO_CERTIFIED_L2"
    assert len(entry.root_certs_pem) == 1
    assert entry.root_certs_pem[0].startswith(b"-----BEGIN CERTIFICATE-----\n")


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ([], "entries list"),
        ({"entries": []}, "sequence 'no'"),
        ({"no": 1, "entries": []}, "nextUpdate"),
        ({"no": 1, "nextUpdate": "2000-01-01", "entries": []}, "expired"),
        ({"no": 1, "nextUpdate": "2099-12-31", "entries": ["bad"]}, "must be an object"),
        (
            {"no": 1, "nextUpdate": "2099-12-31", "entries": [{"aaguid": 123}]},
            "aaguid must be a string",
        ),
        ({"no": 1, "nextUpdate": "2099-12-31", "entries": [{"aaguid": ZERO_AAGUID}]}, "all-zero"),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [{"aaguid": _TEST_AAGUID, "statusReports": []}],
            },
            "status report",
        ),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [{"aaguid": _TEST_AAGUID, "statusReports": [{"status": " "}]}],
            },
            "non-empty status",
        ),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [
                    {
                        "aaguid": _TEST_AAGUID,
                        "statusReports": [{"status": "FIDO_CERTIFIED"}],
                        "metadataStatement": "bad",
                    }
                ],
            },
            "metadataStatement",
        ),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [
                    {
                        "aaguid": _TEST_AAGUID,
                        "statusReports": [{"status": "FIDO_CERTIFIED"}],
                        "metadataStatement": {"attestationRootCertificates": [42]},
                    }
                ],
            },
            "must be strings",
        ),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [
                    {
                        "aaguid": _TEST_AAGUID,
                        "statusReports": [{"status": "FIDO_CERTIFIED"}],
                        "metadataStatement": {"attestationRootCertificates": ["   "]},
                    }
                ],
            },
            "Empty MDS3",
        ),
        (
            {
                "no": 1,
                "nextUpdate": "2099-12-31",
                "entries": [
                    {
                        "aaguid": _TEST_AAGUID,
                        "statusReports": [{"status": "FIDO_CERTIFIED"}],
                        "metadataStatement": {"attestationRootCertificates": ["%%%not-b64%%%"]},
                    }
                ],
            },
            "Malformed base64",
        ),
    ],
)
def test_load_mds3_entries_rejects_corrupt_schema(
    tmp_path: Path, payload: object, match: str
) -> None:
    """Reject malformed offline MDS3 catalogue entries fail-closed."""
    mds_path = _write_mds3(tmp_path / "bad.json", payload)
    with pytest.raises(PasskeyAttestationPolicyError, match=match):
        load_mds3_entries(mds_path)


def test_load_mds3_entries_rejects_missing_and_invalid_json(tmp_path: Path) -> None:
    """Fail closed when the configured MDS3 file is missing or not valid JSON."""
    with pytest.raises(PasskeyAttestationPolicyError, match="Unable to read"):
        load_mds3_entries(tmp_path / "absent.json")
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not-json", encoding="utf-8")
    with pytest.raises(PasskeyAttestationPolicyError, match="not valid JSON"):
        load_mds3_entries(corrupt)


def test_mds3_required_for_profile_and_root_cert_collection() -> None:
    """Match tenant profiles case-insensitively and skip revoked root certificates."""
    assert mds3_required_for_profile("clinical", frozenset()) is False
    assert mds3_required_for_profile(None, frozenset({"*"})) is True
    assert mds3_required_for_profile(None, frozenset({"clinical"})) is False
    assert mds3_required_for_profile(" Clinical ", frozenset({"clinical", "research"})) is True
    assert mds3_required_for_profile("consumer", frozenset({"clinical", "research"})) is False

    assert mds3_root_certs_by_fmt(None) is None
    assert mds3_root_certs_by_fmt({}) is None
    pem = b"-----BEGIN CERTIFICATE-----\nAA==\n-----END CERTIFICATE-----\n"
    entries = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Key A",
            latest_status="FIDO_CERTIFIED_L2",
            root_certs_pem=(pem, pem),
            is_certified=True,
        ),
        _OTHER_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_OTHER_AAGUID,
            description="Revoked Key",
            latest_status="REVOKED",
            root_certs_pem=(b"revoked-cert",),
            is_revoked=True,
            revocation_status="REVOKED",
        ),
    }
    by_fmt = mds3_root_certs_by_fmt(entries, aaguid=_TEST_AAGUID)
    assert by_fmt is not None
    assert by_fmt[AttestationFormat.PACKED] == [pem]
    assert mds3_root_certs_by_fmt(entries, aaguid=_OTHER_AAGUID) is None

    no_cert_entries = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Certless",
            latest_status="FIDO_CERTIFIED",
            root_certs_pem=(),
            is_certified=True,
        )
    }
    assert mds3_root_certs_by_fmt(no_cert_entries) is None


def test_evaluate_mds3_attestation_optional_and_enforced_paths() -> None:
    """Enforce per-AAGUID X.509 trust chains and reject self-attestation or rootless entries."""
    _ca_a_der, ca_a_pem, leaf_a_der = _make_x509_pair("Vendor A")
    _ca_b_der, ca_b_pem, leaf_b_der = _make_x509_pair("Vendor B")
    certified = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Certified Token A",
            latest_status="FIDO_CERTIFIED_L2",
            root_certs_pem=(ca_a_pem,),
            is_certified=True,
        ),
        _OTHER_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_OTHER_AAGUID,
            description="Certified Token B",
            latest_status="FIDO_CERTIFIED_L2",
            root_certs_pem=(ca_b_pem,),
            is_certified=True,
        ),
    }

    # Unenforced mode: none/self-attestation/wrong-chain never claim verified=True.
    none_eval = evaluate_mds3_attestation(
        aaguid=ZERO_AAGUID,
        attestation_fmt="none",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries=certified,
    )
    assert none_eval.verified is False
    assert none_eval.enforced is False

    self_att_optional = evaluate_mds3_attestation(
        aaguid=_TEST_AAGUID,
        attestation_fmt="packed",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries=certified,
        attestation_x5c=[],
    )
    assert self_att_optional.verified is False

    cross_aaguid_optional = evaluate_mds3_attestation(
        aaguid=_TEST_AAGUID,
        attestation_fmt="packed",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries=certified,
        attestation_x5c=[leaf_b_der],
    )
    assert cross_aaguid_optional.verified is False

    attested_optional = evaluate_mds3_attestation(
        aaguid=_TEST_AAGUID,
        attestation_fmt="packed",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries=certified,
        attestation_x5c=[leaf_a_der],
    )
    assert attested_optional.verified is True
    assert attested_optional.description == "Certified Token A"

    # Enforced mode requires direct attestation, x5c, MDS3 roots, and per-AAGUID chain.
    with pytest.raises(PasskeyAttestationPolicyError, match="Direct authenticator"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="none",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID}),
            entries=certified,
            attestation_x5c=[leaf_a_der],
        )
    with pytest.raises(PasskeyAttestationPolicyError, match="self-attestation"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID}),
            entries=certified,
            attestation_x5c=[],
        )
    with pytest.raises(PasskeyAttestationPolicyError, match="Authenticated offline MDS3"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID}),
            entries=None,
            attestation_x5c=[leaf_a_der],
        )
    with pytest.raises(PasskeyAttestationPolicyError, match="allow-list"):
        evaluate_mds3_attestation(
            aaguid=_OTHER_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID}),
            entries=certified,
            attestation_x5c=[leaf_b_der],
        )
    with pytest.raises(PasskeyAttestationPolicyError, match="absent from"):
        evaluate_mds3_attestation(
            aaguid="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset(),
            entries=certified,
            attestation_x5c=[leaf_a_der],
        )
    # Cross-AAGUID root substitution fails chain validation even when CA B is in MDS3.
    with pytest.raises(PasskeyAttestationChainError, match="does not anchor"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID, _OTHER_AAGUID}),
            entries=certified,
            attestation_x5c=[leaf_b_der],
        )
    rootless_entries = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Rootless",
            latest_status="FIDO_CERTIFIED_L2",
            root_certs_pem=(),
            is_certified=True,
        )
    }
    with pytest.raises(PasskeyAttestationPolicyError, match="lacks attestation root"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset(),
            entries=rootless_entries,
            attestation_x5c=[leaf_a_der],
        )
    revoked_entries = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Revoked",
            latest_status="ATTESTATION_KEY_COMPROMISE",
            root_certs_pem=(ca_a_pem,),
            is_revoked=True,
            revocation_status="ATTESTATION_KEY_COMPROMISE",
            is_certified=False,
        )
    }
    with pytest.raises(PasskeyAttestationPolicyError, match="revoked"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset(),
            entries=revoked_entries,
            attestation_x5c=[leaf_a_der],
        )
    uncertified_entries = {
        _TEST_AAGUID: MDS3AuthenticatorEntry(
            aaguid=_TEST_AAGUID,
            description="Uncertified",
            latest_status="NOT_FIDO_CERTIFIED",
            root_certs_pem=(ca_a_pem,),
            is_certified=False,
        )
    }
    with pytest.raises(PasskeyAttestationPolicyError, match="not FIDO-certified"):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset(),
            entries=uncertified_entries,
            attestation_x5c=[leaf_a_der],
        )

    ok_eval = evaluate_mds3_attestation(
        aaguid=_TEST_AAGUID,
        attestation_fmt="packed",
        enforced=True,
        allowed_aaguids=frozenset({_TEST_AAGUID}),
        entries=certified,
        attestation_x5c=[leaf_a_der],
    )
    assert ok_eval.verified is True
    assert ok_eval.enforced is True


def test_mds3_authenticated_envelopes_anti_rollback_and_status_report_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SHA-256, HMAC, Ed25519 envelopes, sequence anti-rollback, and effectiveDate rules."""
    payload: dict[str, Any] = {
        "no": 5,
        "nextUpdate": "2099-12-31",
        "entries": [
            {
                "aaguid": _TEST_AAGUID,
                "statusReports": [
                    {"status": "UPDATE_AVAILABLE", "effectiveDate": "2026-06-01"},
                    {"status": "FIDO_CERTIFIED_L2", "effectiveDate": "2025-01-01"},
                    {"status": "REVOKED", "effectiveDate": "2099-01-01"},
                ],
                "metadataStatement": {
                    "description": "Lifecycle Token",
                    "attestationRootCertificates": [_SAMPLE_DER_B64],
                },
            },
            {
                "aaguid": _OTHER_AAGUID,
                "statusReports": [
                    {"status": "FIDO_CERTIFIED_L1", "effectiveDate": "2024-01-01"},
                    {"status": "ATTESTATION_KEY_COMPROMISE", "effectiveDate": "2025-03-01"},
                    {"status": "UPDATE_AVAILABLE", "effectiveDate": "2026-01-01"},
                ],
                "metadataStatement": {
                    "description": "Compromised Token",
                    "attestationRootCertificates": [_SAMPLE_DER_B64],
                },
            },
        ],
    }
    # 1. Pinned SHA-256 + require_authenticated.
    raw_path = _write_mds3(tmp_path / "pinned.json", payload)
    digest = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    with pytest.raises(PasskeyAttestationPolicyError, match="authenticated SHA-256"):
        load_mds3_entries(raw_path, require_authenticated=True)
    with pytest.raises(PasskeyAttestationPolicyError, match="digest mismatch"):
        load_mds3_entries(raw_path, expected_sha256="0" * 64, require_authenticated=True)
    entries = load_mds3_entries(
        raw_path,
        expected_sha256=digest,
        as_of=dt.date(2026, 7, 1),
        require_authenticated=True,
    )
    # Future REVOKED ignored; out-of-order FIDO_CERTIFIED_L2 + UPDATE_AVAILABLE stays certified.
    assert entries[_TEST_AAGUID].is_certified is True
    assert entries[_TEST_AAGUID].is_revoked is False
    # Prior ATTESTATION_KEY_COMPROMISE persists even after later UPDATE_AVAILABLE!
    assert entries[_OTHER_AAGUID].is_revoked is True
    assert entries[_OTHER_AAGUID].revocation_status == "ATTESTATION_KEY_COMPROMISE"
    assert entries[_OTHER_AAGUID].is_certified is False

    # 2. Sequence anti-rollback via in-process high-water mark and min_no.
    payload_older = {**payload, "no": 4}
    raw_path.write_text(json.dumps(payload_older), encoding="utf-8")
    with pytest.raises(PasskeyAttestationPolicyError, match="rollback"):
        load_mds3_entries(raw_path)
    reset_mds3_high_water_cache()
    with pytest.raises(PasskeyAttestationPolicyError, match="rollback"):
        load_mds3_entries(raw_path, min_no=5)

    # 3. Signed HMAC-SHA256 & Ed25519 envelopes.
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    secret = b"offline-mds3-hmac-test-key"
    hmac_env = {
        "payload": payload,
        "signature_alg": "HMAC-SHA256",
        "signature": hmac.new(secret, canonical, hashlib.sha256).hexdigest(),
    }
    hmac_path = _write_mds3(tmp_path / "hmac.json", hmac_env)
    assert _TEST_AAGUID in load_mds3_entries(hmac_path, hmac_key=secret, require_authenticated=True)
    with pytest.raises(PasskeyAttestationPolicyError, match="HMAC signature"):
        load_mds3_entries(hmac_path, hmac_key=b"wrong-key", require_authenticated=True)

    ed_priv = ed25519.Ed25519PrivateKey.generate()
    ed_pub_pem = ed_priv.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    ed_sig = base64.urlsafe_b64encode(ed_priv.sign(canonical)).decode("ascii").rstrip("=")
    ed_path = _write_mds3(
        tmp_path / "ed.json", {"payload": payload, "signature_alg": "ED25519", "signature": ed_sig}
    )
    assert _TEST_AAGUID in load_mds3_entries(
        ed_path, public_key_pem=ed_pub_pem, require_authenticated=True
    )

    # 4. Config helpers fail closed on malformed inputs.
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", digest)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_HMAC_KEY", "secret-val")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_MIN_NO", "7")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "Clinical")
    pub_file = tmp_path / "mds_pub.pem"
    pub_file.write_bytes(ed_pub_pem)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PATH", str(pub_file))
    assert webauthn_mds3_policy_sha256() == digest
    assert webauthn_mds3_hmac_key() == b"secret-val"
    assert webauthn_mds3_min_no() == 7
    assert webauthn_default_tenant_profile() == "clinical"
    assert webauthn_mds3_public_key_pem() == ed_pub_pem
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", "short")
    with pytest.raises(RuntimeError, match="64-character"):
        webauthn_mds3_policy_sha256()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_MIN_NO", "0")
    with pytest.raises(RuntimeError, match=">= 1"):
        webauthn_mds3_min_no()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "bad profile!")
    with pytest.raises(RuntimeError, match="DEFAULT_TENANT_PROFILE"):
        webauthn_default_tenant_profile()


def test_mds3_config_unescapes_an_inline_pem_and_refuses_a_non_integer_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An inline PEM keeps env-file newlines and wins over a path; a non-integer floor fails."""
    monkeypatch.setenv(
        "FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PEM",
        "-----BEGIN PUBLIC KEY-----\\nAAAA\\n-----END PUBLIC KEY-----",
    )
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PATH", "/nonexistent/never-read.pem")
    assert webauthn_mds3_public_key_pem() == (
        b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----"
    )
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_MIN_NO", "seven")
    with pytest.raises(RuntimeError, match="positive integer"):
        webauthn_mds3_min_no()


def test_webauthn_native_allowed_origins_and_mds3_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate RP-bound native origin allow-lists and MDS3 environment settings."""
    apk_hash = (
        base64.urlsafe_b64encode(hashlib.sha256(b"apk-cert").digest()).decode("ascii").rstrip("=")
    )
    android_origin = f"android:apk-key-hash:{apk_hash}"
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://app.fluctara.test")
    monkeypatch.setenv(
        "FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS",
        f" https://app.fluctara.test/ , , https://desktop.fluctara.test , {android_origin} ",
    )
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", "/etc/fluctara/mds3.json")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "Clinical, research ")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", f"{_TEST_AAGUID.upper()}, ")

    assert webauthn_allowed_origins() == [
        "https://app.fluctara.test",
        "https://desktop.fluctara.test",
        android_origin,
    ]
    assert webauthn_mds3_policy_path() == "/etc/fluctara/mds3.json"
    assert webauthn_mds3_required_tenants() == frozenset({"clinical", "research"})
    assert webauthn_allowed_aaguids() == frozenset({_TEST_AAGUID})
    cfg = load_config()
    assert cfg.webauthn_allowed_origins == (
        "https://app.fluctara.test",
        "https://desktop.fluctara.test",
        android_origin,
    )
    assert cfg.webauthn_allowed_aaguids == frozenset({_TEST_AAGUID})


@pytest.mark.parametrize(
    ("env_name", "value", "match"),
    [
        ("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", "android:apk-key-hash:short", "android:apk-key-hash"),
        ("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", "https://evil.other.test", "RP ID"),
        ("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", "http://desktop.fluctara.test", "HTTPS"),
        ("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", "https://app.fluctara.test/path", "absolute origin"),
        ("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", "bad-uuid", "valid UUID"),
        ("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", ZERO_AAGUID, "all-zero"),
    ],
)
def test_invalid_native_origins_and_aaguid_config_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    env_name: str,
    value: str,
    match: str,
) -> None:
    """Reject malformed native host origins and AAGUID allow-lists fail-closed."""
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://app.fluctara.test")
    monkeypatch.setenv(env_name, value)
    with pytest.raises(RuntimeError, match=match):
        load_config()


def test_localhost_origin_rejected_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject localhost origins when production mode is active."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.test")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "http://localhost")
    with pytest.raises(RuntimeError, match="RP ID"):
        webauthn_allowed_origins()


def test_mds3_allowlist_only_mode_and_store_recovery_edge_cases(tmp_path: Path) -> None:
    """Cover allow-list-only MDS3 evaluation, legacy migration, and recovery edges."""
    import sqlite3
    from datetime import UTC, datetime, timedelta

    from fluctara.mail.service import MailService
    from fluctara.mail.sqlite_store import SQLiteMailStore
    from fluctara.platform.account_recovery_service import (
        PASSKEY_RECOVERY_PURPOSE,
        AccountRecoveryFlow,
    )
    from fluctara.platform.email_verification_store import EmailVerificationStore
    from fluctara.platform.passkey_store import PasskeyStore
    from fluctara.platform.store import UserStore

    # Allow-list only (entries=None) MUST fail closed without MDS3 metadata and X.509 roots.
    with pytest.raises(
        PasskeyAttestationPolicyError, match="self-attestation|Authenticated offline MDS3"
    ):
        evaluate_mds3_attestation(
            aaguid=_TEST_AAGUID,
            attestation_fmt="packed",
            enforced=True,
            allowed_aaguids=frozenset({_TEST_AAGUID}),
            entries=None,
        )

    # Legacy SQLite passkey schema migration adds attestation and metadata columns.
    legacy_db = tmp_path / "legacy_pk.db"
    with closing(sqlite3.connect(legacy_db)) as conn, conn:
        conn.execute(
            "CREATE TABLE passkey_credentials ("
            "credential_id BLOB PRIMARY KEY, user_id TEXT NOT NULL, public_key BLOB NOT NULL, "
            "sign_count INTEGER NOT NULL, device_type TEXT NOT NULL, backed_up INTEGER NOT NULL, "
            "transports_json TEXT NOT NULL, label TEXT NOT NULL, created_at INTEGER NOT NULL, "
            "last_used_at INTEGER)"
        )
        conn.execute(
            "CREATE TABLE passkey_challenges ("
            "token_hash BLOB PRIMARY KEY, purpose TEXT NOT NULL, user_id TEXT, "
            "challenge BLOB NOT NULL, expires_at INTEGER NOT NULL, security_epoch INTEGER)"
        )
    migrated = PasskeyStore(legacy_db)
    tok_corrupt, _ = migrated.begin_challenge("authentication", None, now=100)
    tok_list, _ = migrated.begin_challenge("authentication", None, now=100)
    tok_int, _ = migrated.begin_challenge("authentication", None, now=100)
    with closing(sqlite3.connect(legacy_db)) as conn, conn:
        conn.execute(
            "UPDATE passkey_challenges SET metadata_json = '{bad' WHERE token_hash = ?",
            (hashlib.sha256(tok_corrupt.encode()).digest(),),
        )
        conn.execute(
            "UPDATE passkey_challenges SET metadata_json = '[]' WHERE token_hash = ?",
            (hashlib.sha256(tok_list.encode()).digest(),),
        )
        conn.execute(
            "UPDATE passkey_challenges SET metadata_json = X'ff' WHERE token_hash = ?",
            (hashlib.sha256(tok_int.encode()).digest(),),
        )
    assert migrated.consume_challenge(tok_corrupt, "authentication", now=101) is None
    assert migrated.consume_challenge(tok_list, "authentication", now=101) is None
    assert migrated.consume_challenge(tok_int, "authentication", now=101) is None
    with pytest.raises(ValueError, match="attestation format"):
        migrated.add_credential(
            credential_id=b"c-bad-fmt",
            user_id="u1",
            public_key=b"pk",
            sign_count=0,
            device_type="single_device",
            backed_up=False,
            transports=["internal"],
            label="Key",
            attestation_fmt="   ",
        )
    migrated.close()

    # UserStore passkey-only edge cases: bad uid, reserved email, duplicate email, unknown rotate.
    users = UserStore(tmp_path / "users.db")
    with pytest.raises(ValueError, match="Invalid user identifier"):
        users.create_passkey_user("a@example.test", "A", user_id="")
    first = users.create_passkey_user("first@example.test", "First", email_verified=True)
    with pytest.raises(ValueError, match="Email already exists"):
        users.create_passkey_user("first@example.test", "Dup")
    # Reserve an address via a confirmed email change so create_passkey_user hits email_is_reserved.
    issued_change = users.request_email_change(first.id, "second@example.test")
    assert issued_change is not None
    assert (
        users.confirm_email_change(first.id, "second@example.test", issued_change.token) is not None
    )
    with pytest.raises(ValueError, match="unavailable"):
        users.create_passkey_user("first@example.test", "Reserved")
    assert users.rotate_security_epoch("nonexistent-user") is None

    # EmailVerificationStore.is_valid mismatch and AccountRecoveryFlow throttling.
    ev_store = EmailVerificationStore(tmp_path / "users.db")
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    mail_service = MailService(mail_store)
    flow = AccountRecoveryFlow(
        user_store=users,
        token_store=ev_store,
        mail_store=mail_store,
        mail_service=mail_service,
    )
    issued = ev_store.issue(
        user_id=first.id, email="second@example.test", purpose=PASSKEY_RECOVERY_PURPOSE
    )
    assert (
        ev_store.is_valid(
            raw_token=issued.raw_token,
            user_id=first.id,
            email="second@example.test",
            purpose="wrong_purpose",
        )
        is False
    )
    # Recent issue throttle (15 min) skips duplicate mail.
    flow.request_passkey_recovery(email="second@example.test")
    # Backdate tokens >15m ago and insert 3 inside 1h to hit _MAX_RESETS_PER_HOUR.
    older = (datetime.now(UTC) - timedelta(minutes=25)).isoformat()
    with closing(sqlite3.connect(tmp_path / "users.db")) as conn, conn:
        conn.execute("UPDATE email_verification_tokens SET created_at = ?", (older,))
    for _ in range(2):
        ev_store.issue(
            user_id=first.id, email="second@example.test", purpose=PASSKEY_RECOVERY_PURPOSE
        )
    with closing(sqlite3.connect(tmp_path / "users.db")) as conn, conn:
        conn.execute("UPDATE email_verification_tokens SET created_at = ?", (older,))
    flow.request_passkey_recovery(email="second@example.test")

    # consume_passkey_recovery: unknown email, bad token, and deleted user row.
    assert flow.consume_passkey_recovery(email="absent@example.test", raw_token="x" * 24) is None
    assert flow.consume_passkey_recovery(email="second@example.test", raw_token="bad" * 8) is None
    fresh_tok = ev_store.issue(
        user_id=first.id, email="second@example.test", purpose=PASSKEY_RECOVERY_PURPOSE
    )
    with closing(sqlite3.connect(tmp_path / "users.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER drop_user_after_consume AFTER UPDATE ON email_verification_tokens "
            "BEGIN DELETE FROM users WHERE id = NEW.user_id; END"
        )
    assert (
        flow.consume_passkey_recovery(email="second@example.test", raw_token=fresh_tok.raw_token)
        is None
    )
    users.close()
