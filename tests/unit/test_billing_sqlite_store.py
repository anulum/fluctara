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
from pathlib import Path

import pytest

from fluctara.billing.sqlite_store import SQLiteBillingStore


def test_store_exposes_path_and_closes_connection(tmp_path: Path) -> None:
    billing_db = tmp_path / "billing.db"
    store = SQLiteBillingStore(str(billing_db))

    assert store.path == str(billing_db)
    assert billing_db.exists()

    store.close()


def test_complete_checkout_false_for_missing_pending_session(tmp_path: Path) -> None:
    store = SQLiteBillingStore(str(tmp_path / "billing.db"))

    completed = store.complete_checkout("missing", {}, {})

    assert completed is False
    store.close()


def test_complete_checkout_rolls_back_session_status_on_insert_failure(tmp_path: Path) -> None:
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
