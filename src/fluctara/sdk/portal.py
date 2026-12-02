# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portal
"""Developer portal: API key management, usage dashboard, documentation index, sandbox."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class KeyStatus(StrEnum):
    """Lifecycle labels stored in developer key metadata."""

    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class Environment(StrEnum):
    """Developer key environments used by the sandbox check."""

    SANDBOX = "sandbox"
    PRODUCTION = "production"


@dataclass
class APIKey:
    """Developer key metadata with a display prefix and a SHA-256 digest."""

    key_id: str
    org_id: str
    name: str
    prefix: str  # First 8 chars shown to user
    key_hash: str  # SHA-256 of full key (never store plaintext)
    environment: str = "sandbox"
    status: str = "active"
    scopes: list[str] = field(default_factory=lambda: ["read"])
    rate_limit: int = 1000  # requests/hour
    created_at: str = ""
    last_used_at: str | None = None
    expires_at: str | None = None


@dataclass
class UsageRecord:
    """One request outcome with its organisation, key and recorded latency."""

    org_id: str
    key_id: str
    endpoint: str
    method: str
    status_code: int
    latency_ms: float
    timestamp: str


@dataclass
class UsageSummary:
    """An organisation's recorded request totals with a caller-supplied period label."""

    org_id: str
    period: str
    total_requests: int
    success_count: int
    error_count: int
    avg_latency_ms: float
    top_endpoints: list[dict[str, Any]]
    by_key: dict[str, int]


@dataclass
class DocSection:
    """Title, slug and URL for one ordered portal index entry."""

    section_id: str
    title: str
    slug: str
    content_url: str
    order: int


_DEFAULT_DOCS: list[DocSection] = [
    DocSection(
        "getting-started",
        "Getting Started",
        "getting-started",
        "/docs/api/getting-started",
        0,
    ),
    DocSection("authentication", "Authentication", "authentication", "/docs/api/authentication", 1),
    DocSection("sessions", "Sessions API", "sessions", "/docs/api/sessions", 2),
    DocSection("protocols", "Protocols API", "protocols", "/docs/api/protocols", 3),
    DocSection("evs", "EVS Scoring", "evs", "/docs/api/evs", 4),
    DocSection("biometrics", "Biometrics API", "biometrics", "/docs/api/biometrics", 5),
    DocSection("webhooks", "Webhooks", "webhooks", "/docs/api/webhooks", 6),
    DocSection("errors", "Error Handling", "errors", "/docs/api/errors", 7),
    DocSection("rate-limits", "Rate Limits", "rate-limits", "/docs/api/rate-limits", 8),
    DocSection("widgets", "Embeddable Widgets", "widgets", "/docs/api/widgets", 9),
]


