# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline MDS3 fail-closed parsing, envelope and x5c unit tests
"""Fail-closed parsing, signed-envelope checks and x5c extraction for offline FIDO2 MDS3.

Every document here is real JSON on disk, every signature is made with a real
key, and every attestation object is real CBOR parsed by the WebAuthn library.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

from fluctara.platform.passkey_aaguid import PasskeyAttestationPolicyError
from fluctara.platform.passkey_mds3 import (
    MDS3AuthenticatorEntry,
    evaluate_mds3_attestation,
    extract_attestation_x5c,
    load_mds3_entries,
    reset_mds3_high_water_cache,
)

_AAGUID = "2fc0579f-8113-47ea-b116-bb5a8db9202a"
_ROOT_B64 = base64.b64encode(b"sample-der-cert-bytes").decode("ascii")
_ROOT_PEM = b"-----BEGIN CERTIFICATE-----\nc2FtcGxl\n-----END CERTIFICATE-----\n"


def _payload(**entry_overrides: object) -> dict[str, Any]:
    """Return a minimal valid MDS3 payload whose single entry takes ``entry_overrides``."""
    entry: dict[str, object] = {
        "aaguid": _AAGUID,
        "statusReports": [{"status": "FIDO_CERTIFIED_L1", "effectiveDate": "2025-01-01"}],
        "metadataStatement": {
            "description": "Fail-closed Token",
            "attestationRootCertificates": [_ROOT_B64],
        },
    }
    entry.update(entry_overrides)
    return {"no": 1, "nextUpdate": "2099-12-31", "entries": [entry]}


def _write(tmp_path: Path, document: object) -> Path:
    """Write ``document`` as the offline MDS3 file and clear the anti-rollback cache."""
    reset_mds3_high_water_cache()
    path = tmp_path / "mds3.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _canonical(payload: dict[str, Any]) -> bytes:
    """Encode ``payload`` the way the MDS3 envelope verifier canonicalises it."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _b64url(raw: bytes) -> str:
    """Return unpadded base64url text for ``raw``."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _public_pem(
    key: ec.EllipticCurvePrivateKey | rsa.RSAPrivateKey | ed25519.Ed25519PrivateKey,
) -> bytes:
    """Return the SubjectPublicKeyInfo PEM of ``key``'s public half."""
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def _attestation_object(fmt: str, att_stmt: dict[str, object]) -> bytes:
    """Return a CBOR attestation object with ``fmt``, ``att_stmt`` and minimal auth data."""
    auth_data = hashlib.sha256(b"app.fluctara.test").digest() + bytes([0x01]) + bytes(4)
    return bytes(cbor2.dumps({"fmt": fmt, "attStmt": att_stmt, "authData": auth_data}))


def _safetynet_response(header: bytes) -> bytes:
    """Return a three-part compact JWS whose protected header is ``header``."""
    return b".".join([_b64url(header).encode("ascii"), b"cGF5bG9hZA", b"c2ln"])


@pytest.mark.parametrize(
    ("document", "match"),
    [
        (
            {"no": 1, "nextUpdate": "2099-13-45", "entries": []},
            "nextUpdate is not a valid ISO date",
        ),
        (_payload(statusReports=["FIDO_CERTIFIED_L1"]), "status report must be an object"),
        (
            _payload(
                statusReports=[{"status": "FIDO_CERTIFIED_L1", "effectiveDate": "2999-01-01"}]
            ),
            "no effective status report",
        ),
        ({"no": 1, "nextUpdate": "2099-12-31", "entries": {}}, "must contain an entries list"),
        (
            _payload(metadataStatement={"attestationRootCertificates": _ROOT_B64}),
            "attestationRootCertificates must be a list",
        ),
    ],
    ids=[
        "impossible-date",
        "report-not-object",
        "only-future-reports",
        "entries-not-list",
        "roots-not-list",
    ],
)
def test_malformed_mds3_documents_fail_closed(
    tmp_path: Path, document: dict[str, Any], match: str
) -> None:
    """A malformed date, status report, entries list or root list refuses the whole file."""
    with pytest.raises(PasskeyAttestationPolicyError, match=match):
        load_mds3_entries(_write(tmp_path, document))


