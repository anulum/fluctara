# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy rights adapters over real stores
"""Exercise the SQLite privacy adapters against the stores that write production data.

Every database is created and filled by its owning store — billing, listening,
resource ledger, render queue and results, users, refresh tokens, login guard,
authentication audit and mail — so each adapter reads the schema production
writes rather than a hand-made imitation. Store-level failures are raised by
SQLite triggers on those real tables.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.billing.listening_store import ListeningStore
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_queue import RenderFailure, ResourceQueue, request_digest
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.billing.stripe_lifecycle import StripeSubscriptionState
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.auth_audit_store import AuthAuditStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.membership import Tier
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore
from fluctara.privacy import adapters as privacy_adapters
from fluctara.privacy.adapters import (
    SQLiteAuthRightsAdapter,
    SQLiteBillingRightsAdapter,
    SQLiteMailRightsAdapter,
)
from fluctara.privacy.registry import COMPONENT_BY_ID
from fluctara.privacy.rights import AdapterResult, ComponentStatus, RightsOperation
from tests.unit._mail_outbox import record_sent_mail

SUBJECT = "subject-a"
FOREIGN = "subject-b"
EMAIL = "subject@example.test"
NOW = 100


def _row_counts(path: Path) -> dict[str, int]:
    """Count rows in every table so a read-only adapter can be proven not to write."""
    conn = sqlite3.connect(path)
    try:
        tables = [
            str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        return {
            table: int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            for table in sorted(tables)
        }
    finally:
        conn.close()


def _checkout(store: SQLiteBillingStore, user_id: str, key: str) -> None:
    """Complete one checkout for ``user_id`` with provider identifiers derived from ``key``."""
    created = "2026-09-01T00:00:00+00:00"
    store.upsert_checkout_session(
        {
            "session_id": f"cs_{key}",
            "user_id": user_id,
            "tier": "PREMIUM",
            "interval": "month",
            "amount_cents": 900,
            "currency": "eur",
            "url": f"https://checkout.example.test/{key}",
            "status": "pending",
            "created_at": created,
        }
    )
    assert store.complete_checkout(
        f"cs_{key}",
        {
            "subscription_id": f"fsub_{key}",
            "user_id": user_id,
            "tier": "PREMIUM",
            "status": "active",
            "interval": "month",
            "current_period_start": created,
            "current_period_end": "2026-10-01T00:00:00+00:00",
            "stripe_subscription_id": f"sub_{key}",
            "stripe_customer_id": f"cus_{key}",
            "created_at": created,
            "canceled_at": None,
        },
        {
            "invoice_id": f"in_{key}",
            "user_id": user_id,
            "subscription_id": f"fsub_{key}",
            "amount_cents": 900,
            "currency": "eur",
            "status": "paid",
            "period_start": created,
            "period_end": "2026-10-01T00:00:00+00:00",
            "created_at": created,
        },
    )
    store.apply_stripe_subscription_state(
        StripeSubscriptionState(
            stripe_subscription_id=f"sub_{key}",
            user_id=user_id,
            status="active",
            ended=False,
            cancel_at_period_end=False,
            current_period_end="2026-10-01T00:00:00+00:00",
            ended_at="",
            canceled_at="",
            event_created=1_789_000_000,
            event_id=f"evt_{key}",
        )
    )


def _admit(
    ledger: ResourceLedger, queue: ResourceQueue, owner: str, intent: str, seconds: float
) -> str:
    """Admit one queued render for ``owner`` and return its operation ID."""
    request = {"type": "noise", "duration_s": seconds, "access_token": "must-not-export"}
    start, end = ledger.technical_window(owner, now=NOW)
    operation = ledger.reserve(
        ResourceIntent(
            owner,
            intent,
            "audio.v1",
            request_digest(request),
            "technical.v1",
            "FREE",
            start,
            end,
            10,
        ),
        now=NOW,
        within=queue.admission(request),
    )
    return operation.operation_id


@pytest.fixture
def billing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Fill one billing database through every store that writes subject rows to it."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "privacy-adapter-key")
    path = tmp_path / "billing.db"
    store = SQLiteBillingStore(str(path))
    listening = ListeningStore(str(path))
    ledger = ResourceLedger(str(path))
    queue = ResourceQueue(str(path))
    results = ResourceResults(str(path))
    try:
        _checkout(store, SUBJECT, "subject")
        _checkout(store, FOREIGN, "foreign")
        store.upsert_grants(
            [
                {
                    "email": EMAIL,
                    "tier": "PRO",
                    "reason": "founder",
                    "expires_at": None,
                    "created_at": "2026-09-01T00:00:00+00:00",
                }
            ]
        )
        store.record_webhook_event(
            provider="stripe",
            event_type="customer.subscription.updated",
            payload={
                "id": "evt_subject",
                "data": {"object": {"id": "sub_subject", "status": "active"}},
                "related": [{"invoice": "in_subject", "access_token": "must-not-export"}],
                "url": "https://checkout.example.test/must-not-export",
                "client_secret": "must-not-export",
            },
            action="recorded",
            ok=True,
        )
        store.record_webhook_event(
            provider="stripe",
            event_type="customer.subscription.updated",
            payload={"id": "evt_foreign", "data": {"object": {"id": "sub_foreign"}}},
            action="recorded",
            ok=True,
        )
        # A client-chosen intent that equals a common payload value must not pull in
        # another customer's provider event.
        store.record_webhook_event(
            provider="stripe",
            event_type="invoice.paid",
            payload={"id": "evt_collision", "status": "active-collision"},
            action="recorded",
            ok=True,
        )
        listening.admit(
            SUBJECT,
            "active-collision",
            "plan:calm",
            600.0,
            Tier.FREE,
            datetime(2026, 9, 15, 8, tzinfo=UTC),
        )
        waiting = _admit(ledger, queue, SUBJECT, "waiting", 30.0)
        completed = _admit(ledger, queue, SUBJECT, "completed", 1.0)
        worker = ledger.start(SUBJECT, completed)
        assert worker is not None
        queue.detach(completed)
        receipt = results.publish(
            SUBJECT,
            completed,
            worker,
            b"RIFF-retained-audio",
            "audio/wav",
            headers={"Content-Disposition": "attachment; filename=noise.wav"},
        )
        ledger.finish(
            SUBJECT, completed, worker, artifact=f"result:{completed}", sha256=receipt.sha256
        )
        failed = _admit(ledger, queue, SUBJECT, "failed", 2.0)
        failed_worker = ledger.start(SUBJECT, failed)
        assert failed_worker is not None
        assert queue.record_failure(SUBJECT, failed, RenderFailure(422, "Attractor diverged"))
        ledger.release(SUBJECT, failed, worker=failed_worker)
        _admit(ledger, queue, FOREIGN, "foreign-render", 5.0)
    finally:
        for opened in (results, queue, ledger, listening, store):
            opened.close()
    yield {
        "path": path,
        "waiting": waiting,
        "completed": completed,
        "failed": failed,
        "workers": (worker, failed_worker),
    }


def _billing_adapter(path: Path) -> SQLiteBillingRightsAdapter:
    """Build the billing adapter with an account email lookup for every subject."""
    return SQLiteBillingRightsAdapter(
        str(path),
        lambda subject_id: EMAIL if subject_id == SUBJECT else f"{subject_id}@example.test",
    )


def test_billing_export_covers_admissions_renders_and_provider_state(
    billing: dict[str, Any],
) -> None:
    """Access exports every billing store's subject rows and decrypted render custody."""
    before = _row_counts(billing["path"])
    exported = _billing_adapter(billing["path"]).process(RightsOperation.ACCESS, SUBJECT, "job-a")

    assert exported.status == ComponentStatus.COMPLETED
    assert exported.action_code == "billing.exported"
    artifact = exported.artifact
    assert isinstance(artifact, dict)
    assert set(artifact) == {
        "checkout_sessions",
        "subscriptions",
        "invoices",
        "stripe_subscription_state",
        "listening_admissions",
        "resource_windows",
        "resource_operations",
        "grants",
        "webhook_events",
        "render_requests",
        "render_failures",
        "render_results",
    }
    assert exported.record_count == sum(len(rows) for rows in artifact.values())
    assert [row["stripe_subscription_id"] for row in artifact["stripe_subscription_state"]] == [
        "sub_subject"
    ]
    assert [row["intent_id"] for row in artifact["listening_admissions"]] == ["active-collision"]
    assert [row["session_id"] for row in artifact["checkout_sessions"]] == ["cs_subject"]
    assert "checkout.example.test" not in str(artifact)
    operations = {row["operation_id"]: row for row in artifact["resource_operations"]}
    assert list(operations) == sorted(operations)
    assert {row["intent"] for row in operations.values()} == {"waiting", "completed", "failed"}
    assert all("worker" not in row for row in artifact["resource_operations"])
    assert [event["payload"]["id"] for event in artifact["webhook_events"]] == ["evt_subject"]
    assert artifact["render_requests"] == [
        {"operation_id": billing["waiting"], "request": {"type": "noise", "duration_s": 30.0}}
    ]
    assert artifact["render_failures"] == [
        {"operation_id": billing["failed"], "status": 422, "detail": "Attractor diverged"}
    ]
    assert artifact["render_results"] == [
        {
            "operation_id": billing["completed"],
            "media_type": "audio/wav",
            "sha256": operations[billing["completed"]]["artifact_sha256"],
            "size": len(b"RIFF-retained-audio"),
            "chunks": 1,
            "headers": {"content-disposition": "attachment; filename=noise.wav"},
        }
    ]
    rendered = str(artifact)
    for secret in (*billing["workers"], "must-not-export", "RIFF-retained-audio"):
        assert secret not in rendered
    for foreign in ("sub_foreign", "evt_foreign", "evt_collision", "foreign-render", FOREIGN):
        assert foreign not in rendered
    assert _row_counts(billing["path"]) == before


