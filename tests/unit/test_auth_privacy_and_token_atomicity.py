# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regression tests for passkey recovery handoff rights and atomic token consumption
"""Regression tests for passkey recovery handoffs rights coverage and email token atomicity."""

from __future__ import annotations

import hmac
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from fluctara.platform.account_recovery_service import _CREATE_RECOVERY_HANDOFFS
from fluctara.platform.email_verification_store import (
    ConsumedEmailVerificationToken,
    EmailVerificationStore,
)
from fluctara.privacy.adapters import SQLiteAuthRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation


def test_passkey_recovery_handoffs_exported_and_erased_by_auth_adapter(tmp_path: Path) -> None:
    """Auth rights adapter exports and erases passkey_recovery_handoffs per subject."""
    auth_db = tmp_path / "auth.db"
    conn = sqlite3.connect(auth_db)
    conn.execute(
        "CREATE TABLE users "
        "(id TEXT PRIMARY KEY, email TEXT NOT NULL, security_epoch INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(_CREATE_RECOVERY_HANDOFFS)
    conn.execute(
        "INSERT INTO users (id, email, security_epoch) "
        "VALUES ('u-target', 'target@example.test', 1)"
    )
    conn.execute(
        "INSERT INTO users (id, email, security_epoch) VALUES ('u-other', 'other@example.test', 0)"
    )
    conn.execute(
        "INSERT INTO passkey_recovery_handoffs "
        "(token_id, user_id, email, created_at, refresh_revoked_at, alert_queued_at) "
        "VALUES ('tok-1', 'u-target', 'target@example.test', '2026-12-06T00:00:00+00:00', "
        "'2026-12-06T00:00:01+00:00', '2026-12-06T00:00:02+00:00')"
    )
    conn.execute(
        "INSERT INTO passkey_recovery_handoffs "
        "(token_id, user_id, email, created_at, refresh_revoked_at, alert_queued_at) "
        "VALUES ('tok-2', 'u-other', 'other@example.test', '2026-12-06T00:00:00+00:00', NULL, NULL)"
    )
    conn.commit()
    conn.close()

    adapter = SQLiteAuthRightsAdapter(str(auth_db))
    exported = adapter.process(RightsOperation.ACCESS, "u-target", "job-access")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    handoffs = exported.artifact.get("passkey_recovery_handoffs")
    assert isinstance(handoffs, list)
    assert len(handoffs) == 1
    assert handoffs[0]["token_id"] == "tok-1"
    assert handoffs[0]["email"] == "target@example.test"

    erased = adapter.process(RightsOperation.ERASURE, "u-target", "job-erase")
    assert erased.status == ComponentStatus.COMPLETED
    assert erased.record_count >= 2

    check = sqlite3.connect(auth_db)
    try:
        remaining_target = int(
            check.execute(
                "SELECT COUNT(*) FROM passkey_recovery_handoffs WHERE user_id = ?",
                ("u-target",),
            ).fetchone()[0]
        )
        remaining_other = int(
            check.execute(
                "SELECT COUNT(*) FROM passkey_recovery_handoffs WHERE user_id = ?",
                ("u-other",),
            ).fetchone()[0]
        )
    finally:
        check.close()
    assert remaining_target == 0
    assert remaining_other == 1


def test_email_verification_consume_serialises_across_connections_and_checks_rowcount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent connections cannot double-consume one token and rowcount==0 fails closed."""
    db_path = tmp_path / "auth.db"
    store_a = EmailVerificationStore(db_path)
    store_b = EmailVerificationStore(db_path)
    try:
        issued = store_a.issue(
            user_id="u-race",
            email="race@example.test",
            purpose="password_reset",
        )

        real_conn = store_b._conn()
        competing_succeeded = False

        class _InterleavingConn:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner
                self._probed = False

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

            def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
                if not self._probed and "UPDATE email_verification_tokens" in sql:
                    self._probed = True
                    nonlocal competing_succeeded
                    competitor = sqlite3.connect(db_path, timeout=0.05)
                    try:
                        competitor.execute(
                            "UPDATE email_verification_tokens SET consumed_at = ? "
                            "WHERE id = ? AND consumed_at IS NULL",
                            (datetime.now(UTC).isoformat(), issued.id),
                        )
                        competitor.commit()
                        competing_succeeded = True
                    except sqlite3.OperationalError:
                        competitor.rollback()
                    finally:
                        competitor.close()
                return self._inner.execute(sql, params)

        monkeypatch.setattr(store_b, "_conn", lambda: _InterleavingConn(real_conn))
        first = store_b.consume(
            raw_token=issued.raw_token,
            user_id="u-race",
            email="race@example.test",
            purpose="password_reset",
        )
        assert competing_succeeded is False
        assert isinstance(first, ConsumedEmailVerificationToken)
        assert real_conn.in_transaction is False

        second = store_a.consume(
            raw_token=issued.raw_token,
            user_id="u-race",
            email="race@example.test",
            purpose="password_reset",
        )
        assert second is None
        assert store_a._conn().in_transaction is False

        events = store_a.list_events(issued.id)
        assert [ev["event_type"] for ev in events].count("consumed") == 1
    finally:
        store_a.close()
        store_b.close()


def test_email_verification_consume_handles_concurrent_threads_and_rowcount_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multi-threaded two-store races produce one winner; rowcount==0 and exceptions roll back."""
    db_path = tmp_path / "race.db"
    issuer = EmailVerificationStore(db_path)
    try:
        for idx in range(6):
            issued = issuer.issue(
                user_id=f"u-{idx}",
                email=f"user{idx}@example.test",
                purpose="email_verification",
            )
            barrier = threading.Barrier(2)
            results: list[ConsumedEmailVerificationToken | None] = []
            results_lock = threading.Lock()

            def _worker(
                tok: str = issued.raw_token,
                i: int = idx,
                gate: threading.Barrier = barrier,
                out: list[ConsumedEmailVerificationToken | None] = results,
                lock: threading.Lock = results_lock,
            ) -> None:
                worker_store = EmailVerificationStore(db_path)
                try:
                    gate.wait(timeout=5.0)
                    res = worker_store.consume(
                        raw_token=tok,
                        user_id=f"u-{i}",
                        email=f"user{i}@example.test",
                        purpose="email_verification",
                    )
                    with lock:
                        out.append(res)
                finally:
                    worker_store.close()

            t1 = threading.Thread(target=_worker)
            t2 = threading.Thread(target=_worker)
            t1.start()
            t2.start()
            t1.join(timeout=10.0)
            t2.join(timeout=10.0)
            winners = [item for item in results if item is not None]
            assert len(winners) == 1
            events = issuer.list_events(issued.id)
            assert [ev["event_type"] for ev in events].count("consumed") == 1

        guarded = issuer.issue(
            user_id="u-guard",
            email="guard@example.test",
            purpose="email_verification",
        )
        raw_conn = issuer._conn()

        class _ZeroUpdateConn:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

            def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
                if "UPDATE email_verification_tokens" in sql:
                    return self._inner.execute(
                        "UPDATE email_verification_tokens SET consumed_at = ? WHERE 1 = 0",
                        (params[0],),
                    )
                return self._inner.execute(sql, params)

        monkeypatch.setattr(issuer, "_conn", lambda: _ZeroUpdateConn(raw_conn))
        assert (
            issuer.consume(
                raw_token=guarded.raw_token,
                user_id="u-guard",
                email="guard@example.test",
                purpose="email_verification",
            )
            is None
        )
        assert raw_conn.in_transaction is False

        class _FailingUpdateConn:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

            def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
                if "UPDATE email_verification_tokens" in sql:
                    raise sqlite3.OperationalError("simulated failure")
                return self._inner.execute(sql, params)

        monkeypatch.setattr(issuer, "_conn", lambda: _FailingUpdateConn(raw_conn))
        with pytest.raises(sqlite3.OperationalError, match="simulated failure"):
            issuer.consume(
                raw_token=guarded.raw_token,
                user_id="u-guard",
                email="guard@example.test",
                purpose="email_verification",
            )
        assert raw_conn.in_transaction is False
    finally:
        issuer.close()


def test_email_verification_uses_constant_time_token_hash_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both is_valid() and consume() verify context token_hash via hmac.compare_digest."""
    store = EmailVerificationStore(":memory:")
    try:
        issued = store.issue(
            user_id="u-ct",
            email="ct@example.test",
            purpose="email_verification",
        )
        calls: list[tuple[str, str]] = []
        real_compare = hmac.compare_digest

        def _spy(a: Any, b: Any) -> bool:
            calls.append((str(a), str(b)))
            return bool(real_compare(a, b))

        monkeypatch.setattr("fluctara.platform.email_verification_store.hmac.compare_digest", _spy)
        assert not store.is_valid(
            raw_token="nonexistent-token",
            user_id="u-ct",
            email="ct@example.test",
            purpose="email_verification",
        )
        assert not store.is_valid(
            raw_token=issued.raw_token,
            user_id="u-ct",
            email="wrong@example.test",
            purpose="email_verification",
        )
        assert store.is_valid(
            raw_token=issued.raw_token,
            user_id="u-ct",
            email="ct@example.test",
            purpose="email_verification",
        )
        assert len(calls) == 2
        assert calls[1][0] == issued.token_hash

        assert (
            store.consume(
                raw_token="nonexistent-token",
                user_id="u-ct",
                email="ct@example.test",
                purpose="email_verification",
            )
            is None
        )
        assert store._conn().in_transaction is False

        assert (
            store.consume(
                raw_token=issued.raw_token,
                user_id="u-ct",
                email="wrong@example.test",
                purpose="email_verification",
            )
            is None
        )
        assert len(calls) == 3

        expired_now = datetime.now(UTC) + timedelta(days=5)
        assert (
            store.consume(
                raw_token=issued.raw_token,
                user_id="u-ct",
                email="ct@example.test",
                purpose="email_verification",
                now=expired_now,
            )
            is None
        )
        assert len(calls) == 4

        issued2 = store.issue(
            user_id="u-ct",
            email="ct@example.test",
            purpose="email_verification",
        )
        assert (
            store.consume(
                raw_token=issued2.raw_token,
                user_id="u-ct",
                email="ct@example.test",
                purpose="email_verification",
            )
            is not None
        )
        assert not store.is_valid(
            raw_token=issued2.raw_token,
            user_id="u-ct",
            email="ct@example.test",
            purpose="email_verification",
        )
        assert len(calls) == 6
    finally:
        store.close()
