# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline FIDO2 MDS3 authenticator metadata attestation policy
"""Offline FIDO2 MDS3 authenticator metadata validation for clinical and research tenants.

This module never performs outbound network requests. Deployments that require
hardware-backed or FIDO-certified authenticators supply a reviewed,
authenticated offline MDS3 BLOB artifact (verified via pinned SHA-256 digest,
HMAC-SHA256 envelope, or Ed25519/ECDSA/RSA detached/envelope signature) with
monotonic sequence anti-rollback (``no``) and expiry checks (``nextUpdate``).

Per WebAuthn Level 3 and FIDO MDS v3.1, attestation trust is evaluated against
the specific ``attestationRootCertificates`` bound to the authenticator's
verified AAGUID after evaluating all applicable ``statusReports``; self-
attestation (``packed`` without ``x5c``), ``none`` attestation, empty root
lists, and allow-list-only matches never assert verified attestation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import textwrap
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from webauthn.helpers import parse_attestation_object, validate_certificate_chain
from webauthn.helpers.exceptions import InvalidCertificateChain
from webauthn.helpers.structs import AttestationFormat

ZERO_AAGUID = "00000000-0000-0000-0000-000000000000"

APPROVED_ATTESTATION_FORMATS: frozenset[str] = frozenset(
    {
        "packed",
        "fido-u2f",
        "android-key",
        "android-safetynet",
        "tpm",
        "apple",
    }
)

REVOKED_MDS3_STATUSES: frozenset[str] = frozenset(
    {
        "REVOKED",
        "USER_VERIFICATION_BYPASS",
        "ATTESTATION_KEY_COMPROMISE",
        "USER_KEY_REMOTE_COMPROMISE",
        "USER_KEY_PHYSICAL_COMPROMISE",
    }
)

CERTIFIED_MDS3_STATUSES: frozenset[str] = frozenset(
    {
        "FIDO_CERTIFIED",
        "FIDO_CERTIFIED_L1",
        "FIDO_CERTIFIED_L1plus",
        "FIDO_CERTIFIED_L2",
        "FIDO_CERTIFIED_L2plus",
        "FIDO_CERTIFIED_L3",
        "FIDO_CERTIFIED_L3plus",
    }
)

_ROOT_CERT_FORMATS: tuple[AttestationFormat, ...] = (
    AttestationFormat.PACKED,
    AttestationFormat.FIDO_U2F,
    AttestationFormat.ANDROID_KEY,
    AttestationFormat.ANDROID_SAFETYNET,
    AttestationFormat.TPM,
    AttestationFormat.APPLE,
)

_HIGH_WATER_LOCK = threading.Lock()
_MDS3_HIGH_WATER_NO: dict[str, int] = {}


class PasskeyAttestationPolicyError(ValueError):
    """Raised when an authenticator fails configured FIDO2 MDS3 attestation policy."""


class PasskeyAttestationChainError(PasskeyAttestationPolicyError):
    """Raised when an authenticator's X.509 chain does not anchor to its AAGUID roots."""


@dataclass(frozen=True)
class MDS3StatusReport:
    """One parsed FIDO MDS3 status report entry with optional effective date."""

    status: str
    effective_date: date | None = None


@dataclass(frozen=True)
class MDS3AuthenticatorEntry:
    """One parsed offline FIDO2 MDS3 authenticator metadata entry."""

    aaguid: str
    description: str
    latest_status: str
    root_certs_pem: tuple[bytes, ...]
    status_reports: tuple[MDS3StatusReport, ...] = ()
    is_revoked: bool = False
    revocation_status: str | None = None
    is_certified: bool = False


@dataclass(frozen=True)
class MDS3PolicyEvaluation:
    """Result of evaluating one verified WebAuthn registration against MDS3 policy."""

    enforced: bool
    verified: bool
    aaguid: str
    description: str | None = None


def reset_mds3_high_water_cache() -> None:
    """Clear the process-local MDS3 sequence anti-rollback cache (for tests)."""
    with _HIGH_WATER_LOCK:
        _MDS3_HIGH_WATER_NO.clear()


def normalise_aaguid(raw: str | None) -> str:
    """Return a canonical lowercase UUID string for an authenticator AAGUID."""
    if raw is None or not raw.strip():
        return ZERO_AAGUID
    try:
        return str(uuid.UUID(raw.strip()))
    except ValueError as exc:
        raise PasskeyAttestationPolicyError("Invalid authenticator AAGUID") from exc


