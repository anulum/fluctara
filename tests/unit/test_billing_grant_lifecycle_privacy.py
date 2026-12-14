# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subject-scoped billing grant lifecycle privacy regression tests
"""Regression tests for subject-scoped billing grant lifecycle rights and holding windows."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.db.models import Base, User
from fluctara.privacy.adapters import (
    SQLiteAuthRightsAdapter,
    SQLiteBillingRightsAdapter,
    _deserialise_holding_windows,
    _parse_iso_utc,
    _serialise_holding_windows,
    _snapshot_subject_holding_windows,
    build_default_adapters,
    read_auth_db_holding_windows,
)
from fluctara.privacy.rights import ComponentStatus, RightsJobStore, RightsOperation


def _foreign_rows(artifact: dict[str, Any], other_user_id: str) -> list[tuple[str, dict[str, Any]]]:
    """Return any exported rows belonging to another subject."""
    found: list[tuple[str, dict[str, Any]]] = []
    for table, rows in artifact.items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and (
                row.get("user_id") == other_user_id or row.get("target_user_id") == other_user_id
            ):
                found.append((table, row))
    return found


def test_reused_retired_address_never_discloses_foreign_subject_rows_legacy_and_v5(
    tmp_path: Path,
) -> None:
    """Reused email after retirement must never expose another subject's rows or later webhooks."""
    # --- Case 1: Legacy unattributed retirement row (user_id IS NULL) ---
    legacy_db = tmp_path / "billing_legacy_reuse.db"
    SQLiteBillingStore(str(legacy_db)).close()
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
        "VALUES ('y@example.test', 'pro', 'team', NULL, '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_bindings (email, user_id, created_at) "
        "VALUES ('y@example.test', 'u-A', '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements (old_email, new_email, change_id, created_at, user_id) "
        "VALUES ('x@example.test', 'y@example.test', 'chg-a', '2026-12-02T00:00:00+00:00', NULL)"
    )
    conn.execute(
        "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
        "VALUES ('x@example.test', 'pro', 'promo', NULL, '2026-12-03T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_bindings (email, user_id, created_at) "
        "VALUES ('x@example.test', 'u-B', '2026-12-03T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_actions "
        "(operation_id, action, target_user_id, email, tier, reason, "
        "operator_user_id, preview_sha256, created_at) "
        "VALUES ('op-b', 'apply', 'u-B', 'x@example.test', 'pro', 'promo', "
        "'op-admin', 'beef', '2026-12-03T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-b', 'polar', 'order.created', '{\"customer_email\":\"x@example.test\"}', "
        "'2026-12-03T00:00:01+00:00', 'recorded', 1)"
    )
    conn.commit()
    conn.close()

    emails = {"u-A": "y@example.test", "u-B": "x@example.test"}
    adapter = SQLiteBillingRightsAdapter(str(legacy_db), email_getter=emails.get)

    for op in (RightsOperation.ACCESS, RightsOperation.PORTABILITY):
        res = adapter.process(op, "u-A", f"job-a-{op.value}")
        assert res.status == ComponentStatus.COMPLETED
        assert isinstance(res.artifact, dict)
        assert _foreign_rows(res.artifact, "u-B") == []
        assert "grant_actions" not in res.artifact
        assert "grant_retirements" not in res.artifact
        assert "webhook_events" not in res.artifact
        assert sorted(res.artifact) == ["grant_bindings", "grants"]
        assert len(res.artifact["grant_bindings"]) == 1
        assert res.artifact["grant_bindings"][0]["user_id"] == "u-A"

    erased_a = adapter.process(RightsOperation.ERASURE, "u-A", "job-a-erase")
    assert erased_a.status == ComponentStatus.RETAINED
    assert erased_a.action_code == "billing.owner_decision_required"
    assert erased_a.record_count == 2  # Strictly u-A's 1 grant + 1 binding

    # --- Case 2: v5 attributed retirement row (user_id='u-A') + reused x@ held by u-B ---
    v5_db = tmp_path / "billing_v5_reuse.db"
    store = SQLiteBillingStore(str(v5_db))
    store.upsert_grants(
        [
            {
                "email": "x@example.test",
                "tier": "pro",
                "reason": "team",
                "expires_at": None,
                "created_at": "2026-12-01T00:00:00+00:00",
            }
        ]
    )
    store._conn.execute(
        "INSERT INTO grant_bindings (email, user_id, created_at) "
        "VALUES ('x@example.test', 'u-A', '2026-12-01T00:00:00+00:00')"
    )
    store._conn.commit()
    assert store.transfer_grant("x@example.test", "y@example.test", "chg-v5", user_id="u-A")
    assert store.transfer_grant("x@example.test", "y@example.test", "chg-v5", user_id="u-A")
    assert not store.transfer_grant("x@example.test", "y@example.test", "chg-v5", user_id="u-B")

    after_retirement = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    before_retirement = "2026-11-20T00:00:00+00:00"
    store._conn.execute(
        "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
        "VALUES ('x@example.test', 'pro', 'promo', NULL, ?)",
        (after_retirement,),
    )
    store._conn.execute(
        "INSERT INTO grant_bindings (email, user_id, created_at)"
        " VALUES ('x@example.test', 'u-B', ?)",
        (after_retirement,),
    )
    store._conn.execute(
        "INSERT INTO grant_actions "
        "(operation_id, action, target_user_id, email, tier, reason, "
        "operator_user_id, preview_sha256, created_at) "
        "VALUES ('op-b-v5', 'apply', 'u-B', 'x@example.test', 'pro', 'promo', "
        "'op-admin', 'beef', ?)",
        (after_retirement,),
    )
    store._conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-a-v5-old', 'polar', 'order.paid', '{\"customer_email\":\"x@example.test\"}', "
        "?, 'recorded', 1)",
        (before_retirement,),
    )
    store._conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-b-v5-new', 'polar', 'order.paid', '{\"customer_email\":\"x@example.test\"}', "
        "?, 'recorded', 1)",
        (after_retirement,),
    )
    store._conn.commit()
    store.close()

    # Standalone (no auth.db holding windows): x@ has unknown arrival, so webhook fails closed
    adapter_v5_standalone = SQLiteBillingRightsAdapter(str(v5_db), email_getter=emails.get)
    res_v5_standalone = adapter_v5_standalone.process(
        RightsOperation.ACCESS, "u-A", "job-v5-standalone"
    )
    assert res_v5_standalone.status == ComponentStatus.COMPLETED
    assert isinstance(res_v5_standalone.artifact, dict)
    assert _foreign_rows(res_v5_standalone.artifact, "u-B") == []
    assert "webhook_events" not in res_v5_standalone.artifact
    assert sorted(res_v5_standalone.artifact) == ["grant_bindings", "grant_retirements", "grants"]
    assert res_v5_standalone.artifact["grant_retirements"][0]["user_id"] == "u-A"

    # With auth holding windows wired: u-A's pre-departure event correlates, u-B's stays out
    retire_dt = datetime.fromisoformat(
        res_v5_standalone.artifact["grant_retirements"][0]["created_at"]
    )
    arr_dt = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
    adapter_v5 = SQLiteBillingRightsAdapter(
        str(v5_db),
        email_getter=emails.get,
        holding_windows_getter=lambda uid: (
            {"x@example.test": [(arr_dt, retire_dt)], "y@example.test": [(retire_dt, None)]}
            if uid == "u-A"
            else None
        ),
    )
    for op in (RightsOperation.ACCESS, RightsOperation.PORTABILITY):
        res_v5 = adapter_v5.process(op, "u-A", f"job-v5-{op.value}")
        assert res_v5.status == ComponentStatus.COMPLETED
        assert isinstance(res_v5.artifact, dict)
        assert _foreign_rows(res_v5.artifact, "u-B") == []
        assert "grant_actions" not in res_v5.artifact
        assert [ev["event_key"] for ev in res_v5.artifact["webhook_events"]] == ["ev-a-v5-old"]
        assert sorted(res_v5.artifact) == [
            "grant_bindings",
            "grant_retirements",
            "grants",
            "webhook_events",
        ]
        assert res_v5.artifact["grant_retirements"][0]["user_id"] == "u-A"

    erased_v5 = adapter_v5.process(RightsOperation.ERASURE, "u-A", "job-v5-erase")
    assert erased_v5.status == ComponentStatus.RETAINED
    assert (
        erased_v5.record_count == 4
    )  # u-A's grant + binding + v5 retirement + pre-departure event