class DeveloperPortal:
    """Manages API keys, usage tracking, and documentation index for SDK consumers."""

    def __init__(self) -> None:
        """Start with empty process-local keys and usage and the built-in index."""
        self._keys: dict[str, APIKey] = {}
        self._usage: list[UsageRecord] = []
        self._docs: list[DocSection] = list(_DEFAULT_DOCS)

    # --- API key management ---

    def create_key(
        self,
        org_id: str,
        name: str,
        environment: str = "sandbox",
        scopes: list[str] | None = None,
        rate_limit: int = 1000,
    ) -> tuple[APIKey, str]:
        """Create a new API key. Returns (key_metadata, raw_key). Raw key is shown once."""
        raw = f"fl_{environment[:4]}_{secrets.token_hex(24)}"
        prefix = raw[:8]
        key_hash = hashlib.sha256(raw.encode()).hexdigest()
        kid = uuid.uuid4().hex[:12]
        key = APIKey(
            key_id=kid,
            org_id=org_id,
            name=name,
            prefix=prefix,
            key_hash=key_hash,
            environment=environment,
            scopes=scopes or ["read"],
            rate_limit=rate_limit,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._keys[kid] = key
        return key, raw

    def list_keys(self, org_id: str) -> list[dict[str, Any]]:
        """Return metadata for the organisation's keys whose status is not revoked."""
        return [
            asdict(k) for k in self._keys.values() if k.org_id == org_id and k.status != "revoked"
        ]

    def revoke_key(self, key_id: str) -> bool:
        """Mark the key revoked and return whether its identifier exists."""
        k = self._keys.get(key_id)
        if not k:
            return False
        k.status = "revoked"
        return True

    def validate_key(self, raw_key: str) -> APIKey | None:
        """Validate a raw API key in constant time against stored active SHA-256 hashes."""
        h = hashlib.sha256(raw_key.encode()).hexdigest().encode("utf-8")
        for k in self._keys.values():
            if k.status == "active" and hmac.compare_digest(k.key_hash.encode("utf-8"), h):
                k.last_used_at = datetime.now(UTC).isoformat()
                return k
        return None

    # --- Usage tracking ---

    def record_usage(
        self,
        org_id: str,
        key_id: str,
        endpoint: str,
        method: str = "GET",
        status_code: int = 200,
        latency_ms: float = 0.0,
    ) -> UsageRecord:
        """Append a request outcome with a UTC timestamp and return the record."""
        rec = UsageRecord(
            org_id=org_id,
            key_id=key_id,
            endpoint=endpoint,
            method=method,
            status_code=status_code,
            latency_ms=latency_ms,
            timestamp=datetime.now(UTC).isoformat(),
        )
        self._usage.append(rec)
        return rec

    def get_usage_summary(self, org_id: str, period: str = "day") -> UsageSummary:
        """Aggregate every recorded request for the organisation.

        The supplied ``period`` labels the result. Status codes 200–399 count
        as successes, and endpoint rankings show at most ten entries.
        """
        org_usage = [u for u in self._usage if u.org_id == org_id]
        total = len(org_usage)
        success = sum(1 for u in org_usage if 200 <= u.status_code < 400)
        errors = total - success
        avg_lat = sum(u.latency_ms for u in org_usage) / total if total else 0.0

        # Top endpoints
        ep_counts: dict[str, int] = {}
        for u in org_usage:
            ep_counts[u.endpoint] = ep_counts.get(u.endpoint, 0) + 1
        top = sorted(ep_counts.items(), key=lambda x: x[1], reverse=True)[:10]
        top_eps = [{"endpoint": e, "count": c} for e, c in top]

        # By key
        key_counts: dict[str, int] = {}
        for u in org_usage:
            key_counts[u.key_id] = key_counts.get(u.key_id, 0) + 1

        return UsageSummary(
            org_id=org_id,
            period=period,
            total_requests=total,
            success_count=success,
            error_count=errors,
            avg_latency_ms=round(avg_lat, 2),
            top_endpoints=top_eps,
            by_key=key_counts,
        )

    # --- Documentation ---

    def list_docs(self) -> list[dict[str, Any]]:
        """Return copies of the documentation entries in their display order."""
        return [asdict(d) for d in sorted(self._docs, key=lambda d: d.order)]

    def get_doc(self, slug: str) -> dict[str, Any] | None:
        """Return a copy of the entry with the given slug, or ``None`` if absent."""
        for d in self._docs:
            if d.slug == slug:
                return asdict(d)
        return None

    # --- Sandbox ---

    def sandbox_request(
        self,
        raw_key: str,
        endpoint: str,
        method: str = "GET",
    ) -> dict[str, Any]:
        """Validate key and simulate an API request in sandbox mode."""
        key = self.validate_key(raw_key)
        if not key:
            return {"ok": False, "error": "invalid_key"}
        if key.environment != "sandbox":
            return {"ok": False, "error": "sandbox_key_required"}
        self.record_usage(key.org_id, key.key_id, endpoint, method, 200, 12.5)
        return {
            "ok": True,
            "environment": "sandbox",
            "org_id": key.org_id,
            "endpoint": endpoint,
            "method": method,
            "simulated": True,
        }
