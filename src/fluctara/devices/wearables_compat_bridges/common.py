# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Shared Helpers
"""Helpers shared by more than one wearable provider bridge."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, Protocol

from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

PROVIDER_REQUIREMENTS = {
    "garmin": "Needs Garmin Health API partner approval for the operator.",
    "whoop": "Needs a WHOOP developer application registered by the operator.",
    "huawei": "Needs Huawei Health Kit partner approval for the operator.",
    "dexcom": (
        "Needs a Dexcom developer application registered by the operator; Dexcom account "
        "passwords are never accepted."
    ),
    "terra": "Needs a paid Terra plan and API key held by the operator.",
}
"""What the operator would need before each provider could be integrated for real."""

_RIGHTS_SECRET_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "authorization",
        "challenge",
        "client_secret",
        "credential",
        "credential_id",
        "failure_url",
        "lookup_hash",
        "oauth_token",
        "password",
        "refresh_token",
        "secret",
        "signature",
        "success_url",
        "token",
        "token_hash",
        "url",
    }
)


def now_utc() -> datetime:
    """Return the current time, timezone-aware in UTC."""
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    """Render ``value`` as an ISO 8601 timestamp in UTC."""
    return value.astimezone(UTC).isoformat()


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO 8601 timestamp, reading one without an offset as UTC."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def stable_seed(*parts: str) -> int:
    """Return a stable 64-bit number for ``parts``, so simulated values repeat per input."""
    digest = sha256("::".join(parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def rights_value(value: Any) -> Any:
    """Recursively remove credential-like fields from an authenticated export."""

    if isinstance(value, dict):
        return {
            str(key): rights_value(nested)
            for key, nested in value.items()
            if str(key).lower() not in _RIGHTS_SECRET_KEYS
            and not str(key).lower().endswith(("_secret", "_token", "_sealed"))
        }
    if isinstance(value, (list, tuple)):
        return [rights_value(item) for item in value]
    return value


def unavailable(provider: str, operation: str) -> ProviderIntegrationUnavailable:
    """Build the refusal for a provider operation that has no real integration."""
    return ProviderIntegrationUnavailable(provider, operation, PROVIDER_REQUIREMENTS[provider])


@dataclass(frozen=True)
class SubjectSummary:
    """What one provider holds for one subject, as a privacy rights request needs it.

    ``counts`` names each kind of record the provider holds and how many there are.
    ``reconciliation_required`` is true when a purge here cannot reach a link the
    provider itself still holds, such as a real watch or a real cloud connection.
    """

    providers: frozenset[str]
    counts: dict[str, int]
    reconciliation_required: bool


class SubjectStateHolder(Protocol):
    """A provider bridge that holds state about a subject and answers rights requests for it."""

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Say what the bridge holds for ``subject_id``."""
        ...

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Return the subject's state without credentials, keyed by export field."""
        ...

    def purge_subject(self, subject_id: str) -> None:
        """Drop everything the bridge holds for ``subject_id``."""
        ...