@pytest.mark.parametrize("retire_user_id", ["u-A", None])
def test_retired_address_webhook_holding_windows_for_v5_and_legacy(
    tmp_path: Path,
    retire_user_id: str | None,
) -> None:
    """Retired addresses correlate webhooks strictly inside their [arrival, departure] window."""
    db = tmp_path / f"billing_window_{retire_user_id or 'legacy'}.db"
    SQLiteBillingStore(str(db)).close()
    conn = sqlite3.connect(db)
    # Chain: x0@ -(2026-11-10)-> x1@ -(2026-12-02)-> y@ (u-A's current email).
    # Subject B later reuses x1@ and purchases without any grant_* rows on x1@.
    conn.execute(
        "INSERT INTO grants (email, tier, reason, expires_at, created_at) "
        "VALUES ('y@example.test', 'pro', 'team', NULL, '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_bindings (email, user_id, created_at) "
        "VALUES ('y@example.test', 'u-A', '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements (old_email, new_email, change_id, created_at, user_id) "
        "VALUES ('x0@example.test', 'x1@example.test', 'chg-0', '2026-11-10T00:00:00+00:00', ?)",
        (retire_user_id,),
    )
    conn.execute(
        "INSERT INTO grant_retirements (old_email, new_email, change_id, created_at, user_id) "
        "VALUES ('x1@example.test', 'y@example.test', 'chg-1', '2026-12-02T00:00:00+00:00', ?)",
        (retire_user_id,),
    )
    # Pre-arrival event on x1@ (before 2026-11-10) -> OUT
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-before-arrival', 'polar', 'order.paid', "
        '\'{"customer_email":"x1@example.test","order":"prior"}\', '
        "'2026-11-05T00:00:00+00:00', 'recorded', 1)"
    )
    # A's event on x1@ during holding window (naive UTC timestamp) -> IN
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-A-old', 'polar', 'order.paid', "
        '\'{"customer_email":"x1@example.test","order":"A-1"}\', '
        "'2026-11-20T00:00:00', 'recorded', 1)"
    )
    # B's event on reused x1@ after A's departure (after 2026-12-02), with no grant_* rows -> OUT
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-B-new', 'polar', 'order.paid', "
        '\'{"customer_email":"x1@example.test","order":"B-7"}\', '
        "'2026-12-05T00:00:00+00:00', 'recorded', 1)"
    )
    # Malformed and empty received_at on retired address fail closed -> OUT
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-bad-ts', 'polar', 'order.paid', "
        '\'{"customer_email":"x1@example.test"}\', '
        "'not-a-timestamp', 'recorded', 1)"
    )
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-empty-ts', 'polar', 'order.paid', "
        '\'{"customer_email":"x1@example.test"}\', '
        "'', 'recorded', 1)"
    )
    # Unbounded subject_id event stays included regardless of timestamp -> IN
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-A-subject', 'polar', 'order.paid', "
        '\'{"external_customer_id":"u-A"}\', '
        "'2026-12-10T00:00:00+00:00', 'recorded', 1)"
    )
    # Corrupt retirement created_at fails closed (no webhook correlated for bad-ret@)
    conn.execute(
        "INSERT INTO grant_retirements (old_email, new_email, change_id, created_at, user_id) "
        "VALUES ('bad-ret@example.test', 'x0@example.test', 'chg-bad-ts', 'invalid-ts', ?)",
        (retire_user_id,),
    )
    conn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-bad-ret', 'polar', 'order.paid', "
        '\'{"customer_email":"bad-ret@example.test"}\', '
        "'2026-10-01T00:00:00+00:00', 'recorded', 1)"
    )
    conn.commit()
    conn.close()

    emails = {"u-A": "y@example.test", "u-B": "x1@example.test"}
    adapter = SQLiteBillingRightsAdapter(str(db), email_getter=emails.get)
    for op in (RightsOperation.ACCESS, RightsOperation.PORTABILITY):
        res = adapter.process(op, "u-A", f"job-win-{op.value}")
        assert res.status == ComponentStatus.COMPLETED
        assert isinstance(res.artifact, dict)
        keys = sorted(ev["event_key"] for ev in res.artifact["webhook_events"])
        assert keys == ["ev-A-old", "ev-A-subject"]
        assert "ev-B-new" not in keys
        assert "ev-before-arrival" not in keys
        assert "ev-bad-ts" not in keys
        assert "ev-empty-ts" not in keys
        assert "ev-bad-ret" not in keys


