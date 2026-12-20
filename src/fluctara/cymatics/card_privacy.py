# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Private-data screening for Resonance Card requests and payloads
"""Reject account identifiers, contact details and biometric markers anywhere in card data."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_FORBIDDEN_PRIVATE_KEYS = frozenset(
    {
        "email",
        "e_mail",
        "user_id",
        "userid",
        "account_id",
        "account",
        "phone",
        "telephone",
        "ip",
        "ip_address",
        "hrv",
        "rmssd",
        "sdnn",
        "eeg",
        "ecg",
        "ekg",
        "emg",
        "heart_rate",
        "spo2",
        "glucose",
        "dob",
        "date_of_birth",
        "ssn",
        "address",
        "patient",
        "patient_id",
        "biometric",
        "biometrics",
        "bearer",
        "password",
        "secret",
    }
)

# Bounded repetitions (RFC 5321 local part 64, domain 253, label 63) keep the scan linear.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}\b")
_BIOMETRIC_VALUE_RE = re.compile(
    r"\b(?:hrv|rmssd|sdnn|eeg|ecg|ekg|emg|spo2|glucose|patient|user_id)\b"
    r"|\b\d+(?:\.\d+)?\s*(?:bpm|µv|uv)\b",
    re.IGNORECASE,
)


class PrivateDataLeakError(ValueError):
    """A card request or payload contained private account or biometric data."""


def scan_private_fields(value: Any, path: str = "$") -> list[str]:
    """Recursively scan ``value`` for forbidden PII, account IDs, or biometric markers.

    Parameters
    ----------
    value : Any
        Arbitrary JSON-compatible mapping, sequence, or scalar value.
    path : str
        Current JSON path prefix for violation diagnostics.

    Returns
    -------
    list[str]
        List of violation descriptions; empty when clean.
    """
    violations: list[str] = []
    if isinstance(value, Mapping):
        for raw_key, nested in value.items():
            key_str = str(raw_key)
            key_lower = key_str.strip().lower()
            child_path = f"{path}.{key_str}"
            if key_lower in _FORBIDDEN_PRIVATE_KEYS:
                violations.append(f"forbidden private key at {child_path}")
            violations.extend(scan_private_fields(nested, child_path))
    elif isinstance(value, list | tuple):
        for idx, item in enumerate(value):
            violations.extend(scan_private_fields(item, f"{path}[{idx}]"))
    elif isinstance(value, str):
        if _EMAIL_RE.search(value):
            violations.append(f"email address detected at {path}")
        if _IPV4_RE.search(value):
            violations.append(f"IPv4 address detected at {path}")
        if _PHONE_RE.search(value):
            violations.append(f"phone number detected at {path}")
        if _BIOMETRIC_VALUE_RE.search(value):
            violations.append(f"biometric or private marker detected at {path}")
    return violations


def assert_no_private_fields(value: Any) -> None:
    """Raise :class:`PrivateDataLeakError` if ``value`` contains PII or biometric data."""
    findings = scan_private_fields(value)
    if findings:
        raise PrivateDataLeakError("; ".join(findings))
