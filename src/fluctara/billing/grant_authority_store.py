# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable product-grant authority
"""Atomic, account-bound grant actions on the existing billing SQLite store."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from fluctara.billing.sqlite_store import SQLiteBillingStore


class GrantConflict(Exception):
    """A grant action cannot safely be applied to the current persisted state."""


@dataclass(frozen=True)
class GrantAction:
    """One operator-authorised action bound to an account and its current email."""

    operation_id: str
    action: Literal["apply", "revoke"]
    target_user_id: str
    email: str
    tier: str
    reason: str
    operator_user_id: str
    preview_sha256: str


class GrantAuthorityStore:
    """Use the billing store's lock and connection for one atomic grant action."""

    def __init__(self, billing_store: SQLiteBillingStore) -> None:
        """Act through ``billing_store``, sharing its lock and connection."""
        self._billing = billing_store

    def read_grant(self, email: str) -> dict[str, Any] | None:
        """Read the grant and binding in the same SQLite snapshot."""
        return self._billing.get_bound_grant(email)

    def read_action(self, operation_id: str) -> dict[str, Any] | None:
        """Read the durable receipt for an idempotency key."""
        return self._billing._fetch_one(
            "SELECT * FROM grant_actions WHERE operation_id = ?", (operation_id,)
        )

    def read_revocation(self, email: str) -> dict[str, Any] | None:
        """Read a restart-safe source tombstone for preview staleness checks."""
        return self._billing._fetch_one(
            "SELECT user_id, operation_id FROM grant_revocations WHERE email = ?", (email,)
        )

    def is_retired(self, email: str) -> bool:
        """Report whether an identity transition permanently retired this address."""
        return (
            self._billing._fetch_one(
                "SELECT 1 FROM grant_retirements WHERE old_email = ?", (email,)
            )
            is not None
        )

    def apply(self, action: GrantAction) -> tuple[dict[str, Any], bool]:
        """Apply or replay one action, refusing conflicting grants and identities."""
        conn = self._billing._conn
        with self._billing._lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                prior = conn.execute(
                    "SELECT * FROM grant_actions WHERE operation_id = ?", (action.operation_id,)
                ).fetchone()
                if prior is not None:
                    if any(
                        prior[key] != getattr(action, key)
                        for key in (
                            "action",
                            "target_user_id",
                            "email",
                            "tier",
                            "reason",
                            "operator_user_id",
                            "preview_sha256",
                        )
                    ):
                        raise GrantConflict("Operation ID is already bound to another action")
                    conn.rollback()
                    return dict(prior), True

                grant = conn.execute(
                    "SELECT grants.*, grant_bindings.user_id AS bound_user_id "
                    "FROM grants LEFT JOIN grant_bindings ON grant_bindings.email = grants.email "
                    "WHERE grants.email = ?",
                    (action.email,),
                ).fetchone()
                if grant is not None and grant["bound_user_id"] not in (
                    None,
                    action.target_user_id,
                ):
                    raise GrantConflict("Grant belongs to a different account")
                now = datetime.now(UTC).isoformat()
                if action.action == "apply":
                    if conn.execute(
                        "SELECT 1 FROM grant_retirements WHERE old_email = ?", (action.email,)
                    ).fetchone():
                        raise GrantConflict("Address was retired by an identity transfer")
                    if grant is not None and (
                        grant["tier"] != action.tier
                        or grant["reason"] != action.reason
                        or grant["expires_at"] is not None
                    ):
                        raise GrantConflict("An existing grant has different terms")
                    if grant is None:
                        conn.execute(
                            "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
                            "VALUES (?, ?, ?, NULL, ?)",
                            (action.email, action.tier, action.reason, now),
                        )
                    conn.execute(
                        "INSERT OR IGNORE INTO grant_bindings (email, user_id, created_at) "
                        "VALUES (?, ?, ?)",
                        (action.email, action.target_user_id, now),
                    )
                    conn.execute("DELETE FROM grant_revocations WHERE email = ?", (action.email,))
                else:
                    tombstone = conn.execute(
                        "SELECT user_id FROM grant_revocations WHERE email = ?", (action.email,)
                    ).fetchone()
                    if tombstone is not None and tombstone["user_id"] != action.target_user_id:
                        raise GrantConflict("Address was revoked for a different account")
                    conn.execute("DELETE FROM grants WHERE email = ?", (action.email,))
                    conn.execute(
                        "INSERT INTO grant_revocations (email, user_id, operation_id, created_at) "
                        "VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE SET "
                        "operation_id = excluded.operation_id, created_at = excluded.created_at",
                        (action.email, action.target_user_id, action.operation_id, now),
                    )
                conn.execute(
                    "INSERT INTO grant_actions (operation_id, action, target_user_id, email, "
                    "tier, reason, operator_user_id, preview_sha256, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        action.operation_id,
                        action.action,
                        action.target_user_id,
                        action.email,
                        action.tier,
                        action.reason,
                        action.operator_user_id,
                        action.preview_sha256,
                        now,
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            receipt = self.read_action(action.operation_id)
            if receipt is None:
                raise RuntimeError("Committed grant action has no receipt")
            return receipt, False