def test_legacy_backward_walk_foreign_stops_revocations_actions_and_pre_v5_schema(
    tmp_path: Path,
) -> None:
    """Backward legacy walk stops at foreign revocations/actions and works on pre-v5 tables."""
    pre_v5_db = tmp_path / "billing_pre_v5.db"
    conn = sqlite3.connect(pre_v5_db)
    conn.executescript(
        """
        CREATE TABLE grants (
            email TEXT PRIMARY KEY, tier TEXT NOT NULL, reason TEXT NOT NULL,
            expires_at TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE grant_retirements (
            old_email TEXT PRIMARY KEY, new_email TEXT NOT NULL,
            change_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
        );
        CREATE TABLE grant_revocations (
            email TEXT PRIMARY KEY, user_id TEXT NOT NULL,
            operation_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
        );
        CREATE TABLE grant_actions (
            operation_id TEXT PRIMARY KEY, action TEXT NOT NULL,
            target_user_id TEXT NOT NULL, email TEXT NOT NULL,
            tier TEXT NOT NULL, reason TEXT NOT NULL,
            operator_user_id TEXT NOT NULL, preview_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE webhook_events (
            event_key TEXT PRIMARY KEY, provider TEXT NOT NULL,
            event_type TEXT NOT NULL, payload_json TEXT NOT NULL,
            received_at TEXT NOT NULL, processed_action TEXT NOT NULL,
            ok INTEGER NOT NULL
        );
        """
    )
    conn.execute(
        "INSERT INTO grant_retirements VALUES "
        "('blocked-rev@example.test', 'ancient@example.test', "
        "'chg-rev-stop', '2026-11-29T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements VALUES "
        "('ancient@example.test', 'oldest@example.test', 'chg-0', '2026-11-30T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements VALUES "
        "('oldest@example.test', 'old@example.test', 'chg-1', '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements VALUES "
        "('old@example.test', 'current@example.test', 'chg-2', '2026-12-02T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_retirements VALUES "
        "('blocked-act@example.test', 'old@example.test', "
        "'chg-act-stop', '2026-11-28T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_revocations VALUES "
        "('blocked-rev@example.test', 'u-foreign', 'op-frev', '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_actions VALUES "
        "('op-fact', 'apply', 'u-foreign', 'blocked-act@example.test', 'pro', 'p', "
        "'op-admin', 'aaaa', '2026-12-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_revocations VALUES "
        "('old@example.test', 'u-revoked', 'op-rev-1', '2026-12-03T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO grant_actions VALUES "
        "('op-act-1', 'revoke', 'u-revoked', 'oldest@example.test', 'pro', 'ended', "
        "'op-admin', 'deadbeef', '2026-12-03T00:00:00+00:00')"
    )
    # Intermediate hop oldest@ has bounded window [2026-11-30, 2026-12-01] -> correlates.
    # Initial address ancient@ has no arrival bound in billing.db -> fails closed.
    conn.execute(
        "INSERT INTO webhook_events VALUES "
        "('ev-ok', 'polar', 'order.updated', '{\"customer_email\":\"oldest@example.test\"}', "
        "'2026-11-30T12:00:00+00:00', 'recorded', 1)"
    )
    conn.execute(
        "INSERT INTO webhook_events VALUES "
        "('ev-ancient-no-arrival', 'polar', 'order.updated', "
        '\'{"customer_email":"ancient@example.test"}\', '
        "'2026-11-25T00:00:00+00:00', 'recorded', 1)"
    )
    conn.execute(
        "INSERT INTO webhook_events VALUES "
        "('ev-foreign', 'polar', 'order.updated', "
        '\'{"customer_email":"blocked-rev@example.test"}\', '
        "'2026-11-25T00:00:00+00:00', 'recorded', 1)"
    )
    conn.commit()
    conn.close()

    adapter = SQLiteBillingRightsAdapter(
        str(pre_v5_db),
        email_getter=lambda uid: "current@example.test" if uid == "u-revoked" else None,
    )
    exported = adapter.process(RightsOperation.ACCESS, "u-revoked", "job-pre-v5")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    assert _foreign_rows(exported.artifact, "u-foreign") == []
    change_ids = {row["change_id"] for row in exported.artifact["grant_retirements"]}
    assert change_ids == {"chg-0", "chg-1", "chg-2"}
    assert len(exported.artifact["grant_revocations"]) == 1
    assert len(exported.artifact["grant_actions"]) == 1
    assert [ev["event_key"] for ev in exported.artifact["webhook_events"]] == ["ev-ok"]

    erased = adapter.process(RightsOperation.ERASURE, "u-revoked", "job-pre-v5-erase")
    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "billing.owner_decision_required"
    assert erased.record_count == 6  # 3 retirements + 1 revocation + 1 action + 1 webhook

    nobody = adapter.process(RightsOperation.ERASURE, "u-nobody", "job-empty")
    assert nobody.status == ComponentStatus.COMPLETED
    assert nobody.action_code == "billing.no_subject_rows"
    assert nobody.record_count == 0