def test_billing_erasure_retains_every_counted_row_without_decrypting(
    billing: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Erasure retains counted content and adds only the declared processing-control schema."""
    adapter = _billing_adapter(billing["path"])
    exported = adapter.process(RightsOperation.PORTABILITY, SUBJECT, "job-a")
    before = _row_counts(billing["path"])
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")

    erased = adapter.process(RightsOperation.ERASURE, SUBJECT, "job-b")

    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "billing.owner_decision_required"
    assert erased.next_review_at == "market_profile_owner_decision_required"
    assert erased.record_count == exported.record_count
    assert _row_counts(billing["path"]) == {
        **before,
        "schema_version": before["schema_version"] + 3,
        "studio_export_jobs": 0,
        "studio_export_account_fences": 1,
        "studio_export_attempts": 0,
    }
    restricted = adapter.process(RightsOperation.RESTRICTION, SUBJECT, "job-c")
    assert restricted.status == ComponentStatus.COMPLETED
    assert restricted.record_count == exported.record_count
    keyless = adapter.process(RightsOperation.ACCESS, SUBJECT, "job-d")
    assert keyless.status == ComponentStatus.FAILED
    assert keyless.action_code == "billing.custody_key_unset"
    assert keyless.exception_code == "custody.key_unset"
    assert keyless.retryable is True
    assert keyless.artifact is None


def _assert_unreadable(result: AdapterResult) -> None:
    """Require the non-retryable custody failure that routes an export to operator review."""
    assert result.status == ComponentStatus.FAILED
    assert result.action_code == "billing.custody_unreadable"
    assert result.exception_code == "custody.unreadable"
    assert result.retryable is False
    assert result.next_review_at == "operator_custody_review"
    assert result.artifact is None


def test_billing_export_fails_on_unreadable_render_custody(billing: dict[str, Any]) -> None:
    """Tampered custody fails the component for operator review instead of exporting as absent."""
    adapter = _billing_adapter(billing["path"])
    conn = sqlite3.connect(billing["path"])
    try:
        for statement, operation_id in (
            ("UPDATE resource_queue SET request='phi1:tampered' WHERE operation_id=?", "waiting"),
            ("UPDATE resource_queue SET failure='plaintext' WHERE operation_id=?", "failed"),
        ):
            original = conn.execute(
                "SELECT request, failure FROM resource_queue WHERE operation_id=?",
                (billing[operation_id],),
            ).fetchone()
            conn.execute(statement, (billing[operation_id],))
            conn.commit()
            _assert_unreadable(adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a"))
            assert adapter.process(RightsOperation.ERASURE, SUBJECT, "job-b").status == (
                ComponentStatus.RETAINED
            )
            conn.execute(
                "UPDATE resource_queue SET request=?, failure=? WHERE operation_id=?",
                (*original, billing[operation_id]),
            )
            conn.commit()
        conn.execute("UPDATE resource_results SET receipt='plaintext'")
        conn.commit()
        _assert_unreadable(adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a"))
    finally:
        conn.close()


@pytest.mark.parametrize("hold", ["before-reads", "webhook-page", "queue-page"])
@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_billing_export_never_holds_writers_out(
    billing: dict[str, Any], monkeypatch: pytest.MonkeyPatch, journal: str, hold: str
) -> None:
    """A slow export leaves the billing database writable in either journal mode.

    The resource stores create a rollback-journal database when the billing store has not
    opened it yet. There a snapshot, or a statement still being stepped, holds the shared
    lock, so the export is held before its reads, while it parses a webhook page and while
    it decrypts a queue page, and a concurrent write must still commit within 200 ms.
    """
    path = billing["path"]
    switch = sqlite3.connect(path)
    try:
        assert switch.execute(f"PRAGMA journal_mode={journal.upper()}").fetchone()[0] == journal
    finally:
        switch.close()
    held = threading.Event()
    release = threading.Event()

    def holding(function: Any) -> Any:
        """Wrap ``function`` so its first call waits until the competing write is done."""

        def wrapper(*arguments: Any) -> Any:
            """Signal the hold once, wait for release, then run the real function."""
            if not held.is_set():
                held.set()
                assert release.wait(120)
            return function(*arguments)

        return wrapper

    monkeypatch.setattr(SQLiteBillingRightsAdapter, "_PAGE_ROWS", 1)
    if hold == "before-reads":
        monkeypatch.setattr(
            SQLiteBillingRightsAdapter,
            "_webhook_events",
            staticmethod(holding(SQLiteBillingRightsAdapter._webhook_events)),
        )
    elif hold == "webhook-page":
        monkeypatch.setattr(
            privacy_adapters,
            "_contains_identifier",
            holding(privacy_adapters._contains_identifier),
        )
    else:
        monkeypatch.setattr(
            ResourceQueue, "decode_failure", staticmethod(holding(ResourceQueue.decode_failure))
        )
    with ThreadPoolExecutor(max_workers=1) as pool:
        export = pool.submit(
            _billing_adapter(path).process, RightsOperation.ACCESS, SUBJECT, "job-a"
        )
        assert held.wait(120)
        writer = sqlite3.connect(path, timeout=0.2)
        try:
            with writer:
                writer.execute(
                    "UPDATE resource_windows SET window_end=window_end WHERE owner=?", (SUBJECT,)
                )
        finally:
            writer.close()
            release.set()
        exported = export.result()
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    assert [event["payload"]["id"] for event in exported.artifact["webhook_events"]] == [
        "evt_subject"
    ]
    assert len(exported.artifact["render_failures"]) == 1


def test_billing_adapter_reads_partial_and_empty_billing_databases(
    tmp_path: Path, billing: dict[str, Any]
) -> None:
    """Missing components, unknown subjects and tampered events are handled explicitly."""
    ledger_only = tmp_path / "ledger-only.db"
    ledger = ResourceLedger(str(ledger_only))
    try:
        ledger.technical_window(SUBJECT, now=NOW)
    finally:
        ledger.close()
    exported = _billing_adapter(ledger_only).process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert exported.artifact == {
        "resource_windows": [{"owner": SUBJECT, "window_start": NOW, "window_end": NOW + 86400}]
    }
    assert _billing_adapter(ledger_only).process(
        RightsOperation.ERASURE, SUBJECT, "job-b"
    ).status == (ComponentStatus.RETAINED)

    unknown = _billing_adapter(billing["path"]).process(RightsOperation.ERASURE, "nobody", "job-c")
    assert unknown.status == ComponentStatus.COMPLETED
    assert unknown.action_code == "billing.no_subject_rows"
    assert unknown.record_count == 0
    assert _billing_adapter(billing["path"]).process(
        RightsOperation.ACCESS, "nobody", "job-d"
    ).artifact == {"studio_export_processing": [{"retired": True}]}

    conn = sqlite3.connect(billing["path"])
    try:
        conn.execute("UPDATE webhook_events SET payload_json='{not json'")
        conn.commit()
    finally:
        conn.close()
    tampered = SQLiteBillingRightsAdapter(str(billing["path"])).process(
        RightsOperation.ACCESS, SUBJECT, "job-e"
    )
    assert isinstance(tampered.artifact, dict)
    assert "webhook_events" not in tampered.artifact
    assert "grants" not in tampered.artifact

    for inactive in (":memory:", str(tmp_path / "missing.db")):
        for adapter in (
            SQLiteBillingRightsAdapter(inactive),
            SQLiteAuthRightsAdapter(inactive),
            SQLiteMailRightsAdapter(inactive),
        ):
            result = adapter.process(RightsOperation.ACCESS, SUBJECT, "job-f")
            assert result.status == ComponentStatus.NOT_APPLICABLE
            assert result.action_code.endswith(".store_not_active")


def test_billing_manifest_names_the_admission_and_render_categories() -> None:
    """The component manifest declares every data family the billing adapter exports."""
    families = COMPONENT_BY_ID["CMP-BILLING"].families
    assert {
        "provider_subscription_state",
        "listening_admissions",
        "render_operations_requests_results",
    } <= set(families)


def _auth_database(path: Path) -> tuple[str, str]:
    """Create two accounts through the auth stores; only the first has security history."""
    users = UserStore(path)
    refresh = RefreshTokenStore(path)
    guard = LoginGuard(path)
    audit = AuthAuditStore(path, b"a" * 32)
    try:
        subject = users.create_user(EMAIL, "Subject", "correct horse battery")
        quiet = users.create_user("quiet@example.test", "Quiet", "correct horse battery")
        refresh.issue(subject.id, "raw-refresh-secret")
        guard.record_failure(EMAIL)
        audit.append("login_failed", "failure", user_id=subject.id, source_ip="203.0.113.9")
        passkeys = PasskeyStore(path)
        try:
            passkeys.add_credential(
                credential_id=b"credential-subject",
                user_id=subject.id,
                public_key=b"public-key-secret",
                sign_count=0,
                device_type="single_device",
                backed_up=False,
                transports=["internal"],
                label="Laptop",
            )
        finally:
            passkeys.close()
        return subject.id, quiet.id
    finally:
        users.close()


def test_auth_adapter_exports_security_history_and_erases_atomically(tmp_path: Path) -> None:
    """Credentials never leave auth.db; erasure retains audit and rolls back on failure."""
    path = tmp_path / "auth.db"
    subject, quiet = _auth_database(path)
    adapter = SQLiteAuthRightsAdapter(str(path))

    exported = adapter.process(RightsOperation.ACCESS, subject, "job-a")
    assert exported.status == ComponentStatus.COMPLETED
    assert isinstance(exported.artifact, dict)
    assert set(exported.artifact) == {
        "users",
        "refresh_tokens",
        "login_attempts",
        "auth_audit_events",
        "passkey_credentials",
    }
    assert exported.artifact["passkey_credentials"][0]["credential_id"] == {
        "binary_length": len(b"credential-subject")
    }
    assert "public_key" not in exported.artifact["passkey_credentials"][0]
    rendered = str(exported.artifact)
    assert EMAIL in rendered
    assert "password_hash" not in rendered
    assert "token_hash" not in rendered
    quiet_export = adapter.process(RightsOperation.ACCESS, quiet, "job-b")
    assert isinstance(quiet_export.artifact, dict)
    assert set(quiet_export.artifact) == {"users"}
    assert adapter.process(RightsOperation.ACCESS, "nobody", "job-c").artifact == {}
    assert adapter.process(RightsOperation.RESTRICTION, subject, "job-d").action_code == (
        "auth.central_state_applied"
    )

    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TRIGGER hold_refresh BEFORE DELETE ON refresh_tokens "
        "BEGIN SELECT RAISE(ABORT, 'refresh tokens are held'); END"
    )
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        adapter.process(RightsOperation.ERASURE, subject, "job-e")
    assert conn.execute("SELECT COUNT(*) FROM users WHERE id=?", (subject,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 1
    conn.execute("DROP TRIGGER hold_refresh")
    conn.commit()

    erased = adapter.process(RightsOperation.ERASURE, subject, "job-f")
    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "auth.credentials_erased_audit_retained"
    assert erased.record_count == 5
    quiet_erased = adapter.process(RightsOperation.ERASURE, quiet, "job-g")
    assert quiet_erased.status == ComponentStatus.COMPLETED
    assert quiet_erased.action_code == "auth.erased"
    assert quiet_erased.record_count == 1
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM refresh_tokens").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM auth_audit_events").fetchone()[0] == 1
    conn.close()


def test_sqlite_adapters_skip_components_an_initialised_file_lacks(tmp_path: Path) -> None:
    """Uninitialised or partial databases export nothing and erase nothing absent."""
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    for adapter in (SQLiteAuthRightsAdapter(str(empty)), SQLiteMailRightsAdapter(str(empty))):
        assert adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a").artifact == {}
        erased = adapter.process(RightsOperation.ERASURE, SUBJECT, "job-b")
        assert erased.status == ComponentStatus.COMPLETED
        assert erased.record_count == 0

    guard_only = tmp_path / "guard-only.db"
    LoginGuard(guard_only).record_failure(EMAIL)
    adapter = SQLiteAuthRightsAdapter(str(guard_only))
    assert adapter.process(RightsOperation.ERASURE, SUBJECT, "job-c").action_code == "auth.erased"
    conn = sqlite3.connect(guard_only)
    assert conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0] == 1
    conn.close()


def test_mail_adapter_exports_and_erases_through_the_mail_store(tmp_path: Path) -> None:
    """Mail rows follow the subject; suppressions keyed by their email are retained."""
    path = tmp_path / "mail.db"
    store = SQLiteMailStore(str(path))
    try:
        store.record_consent(
            user_id=SUBJECT, email=EMAIL, purpose="marketing", granted=True, source="settings"
        )
        store.issue_unsubscribe_token(user_id=SUBJECT, email=EMAIL, purpose="marketing")
        store.upsert_preferences(SUBJECT, {"product_updates": False})
        record_sent_mail(store, "stranger@example.test", key="foreign")
        store.enqueue_message(
            {
                "id": "outbox-subject",
                "user_id": SUBJECT,
                "to_email": EMAIL,
                "sender_role": "no-reply",
                "from_email": "no-reply@fluctara.com",
                "reply_to_email": "support@fluctara.com",
                "template_key": "account.notice",
                "template_version": 1,
                "class": "account",
                "locale": "en",
                "subject": "Notice",
                "body_hash": "hash",
                "metadata": {},
                "idempotency_key": "subject",
            }
        )
        store.mark_sent("outbox-subject", "<subject@fluctara.com>", "sent")
        store.enqueue_message(
            {
                "id": "outbox-reset",
                "user_id": SUBJECT,
                "to_email": EMAIL,
                "sender_role": "no-reply",
                "from_email": "no-reply@fluctara.com",
                "reply_to_email": "support@fluctara.com",
                "template_key": "account.password_reset",
                "template_version": 1,
                "class": "security",
                "locale": "en",
                "subject": "Reset your password",
                "text_body": "Reset at https://app.example.test/reset?token=live-reset-link",
                "html_body": "<a href='https://app.example.test/reset?token=live-reset-link'>x</a>",
                "body_hash": "reset-hash",
                "metadata": {},
                "idempotency_key": "reset",
            }
        )
        store.mark_failed("outbox-reset", "rejected")
        store.record_consent(
            user_id=FOREIGN,
            email="quiet@example.test",
            purpose="marketing",
            granted=True,
            source="settings",
        )
    finally:
        store.close()
    adapter = SQLiteMailRightsAdapter(str(path))

    exported = adapter.process(RightsOperation.ACCESS, SUBJECT, "job-a")
    assert isinstance(exported.artifact, dict)
    assert {"mail_consents", "mail_unsubscribe_tokens", "mail_outbox", "mail_events"} <= set(
        exported.artifact
    )
    assert "stranger@example.test" not in str(exported.artifact)
    reset = next(row for row in exported.artifact["mail_outbox"] if row["id"] == "outbox-reset")
    assert (reset["status"], reset["subject"], reset["body_hash"]) == (
        "failed",
        "Reset your password",
        "reset-hash",
    )
    assert "live-reset-link" not in str(exported.artifact)
    assert {"ip_address", "user_agent"} <= set(exported.artifact["mail_consents"][0])
    foreign = adapter.process(RightsOperation.ACCESS, FOREIGN, "job-f")
    assert isinstance(foreign.artifact, dict)
    assert set(foreign.artifact) == {"mail_consents"}
    assert adapter.process(RightsOperation.OBJECTION, SUBJECT, "job-b").action_code == (
        "mail.central_state_applied"
    )
    quiet = adapter.process(RightsOperation.ERASURE, FOREIGN, "job-c")
    assert quiet.status == ComponentStatus.COMPLETED
    assert quiet.action_code == "mail.erased"

    store = SQLiteMailStore(str(path))
    try:
        store.add_suppression(
            email=EMAIL, scope="marketing", reason="unsubscribed", source="settings"
        )
    finally:
        store.close()
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TRIGGER hold_outbox BEFORE DELETE ON mail_outbox "
        "BEGIN SELECT RAISE(ABORT, 'outbox is held'); END"
    )
    conn.commit()
    subject_events = "SELECT COUNT(*) FROM mail_events WHERE outbox_id='outbox-subject'"
    held_events = conn.execute(subject_events).fetchone()[0]
    assert held_events > 0
    with pytest.raises(sqlite3.IntegrityError):
        adapter.process(RightsOperation.ERASURE, SUBJECT, "job-d")
    assert conn.execute(subject_events).fetchone()[0] == held_events
    conn.execute("DROP TRIGGER hold_outbox")
    conn.commit()

    erased = adapter.process(RightsOperation.ERASURE, SUBJECT, "job-e")
    assert erased.status == ComponentStatus.RETAINED
    assert erased.action_code == "mail.erased_suppression_retained"
    assert (
        conn.execute("SELECT COUNT(*) FROM mail_outbox WHERE user_id=?", (SUBJECT,)).fetchone()[0]
        == 0
    )
    assert conn.execute("SELECT COUNT(*) FROM mail_outbox").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM mail_suppressions").fetchone()[0] == 1
    conn.close()