def test_unsigned_document_is_refused_once_a_verification_key_is_configured(
    tmp_path: Path,
) -> None:
    """A configured HMAC key or signing key makes a bare, unsigned document unacceptable.

    Reloading the same sequence number is accepted and leaves the high-water mark as is.
    """
    path = _write(tmp_path, _payload())
    first = load_mds3_entries(path)
    assert load_mds3_entries(path) == first
    assert _AAGUID in first
    with pytest.raises(PasskeyAttestationPolicyError, match="Signed offline MDS3 envelope"):
        load_mds3_entries(path, hmac_key=b"offline-key")
    with pytest.raises(PasskeyAttestationPolicyError, match="Signed offline MDS3 envelope"):
        load_mds3_entries(path, public_key_pem=_public_pem(ed25519.Ed25519PrivateKey.generate()))


def test_malformed_or_unconfigured_envelopes_fail_closed(tmp_path: Path) -> None:
    """Envelope shape, missing keys, bad signature encoding and a bad PEM key all refuse."""
    payload = _payload()
    ed_pem = _public_pem(ed25519.Ed25519PrivateKey.generate())

    path = _write(
        tmp_path, {"payload": [payload], "signature_alg": "HMAC-SHA256", "signature": "00"}
    )
    with pytest.raises(PasskeyAttestationPolicyError, match="Malformed signed MDS3 envelope"):
        load_mds3_entries(path)

    path = _write(tmp_path, {"payload": payload, "signature_alg": "HMAC-SHA256", "signature": "00"})
    with pytest.raises(PasskeyAttestationPolicyError, match="HMAC verification key is not"):
        load_mds3_entries(path)

    path = _write(tmp_path, {"payload": payload, "signature_alg": "ED25519", "signature": "AAAA"})
    with pytest.raises(PasskeyAttestationPolicyError, match="signing public key is not"):
        load_mds3_entries(path)

    path = _write(tmp_path, {"payload": payload, "signature_alg": "ED25519", "signature": "a"})
    with pytest.raises(PasskeyAttestationPolicyError, match="Malformed MDS3 signature encoding"):
        load_mds3_entries(path, public_key_pem=ed_pem)

    path = _write(tmp_path, {"payload": payload, "signature_alg": "ED25519", "signature": "AAAA"})
    with pytest.raises(PasskeyAttestationPolicyError, match="Malformed MDS3 signing public key"):
        load_mds3_entries(path, public_key_pem=b"-----BEGIN PUBLIC KEY-----\nnot-a-key\n")


def test_es256_and_rs256_envelopes_verify_and_mismatches_refuse(tmp_path: Path) -> None:
    """ES256 and RS256 envelopes load; a foreign signature or key/algorithm mismatch refuses."""
    payload = _payload()
    canonical = _canonical(payload)
    ec_key = ec.generate_private_key(ec.SECP256R1())
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ec_sig = _b64url(ec_key.sign(canonical, ec.ECDSA(hashes.SHA256())))
    rsa_sig = _b64url(rsa_key.sign(canonical, padding.PKCS1v15(), hashes.SHA256()))

    path = _write(tmp_path, {"payload": payload, "signature_alg": "ES256", "signature": ec_sig})
    entries = load_mds3_entries(
        path, public_key_pem=_public_pem(ec_key), require_authenticated=True
    )
    assert entries[_AAGUID].description == "Fail-closed Token"

    path = _write(tmp_path, {"payload": payload, "signature_alg": "rs256", "signature": rsa_sig})
    entries = load_mds3_entries(
        path, public_key_pem=_public_pem(rsa_key), require_authenticated=True
    )
    assert entries[_AAGUID].is_certified is True

    foreign = _b64url(ec_key.sign(_canonical(_payload(aaguid=None)), ec.ECDSA(hashes.SHA256())))
    path = _write(tmp_path, {"payload": payload, "signature_alg": "ES256", "signature": foreign})
    with pytest.raises(PasskeyAttestationPolicyError, match="asymmetric signature verification"):
        load_mds3_entries(path, public_key_pem=_public_pem(ec_key))

    path = _write(tmp_path, {"payload": payload, "signature_alg": "ES256", "signature": rsa_sig})
    with pytest.raises(PasskeyAttestationPolicyError, match=r"Unsupported .* \(ES256\)"):
        load_mds3_entries(path, public_key_pem=_public_pem(rsa_key))

    path = _write(tmp_path, {"payload": payload, "signature_alg": "PS256", "signature": rsa_sig})
    with pytest.raises(PasskeyAttestationPolicyError, match=r"Unsupported .* \(PS256\)"):
        load_mds3_entries(path, public_key_pem=_public_pem(rsa_key))


