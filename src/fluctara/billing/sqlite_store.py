# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite Billing Store
"""SQLite persistence for billing sessions, subscriptions, grants, and webhooks."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.billing.stripe_lifecycle import StripeSubscriptionState
from fluctara.platform.sqlite_paths import close_with_owner

#: 5 adds nullable user_id on grant_retirements (additive; older files upgrade in place).
BILLING_SCHEMA_VERSION = 5


class SQLiteBillingStore:
    """Persist billing state in a dedicated SQLite database file."""

    def __init__(self, path: str) -> None:
        """Open the billing database at ``path`` and bring its schema to the current version.

        The parent directory is created for a file path.
        """
        self._path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._ensure_schema()

    @property
    def path(self) -> str:
        """Return the SQLite database path backing this store."""
        return self._path

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._conn.close()

    def upsert_checkout_session(self, session: Mapping[str, object]) -> None:
        """Insert or replace a checkout session."""
        self._execute(
            """
            INSERT INTO checkout_sessions (
                session_id, user_id, tier, interval, amount_cents, currency, url, status, created_at
            )
            VALUES (
                :session_id, :user_id, :tier, :interval, :amount_cents, :currency, :url,
                :status, :created_at
            )
            ON CONFLICT(session_id) DO UPDATE SET
                user_id = excluded.user_id,
                tier = excluded.tier,
                interval = excluded.interval,
                amount_cents = excluded.amount_cents,
                currency = excluded.currency,
                url = excluded.url,
                status = excluded.status,
                created_at = excluded.created_at
            """,
            session,
        )

    def complete_checkout(
        self,
        session_id: str,
        subscription: Mapping[str, object],
        invoice: Mapping[str, object],
    ) -> bool:
        """Atomically complete a checkout and persist its subscription invoice."""
        with self._lock:
            try:
                cursor = self._conn.execute(
                    """
                    UPDATE checkout_sessions
                    SET status = 'completed'
                    WHERE session_id = ? AND status = 'pending'
                    """,
                    (session_id,),
                )
                if cursor.rowcount != 1:
                    self._conn.rollback()
                    return False
                self._conn.execute(
                    """
                    INSERT INTO subscriptions (
                        subscription_id, user_id, tier, status, interval, current_period_start,
                        current_period_end, stripe_subscription_id, stripe_customer_id, created_at,
                        canceled_at
                    )
                    VALUES (
                        :subscription_id, :user_id, :tier, :status, :interval,
                        :current_period_start, :current_period_end, :stripe_subscription_id,
                        :stripe_customer_id, :created_at, :canceled_at
                    )
                    """,
                    subscription,
                )
                self._conn.execute(
                    """
                    INSERT INTO invoices (
                        invoice_id, user_id, subscription_id, amount_cents, currency, status,
                        period_start, period_end, created_at
                    )
                    VALUES (
                        :invoice_id, :user_id, :subscription_id, :amount_cents, :currency,
                        :status, :period_start, :period_end, :created_at
                    )
                    """,
                    invoice,
                )
                stripe_subscription_id = subscription.get("stripe_subscription_id")
                if isinstance(stripe_subscription_id, str) and stripe_subscription_id:
                    # A provider state that arrived before the checkout completed wins:
                    # a subscription Stripe already ended must not start active here.
                    self._apply_stripe_state_to_subscription_locked(stripe_subscription_id)
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise
        return True

    def get_stripe_subscription_state(
        self, stripe_subscription_id: str
    ) -> StripeSubscriptionState | None:
        """Return the provider state last applied for a Stripe subscription."""
        row = self._fetch_one(
            "SELECT * FROM stripe_subscription_state WHERE stripe_subscription_id = ?",
            (stripe_subscription_id,),
        )
        return None if row is None else _stripe_state(row)

    def apply_stripe_subscription_state(
        self, state: StripeSubscriptionState
    ) -> tuple[StripeSubscriptionState | None, bool]:
        """Record a provider observation in order and mirror it onto the local subscription.

        Parameters
        ----------
        state : StripeSubscriptionState
            Observation read from one ``customer.subscription.*`` event.

        Returns
        -------
        StripeSubscriptionState | None
            Previous subscription state, if any.
        bool
            Whether the update was applied. Stale or reviving observations have no effect.

        Raises
        ------
        sqlite3.Error
            The subscription transaction could not be completed.
        """
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT * FROM stripe_subscription_state WHERE stripe_subscription_id = ?",
                    (state.stripe_subscription_id,),
                ).fetchone()
                previous = None if row is None else _stripe_state(_row_to_dict(row))
                if not state.supersedes(previous):
                    self._conn.rollback()
                    return previous, False
                user_id = state.user_id or (previous.user_id if previous is not None else "")
                self._conn.execute(
                    """
                    INSERT INTO stripe_subscription_state (
                        stripe_subscription_id, user_id, status, ended, cancel_at_period_end,
                        current_period_end, ended_at, canceled_at, event_created, event_id,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(stripe_subscription_id) DO UPDATE SET
                        user_id = excluded.user_id,
                        status = excluded.status,
                        ended = excluded.ended,
                        cancel_at_period_end = excluded.cancel_at_period_end,
                        current_period_end = CASE
                            WHEN excluded.current_period_end = ''
                            THEN stripe_subscription_state.current_period_end
                            ELSE excluded.current_period_end
                        END,
                        ended_at = excluded.ended_at,
                        canceled_at = excluded.canceled_at,
                        event_created = excluded.event_created,
                        event_id = excluded.event_id,
                        updated_at = excluded.updated_at
                    """,
                    (
                        state.stripe_subscription_id,
                        user_id,
                        state.status,
                        1 if state.ended else 0,
                        1 if state.cancel_at_period_end else 0,
                        state.current_period_end,
                        state.ended_at,
                        state.canceled_at,
                        state.event_created,
                        state.event_id,
                        datetime.now(UTC).isoformat(),
                    ),
                )
                self._apply_stripe_state_to_subscription_locked(state.stripe_subscription_id)
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                raise
        return previous, True

    def get_subscription_by_stripe_id(self, stripe_subscription_id: str) -> dict[str, Any] | None:
        """Return the local subscription bound to a Stripe subscription."""
        return self._fetch_one(
            "SELECT * FROM subscriptions WHERE stripe_subscription_id = ?",
            (stripe_subscription_id,),
        )

    def _apply_stripe_state_to_subscription_locked(self, stripe_subscription_id: str) -> None:
        """Mirror the applied provider state onto the bound local subscription row, if any."""
        row = self._conn.execute(
            "SELECT * FROM stripe_subscription_state WHERE stripe_subscription_id = ?",
            (stripe_subscription_id,),
        ).fetchone()
        if row is None:
            return
        state = _stripe_state(_row_to_dict(row))
        self._conn.execute(
            """
            UPDATE subscriptions
            SET status = ?,
                current_period_end = CASE WHEN ? = '' THEN current_period_end ELSE ? END,
                canceled_at = CASE WHEN ? = '' THEN canceled_at ELSE ? END
            WHERE stripe_subscription_id = ?
            """,
            (
                state.local_status,
                state.access_until,
                state.access_until,
                state.canceled_at,
                state.canceled_at,
                stripe_subscription_id,
            ),
        )

    def get_checkout_session(self, session_id: str) -> dict[str, Any] | None:
        """Return a checkout session by ID."""
        return self._fetch_one(
            "SELECT * FROM checkout_sessions WHERE session_id = ?",
            (session_id,),
        )

    def get_latest_subscription_for_user(self, user_id: str) -> dict[str, Any] | None:
        """Return the newest subscription record for a user."""
        return self._fetch_one(
            """
            SELECT * FROM subscriptions
            WHERE user_id = ?
            ORDER BY created_at DESC, subscription_id DESC
            LIMIT 1
            """,
            (user_id,),
        )

    def cancel_latest_subscription_for_user(self, user_id: str, canceled_at: str) -> bool:
        """Schedule cancellation of the newest active subscription for a user.

        Only an ``active`` row is scheduled: an ended or inactive subscription must never
        become ``canceled``, which would grant access again until its period end.
        """
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE subscriptions
                SET status = 'canceled', canceled_at = ?
                WHERE subscription_id = (
                    SELECT subscription_id
                    FROM subscriptions
                    WHERE user_id = ? AND status = 'active'
                    ORDER BY created_at DESC, subscription_id DESC
                    LIMIT 1
                )
                """,
                (canceled_at, user_id),
            )
            self._conn.commit()
        return cursor.rowcount == 1

    def list_invoices(self, user_id: str, limit: int) -> list[dict[str, Any]]:
        """Return invoices for a user, newest first."""
        return self._fetch_all(
            """
            SELECT * FROM invoices
            WHERE user_id = ?
            ORDER BY created_at DESC, invoice_id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )

    def upsert_grants(self, grants: Iterable[Mapping[str, object]]) -> None:
        """Persist configured grants except addresses retired by an identity transfer."""
        with self._lock:
            retired = {
                str(row["old_email"])
                for row in self._conn.execute("SELECT old_email FROM grant_retirements")
            }
            retired.update(
                str(row["email"])
                for row in self._conn.execute("SELECT email FROM grant_revocations")
            )
            self._conn.executemany(
                """
                INSERT INTO grants (email, tier, reason, expires_at, created_at)
                VALUES (:email, :tier, :reason, :expires_at, :created_at)
                ON CONFLICT(email) DO UPDATE SET
                    tier = excluded.tier,
                    reason = excluded.reason,
                    expires_at = excluded.expires_at
                """,
                [grant for grant in grants if str(grant["email"]) not in retired],
            )
            self._conn.commit()

    def transfer_grant(
        self,
        old_email: str,
        new_email: str,
        change_id: str,
        *,
        user_id: str | None = None,
    ) -> bool:
        """Retire an old grant and move it once, with restart-safe source tombstone."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                retired = self._conn.execute(
                    "SELECT change_id, new_email, user_id "
                    "FROM grant_retirements WHERE old_email = ?",
                    (old_email,),
                ).fetchone()
                if retired is not None:
                    valid = (
                        retired["change_id"] == change_id
                        and retired["new_email"] == new_email
                        and (user_id is None or retired["user_id"] in (None, user_id))
                        and self._conn.execute(
                            "SELECT 1 FROM grants WHERE email = ?", (old_email,)
                        ).fetchone()
                        is None
                        and self._conn.execute(
                            "SELECT 1 FROM grants WHERE email = ?", (new_email,)
                        ).fetchone()
                        is not None
                    )
                    self._conn.rollback()
                    return valid
                old = self._conn.execute(
                    "SELECT tier, reason, expires_at, created_at FROM grants WHERE email = ?",
                    (old_email,),
                ).fetchone()
                new = self._conn.execute(
                    "SELECT 1 FROM grants WHERE email = ?", (new_email,)
                ).fetchone()
                if old is None or new is not None:
                    self._conn.rollback()
                    return False
                self._conn.execute(
                    "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (new_email, old["tier"], old["reason"], old["expires_at"], old["created_at"]),
                )
                binding = self._conn.execute(
                    "SELECT user_id, created_at FROM grant_bindings WHERE email = ?", (old_email,)
                ).fetchone()
                if binding is not None:
                    self._conn.execute(
                        "INSERT INTO grant_bindings (email, user_id, created_at) VALUES (?, ?, ?)",
                        (new_email, binding["user_id"], binding["created_at"]),
                    )
                resolved_user_id = (
                    user_id
                    if user_id is not None
                    else (str(binding["user_id"]) if binding is not None else None)
                )
                self._conn.execute("DELETE FROM grants WHERE email = ?", (old_email,))
                self._conn.execute(
                    "INSERT INTO grant_retirements "
                    "(old_email, new_email, change_id, created_at, user_id) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        old_email,
                        new_email,
                        change_id,
                        datetime.now(UTC).isoformat(),
                        resolved_user_id,
                    ),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return True

    def list_grants(self) -> dict[str, dict[str, Any]]:
        """Return persisted grants keyed by normalized email."""
        rows = self._fetch_all("SELECT * FROM grants", ())
        return {str(row["email"]): row for row in rows}

    def get_grant(self, email: str) -> dict[str, Any] | None:
        """Read one persisted grant so revocations are visible to a running resolver."""
        return self._fetch_one("SELECT * FROM grants WHERE email = ?", (email,))

    def get_bound_grant(self, email: str) -> dict[str, Any] | None:
        """Read one grant and its optional account binding in one SQLite snapshot."""
        return self._fetch_one(
            "SELECT grants.*, grant_bindings.user_id AS bound_user_id "
            "FROM grants LEFT JOIN grant_bindings ON grant_bindings.email = grants.email "
            "WHERE grants.email = ?",
            (email,),
        )

    def record_webhook_event(
        self,
        *,
        provider: str,
        event_type: str,
        payload: Mapping[str, object],
        action: str,
        ok: bool,
    ) -> bool:
        """Append a provider webhook event unless it was already recorded."""
        event_key = _webhook_event_key(provider, event_type, payload)
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO webhook_events (
                    event_key, provider, event_type, payload_json, received_at,
                    processed_action, ok
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_key,
                    provider,
                    event_type,
                    payload_json,
                    datetime.now(UTC).isoformat(),
                    action,
                    1 if ok else 0,
                ),
            )
            self._conn.commit()
        return cursor.rowcount == 1

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS schema_version (
                    component TEXT PRIMARY KEY,
                    version INTEGER NOT NULL,
                    applied_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS checkout_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS subscriptions (
                    subscription_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    status TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    current_period_start TEXT NOT NULL,
                    current_period_end TEXT NOT NULL,
                    stripe_subscription_id TEXT,
                    stripe_customer_id TEXT,
                    created_at TEXT NOT NULL,
                    canceled_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_subscriptions_user_created
                    ON subscriptions(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS invoices (
                    invoice_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    subscription_id TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    status TEXT NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_invoices_user_created
                    ON invoices(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS grants (
                    email TEXT PRIMARY KEY,
                    tier TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    expires_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grant_retirements (
                    old_email TEXT PRIMARY KEY,
                    new_email TEXT NOT NULL,
                    change_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    user_id TEXT
                );

                CREATE TABLE IF NOT EXISTS grant_bindings (
                    email TEXT PRIMARY KEY REFERENCES grants(email) ON DELETE CASCADE
                        ON UPDATE CASCADE,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grant_revocations (
                    email TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grant_actions (
                    operation_id TEXT PRIMARY KEY,
                    action TEXT NOT NULL CHECK (action IN ('apply', 'revoke')),
                    target_user_id TEXT NOT NULL,
                    email TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    operator_user_id TEXT NOT NULL,
                    preview_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS stripe_subscription_state (
                    stripe_subscription_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    ended INTEGER NOT NULL CHECK (ended IN (0, 1)),
                    cancel_at_period_end INTEGER NOT NULL CHECK (cancel_at_period_end IN (0, 1)),
                    current_period_end TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    canceled_at TEXT NOT NULL,
                    event_created INTEGER NOT NULL,
                    event_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_subscriptions_stripe_subscription
                    ON subscriptions(stripe_subscription_id);

                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_key TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    processed_action TEXT NOT NULL,
                    ok INTEGER NOT NULL
                );
                """
            )
            retirement_cols = {
                str(row["name"])
                for row in self._conn.execute("PRAGMA table_info(grant_retirements)")
            }
            if "user_id" not in retirement_cols:
                self._conn.execute("ALTER TABLE grant_retirements ADD COLUMN user_id TEXT")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_grant_retirements_user_id "
                "ON grant_retirements(user_id)"
            )
            self._conn.execute(
                """
                INSERT INTO schema_version (component, version, applied_at)
                VALUES ('billing', ?, ?)
                ON CONFLICT(component) DO UPDATE SET
                    version = excluded.version,
                    applied_at = excluded.applied_at
                """,
                (BILLING_SCHEMA_VERSION, datetime.now(UTC).isoformat()),
            )
            self._conn.commit()

    def _execute(self, query: str, parameters: Mapping[str, object]) -> None:
        with self._lock:
            self._conn.execute(query, parameters)
            self._conn.commit()

    def _fetch_one(
        self,
        query: str,
        parameters: tuple[object, ...],
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(query, parameters).fetchone()
        return _row_to_dict(row) if row is not None else None

    def _fetch_all(
        self,
        query: str,
        parameters: tuple[object, ...],
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(query, parameters).fetchall()
        return [_row_to_dict(row) for row in rows]


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(zip(row.keys(), row, strict=True))


def _webhook_event_key(provider: str, event_type: str, payload: Mapping[str, object]) -> str:
    raw_id = payload.get("id")
    if isinstance(raw_id, str) and raw_id:
        return f"{provider}:{event_type}:{raw_id}"
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"{provider}:{event_type}:{digest}"


def _stripe_state(row: Mapping[str, Any]) -> StripeSubscriptionState:
    """Rebuild an applied provider state from its row."""
    return StripeSubscriptionState(
        stripe_subscription_id=str(row["stripe_subscription_id"]),
        user_id=str(row["user_id"]),
        status=str(row["status"]),
        ended=bool(row["ended"]),
        cancel_at_period_end=bool(row["cancel_at_period_end"]),
        current_period_end=str(row["current_period_end"]),
        ended_at=str(row["ended_at"]),
        canceled_at=str(row["canceled_at"]),
        event_created=int(row["event_created"]),
        event_id=str(row["event_id"]),
    )