def test_subscription_billing_threads_user_id_into_v5_grant_retirements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """approve_access_grant_transition persists user_id on grant_retirements for unbound grants."""
    db_path = tmp_path / "billing_transition.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(db_path))
    store = SQLiteBillingStore(str(db_path))
    store.upsert_grants(
        [
            {
                "email": "old-unbound@example.test",
                "tier": "pro",
                "reason": "founder",
                "expires_at": None,
                "created_at": "2026-12-01T00:00:00+00:00",
            }
        ]
    )
    store.close()
    engine = SubscriptionBilling()
    approved, transferred = engine.approve_access_grant_transition(
        "old-unbound@example.test",
        "new-unbound@example.test",
        "chg-unbound-1",
        user_id="u-unbound",
    )
    assert (approved, transferred) == (True, True)
    approved_2, transferred_2 = engine.approve_access_grant_transition(
        "old-unbound@example.test",
        "new-unbound@example.test",
        "chg-unbound-1",
        user_id="u-unbound",
    )
    assert (approved_2, transferred_2) == (True, True)

    with closing(sqlite3.connect(db_path)) as check, check:
        row = check.execute(
            "SELECT user_id FROM grant_retirements WHERE change_id = ?", ("chg-unbound-1",)
        ).fetchone()
    assert row == ("u-unbound",)

    adapter = SQLiteBillingRightsAdapter(str(db_path))
    res = adapter.process(RightsOperation.ACCESS, "u-unbound", "job-unbound")
    assert res.status == ComponentStatus.COMPLETED
    assert isinstance(res.artifact, dict)
    assert [r["change_id"] for r in res.artifact["grant_retirements"]] == ["chg-unbound-1"]