def test_extract_attestation_x5c_reads_statement_and_safetynet_chains() -> None:
    """The x5c chain comes from ``attStmt`` or a SafetyNet JWS header, else is empty."""
    leaf, root = b"leaf-der", b"root-der"
    assert extract_attestation_x5c(_attestation_object("none", {})) == []
    packed = _attestation_object("packed", {"alg": -7, "sig": b"s", "x5c": [leaf, root]})
    assert extract_attestation_x5c(packed) == [leaf, root]
    assert extract_attestation_x5c(_attestation_object("packed", {"alg": -7, "sig": b"s"})) == []

    header = json.dumps(
        {"alg": "RS256", "x5c": [base64.b64encode(leaf).decode(), base64.b64encode(root).decode()]}
    ).encode("utf-8")
    safetynet = _attestation_object(
        "android-safetynet", {"ver": "1", "response": _safetynet_response(header)}
    )
    assert extract_attestation_x5c(safetynet) == [leaf, root]


@pytest.mark.parametrize(
    "response",
    [
        _safetynet_response(json.dumps({"alg": "RS256"}).encode("utf-8")),
        _safetynet_response(json.dumps({"alg": "RS256", "x5c": []}).encode("utf-8")),
        _safetynet_response(json.dumps(["x5c"]).encode("utf-8")),
        _safetynet_response(b"\xff\xfe not json"),
        _safetynet_response(b"{not json"),
        b"only.two",
        "text-not-bytes",
    ],
    ids=["no-x5c", "empty-x5c", "header-not-object", "not-utf8", "not-json", "two-parts", "text"],
)
def test_extract_attestation_x5c_returns_empty_for_unusable_safetynet_responses(
    response: bytes | str,
) -> None:
    """A SafetyNet response without a usable x5c header yields no chain, never a partial one."""
    attestation = _attestation_object("android-safetynet", {"ver": "1", "response": response})
    assert extract_attestation_x5c(attestation) == []


def test_unenforced_evaluation_without_chain_or_roots_is_unverified() -> None:
    """Optional mode reports unverified when either the x5c chain or the entry roots are missing."""
    certified = MDS3AuthenticatorEntry(
        aaguid=_AAGUID,
        description="Fail-closed Token",
        latest_status="FIDO_CERTIFIED_L1",
        root_certs_pem=(_ROOT_PEM,),
        is_certified=True,
    )
    rootless = MDS3AuthenticatorEntry(
        aaguid=_AAGUID,
        description="Rootless Token",
        latest_status="FIDO_CERTIFIED_L1",
        root_certs_pem=(),
        is_certified=True,
    )
    no_chain = evaluate_mds3_attestation(
        aaguid=_AAGUID,
        attestation_fmt="packed",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries={_AAGUID: certified},
        attestation_x5c=None,
    )
    assert (no_chain.enforced, no_chain.verified, no_chain.description) == (
        False,
        False,
        "Fail-closed Token",
    )
    no_roots = evaluate_mds3_attestation(
        aaguid=_AAGUID,
        attestation_fmt="packed",
        enforced=False,
        allowed_aaguids=frozenset(),
        entries={_AAGUID: rootless},
        attestation_x5c=[b"leaf-der"],
    )
    assert (no_roots.verified, no_roots.description) == (False, "Rootless Token")
