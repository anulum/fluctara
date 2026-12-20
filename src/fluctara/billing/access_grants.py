# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator Access Grants
"""Operator access grants: configuration, normalisation and expiry.

A grant is an entitlement the operator gave directly, independent of any
payment. This module reads and normalises them; deciding what a grant entitles
an account to remains with the billing engine.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fluctara.platform.membership import parse_tier

GRANTED_ACCESS_EMAILS_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS"
GRANTED_ACCESS_JSON_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS"
GRANTED_ACCESS_TIER_ENV = "FLUCTARA_BILLING_GRANTED_ACCESS_TIER"

DEFAULT_GRANT_REASON = "grandfathered"


@dataclass(frozen=True)
class GrantedAccess:
    """One operator grant bound to a normalised email address.

    Attributes
    ----------
    email : str
        Normalised address the grant is bound to.
    tier : str
        Tier name the grant confers.
    reason : str
        Why the grant exists, for the audit record.
    expires_at : str | None
        ISO-8601 expiry, or None when the grant does not expire.
    """

    email: str
    tier: str
    reason: str = DEFAULT_GRANT_REASON
    expires_at: str | None = None


def normalise_email(value: object) -> str | None:
    """Reduce a configured address to its comparable form.

    Parameters
    ----------
    value : object
        Candidate address from configuration or a user record.

    Returns
    -------
    str | None
        The trimmed lower-case address, or None when it is not a usable string.
    """
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    return email or None


def split_email_list(raw: str) -> list[str]:
    """Split an operator allowlist written with commas, semicolons or newlines.

    Parameters
    ----------
    raw : str
        Raw allowlist value.

    Returns
    -------
    list[str]
        Normalised addresses, with unusable entries dropped.
    """
    emails: list[str] = []
    for item in raw.replace(";", ",").replace("\n", ",").split(","):
        email = normalise_email(item)
        if email is not None:
            emails.append(email)
    return emails


def load_configured_grants(environ: dict[str, str] | None = None) -> dict[str, GrantedAccess]:
    """Read operator grants from the environment-backed vault configuration.

    Two shapes are accepted. The allowlist variable is the operationally simple
    one and confers the default tier. The JSON variable carries per-address
    tier, reason and expiry, so a future grant needs no billing-code change.
    Malformed JSON leaves the allowlist standing rather than discarding grants
    that were configured correctly.

    Parameters
    ----------
    environ : dict[str, str] | None
        Environment to read; defaults to the process environment.
        Optional.

    Returns
    -------
    dict[str, GrantedAccess]
        Grants keyed by normalised email address.
    """
    source = os.environ if environ is None else environ
    default_tier = parse_tier(source.get(GRANTED_ACCESS_TIER_ENV, "ENTERPRISE")).name
    grants: dict[str, GrantedAccess] = {}

    for email in split_email_list(source.get(GRANTED_ACCESS_EMAILS_ENV, "")):
        grants[email] = GrantedAccess(email=email, tier=default_tier)

    raw_json = source.get(GRANTED_ACCESS_JSON_ENV, "")
    if not raw_json.strip():
        return grants
    try:
        configured = json.loads(raw_json)
    except json.JSONDecodeError:
        return grants

    def add_grant(email: object, value: object) -> None:
        normalized = normalise_email(email)
        if normalized is None:
            return
        tier = default_tier
        reason = DEFAULT_GRANT_REASON
        expires_at: str | None = None
        if isinstance(value, str):
            tier = parse_tier(value).name
        elif isinstance(value, dict):
            tier = parse_tier(str(value.get("tier", default_tier))).name
            reason = str(value.get("reason", reason))
            raw_expires_at = value.get("expires_at")
            if raw_expires_at is not None:
                if not isinstance(raw_expires_at, str) or not raw_expires_at.strip():
                    grants.pop(normalized, None)
                    return
                expires_at = raw_expires_at
        grants[normalized] = GrantedAccess(
            email=normalized,
            tier=tier,
            reason=reason,
            expires_at=expires_at,
        )

    if isinstance(configured, dict):
        for email, value in configured.items():
            add_grant(email, value)
    elif isinstance(configured, list):
        for value in configured:
            if isinstance(value, str):
                add_grant(value, default_tier)
            elif isinstance(value, dict):
                add_grant(value.get("email"), value)
    return grants


def grant_from_record(record: dict[str, Any]) -> GrantedAccess:
    """Rebuild a grant from its persisted row.

    Parameters
    ----------
    record : dict[str, Any]
        Stored grant row.

    Returns
    -------
    GrantedAccess
        The grant the row describes.

    Raises
    ------
    ValueError
        The grant expiry has an unexpected type.
    """
    expires_at = record.get("expires_at")
    if expires_at is not None and not isinstance(expires_at, str):
        raise ValueError("Grant expiry has an invalid type")
    return GrantedAccess(
        email=str(record["email"]),
        tier=str(record["tier"]),
        reason=str(record["reason"]),
        expires_at=expires_at,
    )


def grant_is_expired(expires_at: str | None) -> bool:
    """Decide whether a grant's expiry has passed.

    An unparseable expiry counts as expired: a grant whose validity cannot be
    established is withheld rather than honoured.

    Parameters
    ----------
    expires_at : str | None
        ISO-8601 expiry, or None for a grant that does not expire.

    Returns
    -------
    bool
        True when the grant must no longer be honoured.
    """
    if expires_at is None:
        return False
    try:
        value = expires_at.replace("Z", "+00:00")
        expires = datetime.fromisoformat(value)
    except ValueError:
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires <= datetime.now(UTC)