def _der_base64_to_pem(encoded: str) -> bytes:
    """Convert one base64-encoded DER X.509 certificate into PEM bytes."""
    compact = "".join(encoded.split())
    if not compact:
        raise PasskeyAttestationPolicyError("Empty MDS3 attestation root certificate")
    try:
        der = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PasskeyAttestationPolicyError("Malformed base64 MDS3 root certificate") from exc
    if not der:
        raise PasskeyAttestationPolicyError("Empty MDS3 attestation root certificate")
    body = "\n".join(textwrap.wrap(base64.b64encode(der).decode("ascii"), 64))
    return f"-----BEGIN CERTIFICATE-----\n{body}\n-----END CERTIFICATE-----\n".encode("ascii")


def _parse_iso_date(raw: object, field_name: str) -> date:
    """Parse a strict ``YYYY-MM-DD`` date field from an MDS3 artifact."""
    if not isinstance(raw, str) or len(raw.strip()) != 10:
        raise PasskeyAttestationPolicyError(f"MDS3 {field_name} must be a YYYY-MM-DD ISO date")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise PasskeyAttestationPolicyError(f"MDS3 {field_name} is not a valid ISO date") from exc


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Encode a JSON object canonically for envelope signature verification."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _verify_envelope_signature(
    *,
    envelope: dict[str, Any],
    hmac_key: bytes | None,
    public_key_pem: bytes | None,
) -> dict[str, Any]:
    """Authenticate a signed offline MDS3 JSON envelope and return its inner payload."""
    payload = envelope.get("payload")
    alg = envelope.get("signature_alg")
    sig_raw = envelope.get("signature")
    if not isinstance(payload, dict) or not isinstance(alg, str) or not isinstance(sig_raw, str):
        raise PasskeyAttestationPolicyError("Malformed signed MDS3 envelope")
    canonical = _canonical_json_bytes(payload)
    norm_alg = alg.strip().upper()
    if norm_alg == "HMAC-SHA256":
        if hmac_key is None:
            raise PasskeyAttestationPolicyError("MDS3 HMAC verification key is not configured")
        expected_hex = hmac.new(hmac_key, canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_hex, sig_raw.strip().lower()):
            raise PasskeyAttestationPolicyError("MDS3 HMAC signature verification failed")
        return payload

    if public_key_pem is None:
        raise PasskeyAttestationPolicyError("MDS3 signing public key is not configured")
    try:
        sig_bytes = base64.urlsafe_b64decode(sig_raw.strip() + "=" * (-len(sig_raw.strip()) % 4))
    except (binascii.Error, ValueError) as exc:
        raise PasskeyAttestationPolicyError("Malformed MDS3 signature encoding") from exc
    try:
        pub = serialization.load_pem_public_key(public_key_pem)
    except ValueError as exc:
        raise PasskeyAttestationPolicyError("Malformed MDS3 signing public key") from exc
    try:
        if norm_alg == "ED25519" and isinstance(pub, ed25519.Ed25519PublicKey):
            pub.verify(sig_bytes, canonical)
        elif norm_alg == "ES256" and isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(sig_bytes, canonical, ec.ECDSA(hashes.SHA256()))
        elif norm_alg == "RS256" and isinstance(pub, rsa.RSAPublicKey):
            pub.verify(sig_bytes, canonical, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise PasskeyAttestationPolicyError(
                f"Unsupported MDS3 signature algorithm or key type ({alg})"
            )
    except InvalidSignature as exc:
        raise PasskeyAttestationPolicyError(
            "MDS3 asymmetric signature verification failed"
        ) from exc
    return payload


def _evaluate_status_reports(
    raw_reports: object,
    *,
    as_of: date,
) -> tuple[tuple[MDS3StatusReport, ...], str, bool, str | None, bool]:
    """Evaluate all applicable MDS3 status reports per FIDO MDS v3.1 rules."""
    if not isinstance(raw_reports, list) or not raw_reports:
        raise PasskeyAttestationPolicyError("MDS3 entry must include at least one status report")
    parsed: list[tuple[date, int, MDS3StatusReport]] = []
    for idx, report in enumerate(raw_reports):
        if not isinstance(report, dict):
            raise PasskeyAttestationPolicyError("MDS3 status report must be an object")
        raw_status = report.get("status")
        if not isinstance(raw_status, str) or not raw_status.strip():
            raise PasskeyAttestationPolicyError("MDS3 status report requires non-empty status")
        status_code = raw_status.strip()
        raw_eff = report.get("effectiveDate")
        eff_date: date | None = None
        if raw_eff is not None:
            eff_date = _parse_iso_date(raw_eff, "statusReport.effectiveDate")
            if eff_date > as_of:
                continue
        parsed.append((eff_date or date.min, idx, MDS3StatusReport(status_code, eff_date)))

    if not parsed:
        raise PasskeyAttestationPolicyError("MDS3 entry has no effective status report")

    parsed.sort(key=lambda item: (item[0], item[1]))
    reports = tuple(item[2] for item in parsed)
    latest_status = reports[-1].status

    revocation_status: str | None = None
    certified = False
    for rep in reports:
        if rep.status in REVOKED_MDS3_STATUSES:
            revocation_status = rep.status
            certified = False
        elif rep.status == "NOT_FIDO_CERTIFIED":
            certified = False
        elif rep.status in CERTIFIED_MDS3_STATUSES:
            certified = True

    is_revoked = revocation_status is not None
    is_certified = certified and not is_revoked
    return reports, latest_status, is_revoked, revocation_status, is_certified


def load_mds3_entries(
    policy_path: str | Path,
    *,
    expected_sha256: str | None = None,
    hmac_key: bytes | None = None,
    public_key_pem: bytes | None = None,
    min_no: int | None = None,
    as_of: date | None = None,
    require_authenticated: bool = False,
) -> dict[str, MDS3AuthenticatorEntry]:
    """Load, authenticate, lifecycle-check, and parse an offline FIDO2 MDS3 artifact.

    Verifies artifact authenticity (pinned SHA-256 digest and/or HMAC-SHA256 /
    Ed25519 / ES256 / RS256 signed envelope), enforces sequence anti-rollback
    (``no``) and expiry (``nextUpdate``), and evaluates all applicable
    ``statusReports`` for every AAGUID entry.
    """
    resolved_path = Path(policy_path).resolve()
    try:
        raw_bytes = resolved_path.read_bytes()
    except OSError as exc:
        raise PasskeyAttestationPolicyError("Unable to read offline MDS3 metadata file") from exc

    authenticated = False
    if expected_sha256 is not None:
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if not hmac.compare_digest(actual_sha, expected_sha256.strip().lower()):
            raise PasskeyAttestationPolicyError("Offline MDS3 metadata SHA-256 digest mismatch")
        authenticated = True

    try:
        parsed_root = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PasskeyAttestationPolicyError("Offline MDS3 metadata file is not valid JSON") from exc

    if not isinstance(parsed_root, dict):
        raise PasskeyAttestationPolicyError("Offline MDS3 metadata must contain an entries list")

    payload: dict[str, Any]
    if "payload" in parsed_root and "signature" in parsed_root:
        payload = _verify_envelope_signature(
            envelope=parsed_root,
            hmac_key=hmac_key,
            public_key_pem=public_key_pem,
        )
        authenticated = True
    else:
        if hmac_key is not None or public_key_pem is not None:
            raise PasskeyAttestationPolicyError(
                "Signed offline MDS3 envelope is required when verification keys are configured"
            )
        payload = parsed_root

    if require_authenticated and not authenticated:
        raise PasskeyAttestationPolicyError(
            "Offline MDS3 metadata requires an authenticated SHA-256 pin or signing key"
        )

    raw_entries = payload.get("entries")
    if not isinstance(raw_entries, list):
        raise PasskeyAttestationPolicyError("Offline MDS3 metadata must contain an entries list")

    # Enforce FIDO MDS v3.1 BLOB sequence (`no`) anti-rollback and `nextUpdate` expiry.
    raw_no = payload.get("no")
    if isinstance(raw_no, bool) or not isinstance(raw_no, int) or raw_no < 1:
        raise PasskeyAttestationPolicyError(
            "Offline MDS3 metadata requires integer sequence 'no' >= 1"
        )
    if min_no is not None and raw_no < min_no:
        raise PasskeyAttestationPolicyError(
            f"Offline MDS3 metadata sequence rollback detected ({raw_no} < {min_no})"
        )

    today = as_of if as_of is not None else datetime.now(UTC).date()
    next_update = _parse_iso_date(payload.get("nextUpdate"), "nextUpdate")
    if today > next_update:
        raise PasskeyAttestationPolicyError(
            f"Offline MDS3 metadata blob expired after {next_update.isoformat()}"
        )

    cache_key = str(resolved_path)
    with _HIGH_WATER_LOCK:
        previous_no = _MDS3_HIGH_WATER_NO.get(cache_key)
        if previous_no is not None and raw_no < previous_no:
            raise PasskeyAttestationPolicyError(
                f"Offline MDS3 metadata sequence rollback detected ({raw_no} < {previous_no})"
            )

    entries: dict[str, MDS3AuthenticatorEntry] = {}
    for item in raw_entries:
        if not isinstance(item, dict):
            raise PasskeyAttestationPolicyError("MDS3 entry must be an object")
        raw_aaguid = item.get("aaguid")
        if raw_aaguid is None:
            # U2F/FIDO1 entries identify authenticators by AAID rather than AAGUID.
            continue
        if not isinstance(raw_aaguid, str):
            raise PasskeyAttestationPolicyError("MDS3 entry aaguid must be a string")
        aaguid = normalise_aaguid(raw_aaguid)
        if aaguid == ZERO_AAGUID:
            raise PasskeyAttestationPolicyError("MDS3 entry cannot use the all-zero AAGUID")

        reports, latest_status, is_revoked, revocation_status, is_certified = (
            _evaluate_status_reports(item.get("statusReports"), as_of=today)
        )

        statement = item.get("metadataStatement", {})
        if not isinstance(statement, dict):
            raise PasskeyAttestationPolicyError("MDS3 metadataStatement must be an object")
        description = str(statement.get("description") or aaguid)
        raw_roots = statement.get("attestationRootCertificates", [])
        if not isinstance(raw_roots, list):
            raise PasskeyAttestationPolicyError("MDS3 attestationRootCertificates must be a list")
        roots: list[bytes] = []
        for cert in raw_roots:
            if not isinstance(cert, str):
                raise PasskeyAttestationPolicyError(
                    "MDS3 attestationRootCertificates entries must be strings"
                )
            roots.append(_der_base64_to_pem(cert))

        entries[aaguid] = MDS3AuthenticatorEntry(
            aaguid=aaguid,
            description=description,
            latest_status=latest_status,
            root_certs_pem=tuple(roots),
            status_reports=reports,
            is_revoked=is_revoked,
            revocation_status=revocation_status,
            is_certified=is_certified,
        )

    with _HIGH_WATER_LOCK:
        prev = _MDS3_HIGH_WATER_NO.get(cache_key, 0)
        if raw_no > prev:
            _MDS3_HIGH_WATER_NO[cache_key] = raw_no

    return entries


def mds3_required_for_profile(
    tenant_profile: str | None,
    required_tenants: frozenset[str],
) -> bool:
    """Return whether MDS3 attestation is mandatory for ``tenant_profile``."""
    if not required_tenants:
        return False
    if "*" in required_tenants:
        return True
    if tenant_profile is None:
        return False
    return tenant_profile.strip().lower() in required_tenants


def mds3_root_certs_by_fmt(
    entries: dict[str, MDS3AuthenticatorEntry] | None,
    *,
    aaguid: str | None = None,
) -> dict[AttestationFormat, list[bytes]] | None:
    """Build per-format PEM root certificate mapping scoped to one AAGUID when supplied."""
    if not entries:
        return None
    selected: list[MDS3AuthenticatorEntry]
    if aaguid is not None:
        entry = entries.get(normalise_aaguid(aaguid))
        if entry is None or entry.is_revoked or not entry.is_certified:
            return None
        selected = [entry]
    else:
        selected = [
            entry for entry in entries.values() if not entry.is_revoked and entry.is_certified
        ]
    certs: list[bytes] = []
    seen: set[bytes] = set()
    for entry in selected:
        for pem in entry.root_certs_pem:
            if pem not in seen:
                seen.add(pem)
                certs.append(pem)
    if not certs:
        return None
    return {fmt: list(certs) for fmt in _ROOT_CERT_FORMATS}


def extract_attestation_x5c(attestation_object: bytes) -> list[bytes]:
    """Extract DER X.509 attestation certificates from a verified attestation object.

    Returns an empty list for ``none`` attestation and ``packed`` self-attestation
    (where ``attStmt`` carries no ``x5c`` certificate chain).
    """
    att_obj = parse_attestation_object(attestation_object)
    if att_obj.fmt == AttestationFormat.NONE:
        return []
    raw_x5c = getattr(att_obj.att_stmt, "x5c", None)
    if isinstance(raw_x5c, list) and raw_x5c:
        return [bytes(item) for item in raw_x5c]
    if att_obj.fmt == AttestationFormat.ANDROID_SAFETYNET:
        raw_jws = getattr(att_obj.att_stmt, "response", None)
        if isinstance(raw_jws, (bytes, bytearray)):
            parts = bytes(raw_jws).split(b".")
            if len(parts) == 3:
                try:
                    hdr_b64 = parts[0] + b"=" * (-len(parts[0]) % 4)
                    hdr = json.loads(base64.urlsafe_b64decode(hdr_b64).decode("utf-8"))
                    jws_x5c = hdr.get("x5c") if isinstance(hdr, dict) else None
                    if isinstance(jws_x5c, list) and jws_x5c:
                        return [base64.b64decode(str(c)) for c in jws_x5c]
                except (ValueError, binascii.Error, UnicodeDecodeError):
                    return []
    return []


def evaluate_mds3_attestation(
    *,
    aaguid: str | None,
    attestation_fmt: str,
    enforced: bool,
    allowed_aaguids: frozenset[str],
    entries: dict[str, MDS3AuthenticatorEntry] | None,
    attestation_x5c: list[bytes] | tuple[bytes, ...] | None = None,
) -> MDS3PolicyEvaluation:
    """Evaluate a verified WebAuthn registration against per-AAGUID MDS3 trust rules.

    Verified attestation requires:
    1. An approved non-``none`` attestation format with a non-empty ``x5c``
       certificate chain (never ``packed`` self-attestation).
    2. A non-zero canonical AAGUID present in the authenticated MDS3 catalogue
       (and in ``allowed_aaguids`` when configured).
    3. Non-revoked, active FIDO certification across all applicable status reports.
    4. Non-empty ``root_certs_pem`` on THAT exact AAGUID's MDS3 entry, with
       cryptographic X.509 path validation of ``attestation_x5c`` exclusively
       against that entry's roots.
    """
    normalised = normalise_aaguid(aaguid)
    fmt = attestation_fmt.strip().lower()
    x5c_list = list(attestation_x5c) if attestation_x5c else []
    entry = entries.get(normalised) if entries is not None else None
    allowlist_ok = not allowed_aaguids or normalised in allowed_aaguids

    def _validate_entry_chain(target: MDS3AuthenticatorEntry) -> bool:
        if not x5c_list or not target.root_certs_pem:
            return False
        validate_certificate_chain(
            x5c=x5c_list,
            pem_root_certs_bytes=list(target.root_certs_pem),
        )
        return True

    if not enforced:
        verified = False
        if (
            fmt in APPROVED_ATTESTATION_FORMATS
            and normalised != ZERO_AAGUID
            and allowlist_ok
            and entry is not None
            and not entry.is_revoked
            and entry.is_certified
            and x5c_list
            and entry.root_certs_pem
        ):
            try:
                verified = _validate_entry_chain(entry)
            except InvalidCertificateChain:
                verified = False
        return MDS3PolicyEvaluation(
            enforced=False,
            verified=verified,
            aaguid=normalised,
            description=entry.description if entry is not None else None,
        )

    if fmt not in APPROVED_ATTESTATION_FORMATS or normalised == ZERO_AAGUID:
        raise PasskeyAttestationPolicyError(
            "Direct authenticator attestation with an approved format "
            "and non-zero AAGUID is required"
        )
    if not x5c_list:
        raise PasskeyAttestationPolicyError(
            "Verified X.509 attestation certificate chain is required "
            "(self-attestation is not accepted)"
        )
    if entries is None:
        raise PasskeyAttestationPolicyError(
            "Authenticated offline MDS3 metadata with attestation root certificates is required"
        )
    if allowed_aaguids and normalised not in allowed_aaguids:
        raise PasskeyAttestationPolicyError(
            "Authenticator AAGUID is not on the configured allow-list"
        )
    if entry is None:
        raise PasskeyAttestationPolicyError(
            "Authenticator AAGUID is absent from the configured MDS3 metadata"
        )
    if entry.is_revoked:
        raise PasskeyAttestationPolicyError(
            f"Authenticator attestation status is revoked ({entry.revocation_status})"
        )
    if not entry.is_certified:
        raise PasskeyAttestationPolicyError(
            f"Authenticator is not FIDO-certified ({entry.latest_status})"
        )
    if not entry.root_certs_pem:
        raise PasskeyAttestationPolicyError(
            "Authenticator MDS3 metadata entry lacks attestation root certificates"
        )
    try:
        _validate_entry_chain(entry)
    except InvalidCertificateChain as exc:
        raise PasskeyAttestationChainError(
            "Authenticator certificate chain does not anchor to its AAGUID MDS3 root certificates"
        ) from exc

    return MDS3PolicyEvaluation(
        enforced=True,
        verified=True,
        aaguid=normalised,
        description=entry.description,
    )