@pytest.mark.parametrize("retire_user_id", ["u-A", None])
def test_prior_holder_events_excluded_standalone_and_with_auth_holding_windows(
    tmp_path: Path,
    retire_user_id: str | None,
) -> None:
    """Earlier holder events stay out standalone (fail-closed) and with auth.db holding windows."""
    billing_db = tmp_path / f"billing_prior_{retire_user_id or 'legacy'}.db"
    SQLiteBillingStore(str(billing_db)).close()
    bconn = sqlite3.connect(billing_db)
    ev_sql = (
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES (?, 'polar', 'order.paid', ?, ?, 'recorded', 1)"
    )
    # C held x@ first (no grant), bought on 2026-10-01 -> MUST stay out
    bconn.execute(
        ev_sql, ("ev-C-prior", '{"customer_email":"x@example.test"}', "2026-10-01T00:00:00+00:00")
    )
    # D held y@ earlier (before A changed x@ -> y@ on 2026-12-02) -> MUST stay out with auth windows
    bconn.execute(
        ev_sql,
        ("ev-D-prior-current", '{"customer_email":"y@example.test"}', "2026-09-15T00:00:00+00:00"),
    )
    # A registered x@ on 2026-11-01, bought on 2026-11-20 -> IN with auth, fail-closed standalone
    bconn.execute(
        ev_sql, ("ev-A-own", '{"customer_email":"x@example.test"}', "2026-11-20T00:00:00+00:00")
    )
    # A bought on y@ after changing x@ -> y@ on 2026-12-02 -> IN
    bconn.execute(
        ev_sql, ("ev-A-curr", '{"customer_email":"y@example.test"}', "2026-12-04T00:00:00+00:00")
    )
    # B later took x@ and bought on 2026-12-05 -> MUST stay out
    bconn.execute(
        ev_sql, ("ev-B-later", '{"customer_email":"x@example.test"}', "2026-12-05T00:00:00+00:00")
    )
    bconn.execute(
        "INSERT INTO grants VALUES ('y@example.test','pro','team',NULL,'2026-11-21T00:00:00+00:00')"
    )
    bconn.execute(
        "INSERT INTO grant_bindings VALUES ('y@example.test','u-A','2026-11-21T00:00:00+00:00')"
    )
    bconn.execute(
        "INSERT INTO grant_retirements (old_email, new_email, change_id, created_at, user_id) "
        "VALUES ('x@example.test','y@example.test','chg-a','2026-12-02T00:00:00+00:00',?)",
        (retire_user_id,),
    )
    bconn.commit()
    bconn.close()

    # 1. Standalone adapter (no auth.db): x@ has no arrival bound -> fails closed (no ev-C-prior!)
    standalone = SQLiteBillingRightsAdapter(
        str(billing_db),
        email_getter=lambda uid: "y@example.test" if uid == "u-A" else None,
    )
    res_standalone = standalone.process(RightsOperation.ACCESS, "u-A", "job-standalone")
    assert res_standalone.status == ComponentStatus.COMPLETED
    assert isinstance(res_standalone.artifact, dict)
    standalone_keys = sorted(
        ev["event_key"] for ev in res_standalone.artifact.get("webhook_events", [])
    )
    assert "ev-C-prior" not in standalone_keys
    assert "ev-A-own" not in standalone_keys
    assert "ev-B-later" not in standalone_keys
    assert [r["change_id"] for r in res_standalone.artifact["grant_retirements"]] == ["chg-a"]

    # 2. Auth.db holding windows: A gets ONLY [2026-11-01, 2026-12-02] on x@ and [2026-12-02, None]
    auth_db = tmp_path / f"auth_prior_{retire_user_id or 'legacy'}.db"
    aconn = sqlite3.connect(auth_db)
    aconn.executescript(
        """
        CREATE TABLE users (
            id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE email_change_requests (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, old_email TEXT NOT NULL,
            new_email TEXT NOT NULL, consumed_at TEXT
        );
        """
    )
    aconn.execute("INSERT INTO users VALUES ('u-A', 'y@example.test', '2026-11-01T00:00:00+00:00')")
    aconn.execute(
        "INSERT INTO email_change_requests VALUES "
        "('chg-a', 'u-A', 'x@example.test', 'y@example.test', '2026-12-02T00:00:00+00:00')"
    )
    aconn.commit()
    aconn.close()

    auth_wired = SQLiteBillingRightsAdapter(
        str(billing_db),
        email_getter=lambda uid: "y@example.test" if uid == "u-A" else None,
        holding_windows_getter=lambda uid: read_auth_db_holding_windows(str(auth_db), uid),
    )
    res_auth = auth_wired.process(RightsOperation.ACCESS, "u-A", "job-auth")
    assert res_auth.status == ComponentStatus.COMPLETED
    assert isinstance(res_auth.artifact, dict)
    auth_keys = sorted(ev["event_key"] for ev in res_auth.artifact["webhook_events"])
    assert auth_keys == ["ev-A-curr", "ev-A-own"]


