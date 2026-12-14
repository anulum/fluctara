# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Billing SQLite Store
"""Tests for the durable SQLite billing store."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from fluctara.billing.sqlite_store import BILLING_SCHEMA_VERSION, SQLiteBillingStore
from fluctara.billing.stripe_lifecycle import StripeSubscriptionState


def test_store_exposes_path_and_closes_connection(tmp_path: Path) -> None:
    """The store reports its file and closes cleanly."""
    billing_db = tmp_path / "billing.db"
    store = SQLiteBillingStore(str(billing_db))

    assert store.path == str(billing_db)
    assert billing_db.exists()

    store.close()


def test_grant_lookup_observes_external_committed_revocation(tmp_path: Path) -> None:
    """A live store reads committed grant changes instead of a startup snapshot."""
    path = tmp_path / "billing.db"
    store = SQLiteBillingStore(str(path))
    store.upsert_grants(
        [
            {
                "email": "grant@example.test",
                "tier": "PRO",
                "reason": "operator",
                "expires_at": None,
                "created_at": "2026-09-19T00:00:00+00:00",
            }
        ]
    )
    assert store.get_grant("grant@example.test") is not None
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("DELETE FROM grants WHERE email=?", ("grant@example.test",)).rowcount == 1
    assert store.get_grant("grant@example.test") is None
    store.close()


def test_complete_checkout_false_for_missing_pending_session(tmp_path: Path) -> None:
    """Completing a checkout that does not exist changes nothing."""
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))

    completed = store.complete_checkout("missing", {}, {})

    assert completed is False
    store.close()


def test_complete_checkout_rolls_back_session_status_on_insert_failure(tmp_path: Path) -> None:
    """A failed subscription insert leaves the checkout pending."""
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))
    store.upsert_checkout_session(
        {
            "session_id": "checkout-1",
            "user_id": "user-1",
            "tier": "PREMIUM",
            "interval": "monthly",
            "amount_cents": 999,
            "currency": "usd",
            "url": "/billing/success",
            "status": "pending",
            "created_at": "2026-06-26T00:00:00+00:00",
        }
    )

    with pytest.raises(sqlite3.Error):
        store.complete_checkout("checkout-1", {"subscription_id": "sub-1"}, {})

    session = store.get_checkout_session("checkout-1")
    assert session is not None
    assert session["status"] == "pending"
    store.close()


_BASE_STATE = StripeSubscriptionState(
    stripe_subscription_id="sub_store",
    user_id="user-1",
    status="active",
    ended=False,
    cancel_at_period_end=False,
    current_period_end="2099-01-01T00:00:00+00:00",
    ended_at="",
    canceled_at="",
    event_created=100,
    event_id="evt_100",
)


def _pending_checkout(store: SQLiteBillingStore, session_id: str = "checkout-stripe") -> None:
    store.upsert_checkout_session(
        {
            "session_id": session_id,
            "user_id": "user-1",
            "tier": "PREMIUM",
            "interval": "monthly",
            "amount_cents": 999,
            "currency": "chf",
            "url": "https://checkout.stripe.com/c/pay/cs_test",
            "status": "pending",
            "created_at": "2026-09-13T00:00:00+00:00",
        }
    )


def _complete(store: SQLiteBillingStore, status: str = "active") -> bool:
    return store.complete_checkout(
        "checkout-stripe",
        {
            "subscription_id": "local-1",
            "user_id": "user-1",
            "tier": "PREMIUM",
            "status": status,
            "interval": "monthly",
            "current_period_start": "2026-09-13T00:00:00+00:00",
            "current_period_end": "2026-10-13T00:00:00+00:00",
            "stripe_subscription_id": "sub_store",
            "stripe_customer_id": "cus_store",
            "created_at": "2026-09-13T00:00:00+00:00",
            "canceled_at": None,
        },
        {
            "invoice_id": "inv-1",
            "user_id": "user-1",
            "subscription_id": "local-1",
            "amount_cents": 999,
            "currency": "chf",
            "status": "paid",
            "period_start": "2026-09-13T00:00:00+00:00",
            "period_end": "2026-10-13T00:00:00+00:00",
            "created_at": "2026-09-13T00:00:00+00:00",
        },
    )


def test_provider_state_is_applied_in_order_and_mirrored_onto_the_subscription(
    tmp_path: Path,
) -> None:
    """States apply in provider order, keep known account and period, and mirror locally."""
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))
    _pending_checkout(store)
    assert _complete(store)
    assert store.apply_stripe_subscription_state(_BASE_STATE) == (None, True)
    scheduled = replace(
        _BASE_STATE,
        cancel_at_period_end=True,
        canceled_at="2026-09-20T00:00:00+00:00",
        event_created=200,
        user_id="",
        current_period_end="",
    )
    previous, applied = store.apply_stripe_subscription_state(scheduled)
    assert (previous, applied) == (_BASE_STATE, True)

    stored = store.get_stripe_subscription_state("sub_store")
    assert stored is not None
    # An event without metadata or period keeps the known account and period.
    assert (stored.user_id, stored.current_period_end) == ("user-1", "2099-01-01T00:00:00+00:00")
    row = store.get_subscription_by_stripe_id("sub_store")
    assert row is not None
    assert (row["status"], row["canceled_at"]) == ("canceled", "2026-09-20T00:00:00+00:00")
    # The provider's period replaces the local estimate made at checkout completion.
    assert row["current_period_end"] == "2099-01-01T00:00:00+00:00"

    stale = replace(_BASE_STATE, event_created=150)
    assert store.apply_stripe_subscription_state(stale) == (stored, False)
    assert store.get_stripe_subscription_state("sub_store") == stored
    store.close()


def test_a_state_recorded_before_completion_applies_when_the_checkout_completes(
    tmp_path: Path,
) -> None:
    """A subscription Stripe ended before completion is stored ended and cannot be rescheduled."""
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))
    _pending_checkout(store)
    ended = replace(
        _BASE_STATE, status="canceled", ended=True, ended_at="2026-09-14T00:00:00+00:00"
    )
    assert store.apply_stripe_subscription_state(ended) == (None, True)
    assert store.get_subscription_by_stripe_id("sub_store") is None

    assert _complete(store)

    row = store.get_subscription_by_stripe_id("sub_store")
    assert row is not None
    assert (row["status"], row["current_period_end"]) == ("ended", "2026-09-14T00:00:00+00:00")
    assert store.cancel_latest_subscription_for_user("user-1", "2026-09-15T00:00:00+00:00") is False
    store.close()


def test_a_version_one_database_gains_ordered_state_and_grant_retirements(tmp_path: Path) -> None:
    """A version 1 billing database upgrades in place without losing either ledger."""
    path = tmp_path / "billing.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE schema_version (component TEXT PRIMARY KEY, version INTEGER NOT NULL,"
            " applied_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO schema_version VALUES ('billing', 1, '2026-06-26T00:00:00+00:00')")
    store = SQLiteBillingStore(str(path))
    store.close()
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute(
            "SELECT version FROM schema_version WHERE component = 'billing'"
        ).fetchone() == (BILLING_SCHEMA_VERSION,)
        assert db.execute("SELECT COUNT(*) FROM stripe_subscription_state").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM grant_retirements").fetchone() == (0,)
    assert BILLING_SCHEMA_VERSION == 5
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM grant_bindings").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM grant_revocations").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM grant_actions").fetchone() == (0,)
        retire_cols = {row[1] for row in db.execute("PRAGMA table_info(grant_retirements)")}
        assert "user_id" in retire_cols


def test_version_four_grant_retirements_upgrades_in_place_with_nullable_user_id(
    tmp_path: Path,
) -> None:
    """A pre-v5 grant_retirements table gains nullable user_id without losing legacy rows."""
    path = tmp_path / "billing_v4.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE schema_version (component TEXT PRIMARY KEY, version INTEGER NOT NULL,"
            " applied_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO schema_version VALUES ('billing', 4, '2026-09-19T00:00:00+00:00')")
        db.execute(
            "CREATE TABLE grant_retirements ("
            "old_email TEXT PRIMARY KEY, new_email TEXT NOT NULL, "
            "change_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO grant_retirements VALUES "
            "('legacy-old@example.test', 'legacy-new@example.test', "
            "'chg-legacy', '2026-09-19T00:00:00+00:00')"
        )
    store = SQLiteBillingStore(str(path))
    store.close()
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute(
            "SELECT version FROM schema_version WHERE component = 'billing'"
        ).fetchone() == (5,)
        row = db.execute(
            "SELECT old_email, new_email, change_id, user_id "
            "FROM grant_retirements WHERE change_id = 'chg-legacy'"
        ).fetchone()
        assert row == ("legacy-old@example.test", "legacy-new@example.test", "chg-legacy", None)


def test_a_failed_state_write_rolls_back(tmp_path: Path) -> None:
    """A failure while mirroring the state rolls back the recorded observation."""
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))
    store._conn.execute("DROP TABLE subscriptions")
    with pytest.raises(sqlite3.Error):
        store.apply_stripe_subscription_state(_BASE_STATE)
    assert store.get_stripe_subscription_state("sub_store") is None
    store.close()