def test_build_default_adapters_holding_windows_cycling_and_resumed_erasure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """build_default_adapters wires auth.db holding windows across access, erasure, and restart."""
    auth_db = tmp_path / "auth.db"
    billing_db = tmp_path / "billing.db"
    rights_db = tmp_path / "rights.db"
    mail_db = tmp_path / "mail.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))

    # Auth DB with address cycle: a@ [11-01, 11-15] -> b@ [11-15, 12-01] -> a@ [12-01, None]
    aconn = sqlite3.connect(auth_db)
    aconn.executescript(
        """
        CREATE TABLE users (
            id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE email_change_requests (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, old_email TEXT NOT NULL,
            new_email TEXT NOT NULL, consumed_at TEXT
        );
        """
    )
    aconn.execute(
        "INSERT INTO users VALUES ('u-cycle', 'a@example.test', '2026-11-01T00:00:00+00:00')"
    )
    aconn.execute(
        "INSERT INTO email_change_requests VALUES "
        "('c1', 'u-cycle', 'a@example.test', 'b@example.test', '2026-11-15T00:00:00+00:00')"
    )
    aconn.execute(
        "INSERT INTO email_change_requests VALUES "
        "('c2', 'u-cycle', 'b@example.test', 'a@example.test', '2026-12-01T00:00:00+00:00')"
    )
    aconn.commit()
    aconn.close()

    SQLiteBillingStore(str(billing_db)).close()
    bconn = sqlite3.connect(billing_db)
    ev_sql = (
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES (?, 'polar', 'order.paid', ?, ?, 'recorded', 1)"
    )
    # Earlier holder on a@ (before 11-01) -> OUT
    bconn.execute(
        ev_sql, ("ev-prior-a", '{"customer_email":"a@example.test"}', "2026-10-15T00:00:00+00:00")
    )
    # Subject during first holding of a@ -> IN
    bconn.execute(
        ev_sql, ("ev-a-1", '{"customer_email":"a@example.test"}', "2026-11-10T00:00:00+00:00")
    )
    # Another holder on a@ during gap [11-15, 12-01] -> OUT
    bconn.execute(
        ev_sql, ("ev-gap-a", '{"customer_email":"a@example.test"}', "2026-11-20T00:00:00+00:00")
    )
    # Subject on b@ during [11-15, 12-01] -> IN
    bconn.execute(
        ev_sql, ("ev-b-1", '{"customer_email":"b@example.test"}', "2026-11-22T00:00:00+00:00")
    )
    # Subject during second holding of a@ -> IN
    bconn.execute(
        ev_sql, ("ev-a-2", '{"customer_email":"a@example.test"}', "2026-12-03T00:00:00+00:00")
    )
    # Future post-erasure holder on a@ -> OUT on erasure due to cap_open_at
    future_ts = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    bconn.execute(ev_sql, ("ev-future-a", '{"customer_email":"a@example.test"}', future_ts))
    bconn.commit()
    bconn.close()

    # Pre-migration rights_erasure_context (without billing_windows_sealed) upgrades cleanly
    bootstrap = RightsJobStore(str(rights_db), hmac_key=b"test-hmac-key")
    bootstrap.close()
    rconn = sqlite3.connect(rights_db)
    rconn.executescript(
        """
        DROP TABLE rights_erasure_context;
        CREATE TABLE rights_erasure_context (
            job_id TEXT PRIMARY KEY, subject_id TEXT NOT NULL,
            billing_email_sealed TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """
    )
    rconn.commit()
    rconn.close()

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    store = RightsJobStore(str(rights_db), hmac_key=b"test-hmac-key")
    try:
        # Verify unsealed and sealed round-trip on RightsJobStore.erasure_billing_windows
        job_row = store.create_job("u-cycle", RightsOperation.ERASURE, "idem-cycle")
        job_id = str(job_row["job_id"])
        assert store.erasure_billing_windows("u-cycle", job_id) is None

        adapters = build_default_adapters(db, store)
        auth_adapter = next(a for a in adapters if isinstance(a, SQLiteAuthRightsAdapter))
        billing_adapter = next(a for a in adapters if isinstance(a, SQLiteBillingRightsAdapter))

        # Access before erasure: excludes ev-prior-a and ev-gap-a
        acc = billing_adapter.process(RightsOperation.ACCESS, "u-cycle", "job-access-live")
        assert acc.status == ComponentStatus.COMPLETED
        assert isinstance(acc.artifact, dict)
        assert sorted(ev["event_key"] for ev in acc.artifact["webhook_events"]) == [
            "ev-a-1",
            "ev-a-2",
            "ev-b-1",
            "ev-future-a",
        ]

        # Prepare erasure (idempotent second call hits cache), then auth deletes users/requests
        billing_adapter.prepare_erasure("u-cycle", job_id)
        billing_adapter.prepare_erasure("u-cycle", job_id)
        assert store.erasure_billing_windows("u-cycle", job_id) is not None
        auth_adapter.process(RightsOperation.ERASURE, "u-cycle", job_id)

        # Fresh adapter instance simulates crash-restart reading sealed windows from rights.db
        fresh_adapters = build_default_adapters(db, store)
        fresh_billing = next(a for a in fresh_adapters if isinstance(a, SQLiteBillingRightsAdapter))
        erased = fresh_billing.process(RightsOperation.ERASURE, "u-cycle", job_id)
        assert erased.status == ComponentStatus.RETAINED
        assert erased.record_count == 3  # ev-a-1, ev-b-1, ev-a-2 (ev-future-a capped out!)

        # Exercise PHI seal enabled path + pre-existing NULL billing_windows_sealed UPDATE path
        monkeypatch.setenv(
            "FLUCTARA_PHI_ENCRYPTION_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
        )
        job_seal = str(store.create_job("u-seal", RightsOperation.ERASURE, "idem-seal")["job_id"])
        store.record_erasure_billing_email("u-seal", job_seal, "s@example.test")
        assert store.erasure_billing_windows("u-seal", job_seal) is None
        store.record_erasure_billing_email(
            "u-seal",
            job_seal,
            "s@example.test",
            holding_windows={"s@example.test": [("2026-11-01T00:00:00+00:00", None)]},
        )
        assert store.erasure_billing_windows("u-seal", job_seal) == {
            "s@example.test": [("2026-11-01T00:00:00+00:00", None)]
        }
    finally:
        store.close()
        db.close()
        engine.dispose()


def test_holding_window_helpers_orm_fallback_and_corrupt_timestamps_fail_closed(
    tmp_path: Path,
) -> None:
    """Holding-window helpers cover ORM fallback, absent tables, and corrupt timestamps."""
    # _parse_iso_utc handles aware and naive datetime objects directly
    naive_dt = datetime(2026, 11, 1, 12, 0)
    assert _parse_iso_utc(naive_dt) == datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
    assert _parse_iso_utc(datetime(2026, 11, 1, 12, 0, tzinfo=UTC)) == datetime(
        2026, 11, 1, 12, 0, tzinfo=UTC
    )

    # read_auth_db_holding_windows edge cases
    assert read_auth_db_holding_windows(":memory:", "u-1") is None
    assert read_auth_db_holding_windows(str(tmp_path / "missing.db"), "u-1") is None

    empty_auth = tmp_path / "empty_auth.db"
    sqlite3.connect(empty_auth).close()
    assert read_auth_db_holding_windows(str(empty_auth), "u-1") is None

    auth_edge = tmp_path / "auth_edge.db"
    conn = sqlite3.connect(auth_edge)
    conn.executescript(
        """
        CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE email_change_requests (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, old_email TEXT NOT NULL,
            new_email TEXT NOT NULL, consumed_at TEXT
        );
        """
    )
    conn.execute("INSERT INTO users VALUES ('u-bad-created', 'a@example.test', 'not-a-date')")
    conn.execute(
        "INSERT INTO users VALUES ('u-bad-change', 'b@example.test', '2026-11-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO email_change_requests VALUES "
        "('c-bad', 'u-bad-change', 'old@example.test', 'b@example.test', 'bogus')"
    )
    conn.execute("INSERT INTO users VALUES ('u-blank-email', '   ', '2026-11-01T00:00:00+00:00')")
    conn.commit()
    conn.close()
    assert read_auth_db_holding_windows(str(auth_edge), "u-missing") is None
    assert read_auth_db_holding_windows(str(auth_edge), "u-bad-created") == {}
    assert read_auth_db_holding_windows(str(auth_edge), "u-bad-change") == {}
    assert read_auth_db_holding_windows(str(auth_edge), "u-blank-email") == {}

    # Auth DB without email_change_requests table still builds window from users.created_at
    users_only = tmp_path / "users_only.db"
    uconn = sqlite3.connect(users_only)
    uconn.execute(
        "CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    uconn.execute(
        "INSERT INTO users VALUES ('u-only', 'only@example.test', '2026-11-01T00:00:00+00:00')"
    )
    uconn.commit()
    uconn.close()
    assert read_auth_db_holding_windows(str(users_only), "u-only") == {
        "only@example.test": [(datetime(2026, 11, 1, 0, 0, tzinfo=UTC), None)]
    }

    # Corrupt auth windows ({}) strip email from unbounded identifiers -> fails closed
    billing_db = tmp_path / "billing_corrupt.db"
    SQLiteBillingStore(str(billing_db)).close()
    bconn = sqlite3.connect(billing_db)
    bconn.execute(
        "INSERT INTO webhook_events "
        "(event_key, provider, event_type, payload_json, received_at, processed_action, ok) "
        "VALUES ('ev-x', 'polar', 'order.paid', '{\"customer_email\":\"a@example.test\"}', "
        "'2026-11-10T00:00:00+00:00', 'recorded', 1)"
    )
    bconn.commit()
    bconn.close()
    corrupt_adapter = SQLiteBillingRightsAdapter(
        str(billing_db),
        email_getter=lambda _uid: "a@example.test",
        holding_windows_getter=lambda _uid: {},
    )
    corrupt_res = corrupt_adapter.process(RightsOperation.ACCESS, "u-bad-created", "job-corrupt")
    assert corrupt_res.artifact == {}
    no_email_adapter = SQLiteBillingRightsAdapter(
        str(billing_db),
        holding_windows_getter=lambda _uid: {},
    )
    assert (
        no_email_adapter.process(RightsOperation.ACCESS, "u-bad-created", "job-none").artifact == {}
    )

    # Serialise / deserialise helpers including corrupt start and end timestamps
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
    t1 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    serialised = _serialise_holding_windows({"a@example.test": [(t0, t1), (t1, None)]})
    assert _deserialise_holding_windows(serialised) == {"a@example.test": [(t0, t1), (t1, None)]}
    assert _deserialise_holding_windows({"a@example.test": [("bad-start", None)]}) == {}
    assert _deserialise_holding_windows({"a@example.test": [(t0.isoformat(), "bad-end")]}) == {}

    # ORM User fallback in _snapshot_subject_holding_windows
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        assert _snapshot_subject_holding_windows(db, ":memory:", "u-absent") is None
        db.add(
            User(
                id="u-orm",
                email="orm@example.test",
                display_name="ORM User",
                password_hash="not-used",
                created_at=naive_dt,
            )
        )
        db.commit()
        snap = _snapshot_subject_holding_windows(db, ":memory:", "u-orm")
        assert snap == {"orm@example.test": [(datetime(2026, 11, 1, 12, 0, tzinfo=UTC), None)]}
        # Corrupt/empty ORM created_at fails closed to {}
        db.add(
            User(
                id="u-orm-bad",
                email="bad@example.test",
                display_name="Bad User",
                password_hash="not-used",
                created_at=naive_dt,
            )
        )
        db.commit()
        db.execute(text("UPDATE users SET created_at = '' WHERE id = 'u-orm-bad'"))
        db.commit()
        assert _snapshot_subject_holding_windows(db, ":memory:", "u-orm-bad") == {}
    finally:
        db.close()
        engine.dispose()
