# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio usage and recovery HTTP integration
"""Read real capacity and recover native results through authenticated HTTP."""

import json
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.api.v1.audio import NoiseRequest
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger, ResourceOperation
from fluctara.billing.resource_queue import ResourceQueue, request_digest
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.db.field_seal import seal, unseal
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.mark.parametrize("component", ["resource-ledger", "resource-results", "resource-queue"])
def test_unknown_schema_refuses_http_without_downgrade(
    client: TestClient, tmp_path: Path, component: str
) -> None:
    """An incompatible stored version cannot be overwritten by lazy HTTP store initialisation."""
    path = str(tmp_path / "billing.db")
    ledger, results, queue = ResourceLedger(path), ResourceResults(path), ResourceQueue(path)
    ledger.close()
    results.close()
    queue.close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE schema_version SET version=2 WHERE component=?", (component,))
    response = client.get("/api/v1/audio/usage")
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Audio resource storage requires a compatible release"}
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert db.execute(
            "SELECT version FROM schema_version WHERE component=?", (component,)
        ).fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (0,)


def test_unreadable_queued_request_refuses_owned_status_without_release(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sealed request that cannot validate is not advertised as runnable HTTP work."""
    assert client.get("/api/v1/audio/usage").status_code == 200
    path = str(tmp_path / "billing.db")
    ledger, queue = ResourceLedger(path), ResourceQueue(path)
    request = {
        "schema": "audio-render.v1",
        "path": "/api/v1/audio/noise",
        "body": NoiseRequest.model_validate({"duration_s": 1}).model_dump(mode="json"),
    }
    admitted = queue.admission(request)

    def corrupt_before_commit(db: sqlite3.Connection, operation: ResourceOperation) -> None:
        """Persist malformed custody in the real admission transaction before workers can see it."""
        admitted(db, operation)
        db.execute(
            "UPDATE resource_queue SET request=? WHERE operation_id=?",
            (seal("{}"), operation.operation_id),
        )

    try:
        now = int(time.time())
        window_start, window_end = ledger.technical_window("resource-reader", now=now)
        operation = ledger.reserve(
            ResourceIntent(
                "resource-reader",
                "unreadable-status",
                "audio_generations",
                request_digest(request),
                "technical-capacity.v1",
                "FREE",
                window_start,
                window_end,
                100,
            ),
            now=now,
            within=corrupt_before_commit,
        )
        [work] = queue.pending(limit=1)
        assert work.request is None and work.error is not None
        for response in (
            client.get(f"/api/v1/audio/operations/{operation.operation_id}"),
            client.get("/api/v1/audio/operations"),
            client.post(f"/api/v1/audio/operations/{operation.operation_id}/reconcile"),
        ):
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": "Audio result custody is unavailable"}
        monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "0")
        replay = client.post(
            "/api/v1/audio/noise",
            json={"duration_s": 1},
            headers={"Idempotency-Key": "unreadable-status"},
        )
        assert replay.status_code == 503, replay.text
        assert replay.json() == {"detail": "Audio result custody is unavailable"}
        assert ledger.get("resource-reader", operation.operation_id).status == "reserved"
        assert client.get("/api/v1/audio/usage").json()["remaining"] == 99
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute(
                "SELECT request IS NOT NULL, failure IS NULL FROM resource_queue "
                "WHERE operation_id=?",
                (operation.operation_id,),
            ).fetchone() == (1, 1)
    finally:
        queue.close()
        ledger.close()


@pytest.mark.parametrize("state", ["started", "succeeded"])
def test_corrupt_result_is_unavailable_without_refund_or_replacement(
    client: TestClient, tmp_path: Path, state: str
) -> None:
    """Real native output with malformed custody yields 503 through GET and POST replay."""
    body = {"duration_s": 1, "sample_rate": 48000, "bit_depth": 24}
    headers = {"Idempotency-Key": "corrupt"}
    rendered = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute("UPDATE resource_operations SET status=?", (state,))
        db.execute("UPDATE resource_result_chunks SET payload=? WHERE position=1", (seal("{}"),))
    for response in (
        client.get(f"/api/v1/audio/operations/{operation}/result"),
        client.post("/api/v1/audio/noise", json=body, headers=headers),
        client.post(f"/api/v1/audio/operations/{operation}/reconcile"),
    ):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": "Audio result custody is unavailable"}
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 99
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT status FROM resource_operations").fetchall() == [(state,)]
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)


@pytest.mark.parametrize("state", ["started", "succeeded"])
def test_truncated_result_is_unavailable_without_refund_or_replacement(
    client: TestClient, tmp_path: Path, state: str
) -> None:
    """A result that lost its final encrypted chunk fails the stream and read verification.

    Every remaining chunk still decrypts, so only the receipt's chunk count, size
    and digest reveal the loss; nothing is delivered, settled, refunded or rerendered.
    """
    body = {"duration_s": 1, "sample_rate": 48000, "bit_depth": 24}
    headers = {"Idempotency-Key": "truncated"}
    rendered = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute("UPDATE resource_operations SET status=?", (state,))
        db.execute(
            "DELETE FROM resource_result_chunks "
            "WHERE position=(SELECT MAX(position) FROM resource_result_chunks)"
        )
        assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone()[0] >= 1
    for response in (
        client.get(f"/api/v1/audio/operations/{operation}/result"),
        client.post("/api/v1/audio/noise", json=body, headers=headers),
        client.post(f"/api/v1/audio/operations/{operation}/reconcile"),
    ):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": "Audio result custody is unavailable"}
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 99
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT status FROM resource_operations").fetchall() == [(state,)]


def test_completed_operation_without_retained_result_is_unavailable_not_refunded(
    client: TestClient, tmp_path: Path
) -> None:
    """Settled work whose custody rows vanished is unavailable, never released or rendered again."""
    body = {"duration_s": 0.1, "sample_rate": 8000}
    headers = {"Idempotency-Key": "vanished"}
    rendered = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute("DELETE FROM resource_result_chunks")
        db.execute("DELETE FROM resource_results")
    for response in (
        client.get(f"/api/v1/audio/operations/{operation}/result"),
        client.post("/api/v1/audio/noise", json=body, headers=headers),
        client.post(f"/api/v1/audio/operations/{operation}/reconcile"),
    ):
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": "Audio result custody is unavailable"}
    status = client.get(f"/api/v1/audio/operations/{operation}").json()
    assert status["state"] == "completed"
    assert client.get("/api/v1/audio/usage").json()["completed"] == 1


def test_result_published_by_another_worker_is_refused_without_settlement(
    client: TestClient, tmp_path: Path
) -> None:
    """Valid encrypted custody naming a worker the ledger never admitted cannot settle.

    The receipt is resealed with the real key, so it decrypts and validates; only
    the settlement check finds the worker mismatch. GET, POST replay and recovery
    answer 409, the operation stays running and charged, and custody is unchanged.
    """
    body = {"duration_s": 0.1, "sample_rate": 8000}
    headers = {"Idempotency-Key": "foreign-worker"}
    rendered = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]
    database = tmp_path / "billing.db"
    with closing(sqlite3.connect(database)) as db, db:
        [(sealed,)] = db.execute("SELECT receipt FROM resource_results").fetchall()
        receipt = json.loads(unseal(sealed))
        receipt["worker"] = "0" * 32
        db.execute("UPDATE resource_results SET receipt=?", (seal(json.dumps(receipt)),))
        db.execute(
            "UPDATE resource_operations SET status='started',artifact=NULL,artifact_sha256=NULL"
        )
    for response in (
        client.get(f"/api/v1/audio/operations/{operation}/result"),
        client.post("/api/v1/audio/noise", json=body, headers=headers),
        client.post(f"/api/v1/audio/operations/{operation}/reconcile"),
    ):
        assert response.status_code == 409, response.text
        assert response.json() == {"detail": "Only the admitted worker may settle this operation"}
    with closing(sqlite3.connect(database)) as db, db:
        assert db.execute("SELECT status FROM resource_operations").fetchall() == [("started",)]
        assert db.execute("SELECT receipt FROM resource_results").fetchone() != (sealed,)
    assert client.get("/api/v1/audio/usage").json()["running"] == 1


def test_result_spool_failure_is_unavailable_without_refund(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Transient encrypted-spool failure returns 503 before retained delivery."""
    rendered = client.post(
        "/api/v1/audio/noise",
        json={"duration_s": 0.1, "sample_rate": 8000},
        headers={"Idempotency-Key": "spool-unavailable"},
    )
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]

    def refuse_spool(*_args: object, **_kwargs: object) -> None:
        """Model an exhausted or unavailable database-adjacent filesystem."""
        raise OSError("synthetic spool failure")

    # resource_results resolves TemporaryFile through the shared tempfile module at call time.
    monkeypatch.setattr(tempfile, "TemporaryFile", refuse_spool)
    response = client.get(f"/api/v1/audio/operations/{operation}/result")
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Audio result custody is unavailable"}
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 99


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Serve actual signed-account routes with isolated SQLite and encrypted custody."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-read-key")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as value:
        value.headers["Authorization"] = f"Bearer {create_token('resource-reader', _AUTH_SECRET)}"
        yield value


def test_usage_reads_do_not_anchor_window_and_results_do_not_charge(
    client: TestClient, tmp_path: Path
) -> None:
    """Actual native output appears in usage and remains byte-identical on GET recovery."""
    initial = client.get("/api/v1/audio/usage")
    assert initial.status_code == 200, initial.text
    assert initial.headers["cache-control"] == "private, no-store"
    assert initial.json()["remaining"] == 100
    assert initial.json()["resets_at"] is None
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_windows").fetchone() == (0,)
    rendered = client.post(
        "/api/v1/audio/noise",
        json={"duration_s": 0.1, "sample_rate": 8000},
        headers={"Idempotency-Key": "render"},
    )
    assert rendered.status_code == 200, rendered.text
    operation = rendered.headers["x-fluctara-operation-id"]
    status = client.get(f"/api/v1/audio/operations/{operation}")
    assert status.status_code == 200
    assert status.json()["status"] == "succeeded"
    assert "worker" not in status.json()
    recovered = client.get(f"/api/v1/audio/operations/{operation}/result")
    assert recovered.status_code == 200
    assert recovered.content == rendered.content
    assert recovered.headers["cache-control"] == "private, no-store"
    assert recovered.headers["content-length"] == str(len(rendered.content))
    usage = client.get("/api/v1/audio/usage").json()
    assert (usage["remaining"], usage["completed"], usage["reserved"], usage["running"]) == (
        99,
        1,
        0,
        0,
    )
    assert usage["resets_at"] - usage["window_start"] == 86400


def test_result_pages_and_owner_isolation(client: TestClient) -> None:
    """Stable bounded receipt pages cannot expose another authenticated account's result."""
    ids = set()
    for index in range(3):
        response = client.post(
            "/api/v1/audio/binaural",
            json={"duration_s": 0.1, "sample_rate": 8000},
            headers={"Idempotency-Key": str(index)},
        )
        assert response.status_code == 200, response.text
        ids.add(response.headers["x-fluctara-operation-id"])
    seen: list[str] = []
    cursor = ""
    for _ in range(3):
        page = client.get("/api/v1/audio/operations", params={"limit": 1, "after": cursor}).json()
        seen.extend(row["operation_id"] for row in page["operations"])
        cursor = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 3 and set(seen) == ids
    assert cursor is None
    assert client.get("/api/v1/audio/operations", params={"limit": 101}).status_code == 422
    client.headers["Authorization"] = f"Bearer {create_token('foreign-reader', _AUTH_SECRET)}"
    assert client.get("/api/v1/audio/operations").json()["operations"] == []
    assert client.get(f"/api/v1/audio/operations/{seen[0]}").status_code == 404
    assert client.get(f"/api/v1/audio/operations/{seen[0]}/result").status_code == 404


def test_published_unsettled_result_recovers_without_dispatch(
    client: TestClient, tmp_path: Path
) -> None:
    """Retained bytes settle an interrupted publication boundary without a replacement render."""
    response = client.post(
        "/api/v1/audio/noise",
        json={"duration_s": 0.1, "sample_rate": 8000},
        headers={"Idempotency-Key": "recover"},
    )
    assert response.status_code == 200, response.text
    operation = response.headers["x-fluctara-operation-id"]
    # Preserve actual encrypted output and original worker; represent the real
    # crash boundary after publication but before its separate settlement commit.
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute(
            "UPDATE resource_operations SET status='started',artifact=NULL,artifact_sha256=NULL "
            "WHERE operation_id=?",
            (operation,),
        )
    assert client.get("/api/v1/audio/usage").json()["running"] == 1
    recovered = client.get(f"/api/v1/audio/operations/{operation}/result")
    assert recovered.status_code == 200
    assert recovered.content == response.content
    assert client.get("/api/v1/audio/usage").json()["completed"] == 1
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (1,)


@pytest.mark.parametrize("state", ["reserved", "started", "released", "other-resource"])
def test_unavailable_operations_preserve_capacity(
    client: TestClient, tmp_path: Path, state: str
) -> None:
    """Pending, cancelled and non-audio receipts never fabricate a downloadable result."""
    ledger = ResourceLedger(str(tmp_path / "billing.db"))
    try:
        now = int(time.time())
        start, end = ledger.technical_window("resource-reader", now=now)
        resource = "exports" if state == "other-resource" else "audio_generations"
        operation = ledger.reserve(
            ResourceIntent(
                "resource-reader",
                state,
                resource,
                "a" * 64,
                "technical-capacity.v1",
                "FREE",
                start,
                end,
                100,
            ),
            now=now,
        )
        if state == "started":
            assert ledger.start("resource-reader", operation.operation_id)
        elif state == "released":
            ledger.release("resource-reader", operation.operation_id)
        url = f"/api/v1/audio/operations/{operation.operation_id}"
        response = client.get(f"{url}/result")
        expected_status = 404 if state == "other-resource" else 410 if state == "released" else 409
        assert response.status_code == expected_status, response.text
        expected_detail = {
            "other-resource": "Audio operation not found",
            "released": "This render ended without a retained result",
        }.get(state, "Resource work has no confirmed result yet")
        assert response.json() == {"detail": expected_detail}
        if state in {"reserved", "started"}:
            assert response.headers["retry-after"] == "2"
        if state == "other-resource":
            assert client.get(url).status_code == 404
            assert client.get("/api/v1/audio/operations").json()["operations"] == []
        assert ledger.get("resource-reader", operation.operation_id).status == (
            "reserved" if state == "other-resource" else state
        )
        assert ledger.used("resource-reader", resource, start, end) == (state != "released")
        assert client.get("/api/v1/audio/usage").json()["remaining"] == (
            99 if state in {"reserved", "started"} else 100
        )
    finally:
        ledger.close()


def test_future_window_refuses_usage_without_rewriting_clock(
    client: TestClient, tmp_path: Path
) -> None:
    """Clock rollback is unavailable capacity, not a fresh empty account window."""
    ledger = ResourceLedger(str(tmp_path / "billing.db"))
    try:
        future = int(time.time()) + 86400
        window = ledger.technical_window("resource-reader", now=future)
        response = client.get("/api/v1/audio/usage")
        assert response.status_code == 503, response.text
        assert response.json() == {"detail": "Audio capacity clock is unavailable"}
        assert ledger.technical_window("resource-reader", now=future) == window
    finally:
        ledger.close()


@pytest.mark.parametrize("state", ["reserved", "legacy-worker", "completed"])
def test_explicit_http_reconciliation_preserves_proven_custody(
    client: TestClient, tmp_path: Path, state: str
) -> None:
    """Recover owned output or undispatched work; refuse workers without quiescence proof."""
    if state == "completed":
        rendered = client.post(
            "/api/v1/audio/noise",
            json={"duration_s": 0.1, "sample_rate": 8000},
            headers={"Idempotency-Key": "reconcile"},
        )
        assert rendered.status_code == 200, rendered.text
        operation = rendered.headers["x-fluctara-operation-id"]
    else:
        ledger = ResourceLedger(str(tmp_path / "billing.db"))
        try:
            now = int(time.time())
            start, end = ledger.technical_window("resource-reader", now=now)
            row = ledger.reserve(
                ResourceIntent(
                    "resource-reader",
                    state,
                    "audio_generations",
                    "a" * 64,
                    "technical.v1",
                    "FREE",
                    start,
                    end,
                    100,
                ),
                now=now,
            )
            operation = row.operation_id
            if state == "legacy-worker":
                assert ledger.start("resource-reader", operation)
        finally:
            ledger.close()
    url = f"/api/v1/audio/operations/{operation}/reconcile"
    response = client.post(url)
    if state == "legacy-worker":
        assert response.status_code == 409, response.text
        assert response.json() == {"detail": "Worker quiescence provenance is unavailable"}
    else:
        assert response.status_code == 200, response.text
        assert response.json()["status"] == ("succeeded" if state == "completed" else "released")
        assert "worker" not in response.json()
        assert client.post(url).json() == response.json()
    assert client.get("/api/v1/audio/usage").json()["remaining"] == (
        100 if state == "reserved" else 99
    )
    client.headers["Authorization"] = f"Bearer {create_token('foreign-reader', _AUTH_SECRET)}"
    assert client.post(url).status_code == 404


@pytest.mark.parametrize("expired", [False, True])
def test_cancelled_membership_preserves_native_results_and_admission_history(
    client: TestClient, tmp_path: Path, expired: bool
) -> None:
    """Cancellation/expiry changes new limits without deleting or recharging completed audio."""
    from datetime import UTC, datetime, timedelta

    engine = SubscriptionBilling()
    checkout = engine.create_checkout_session("resource-reader", "PREMIUM")
    subscription = engine.complete_checkout(checkout.session_id)
    assert subscription is not None
    body = {"duration_s": 0.1, "sample_rate": 8000}
    headers = {"Idempotency-Key": "paid-period-render"}
    original = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert original.status_code == 200, original.text
    operation = original.headers["x-fluctara-operation-id"]
    before = client.get("/api/v1/audio/usage").json()
    assert (before["tier"], before["limit"], before["remaining"]) == ("PREMIUM", 500, 499)
    assert engine.cancel_subscription("resource-reader")
    if expired:
        # Represent a persisted period that has ended, without changing the
        # process clock or mocking entitlement resolution. Sandbox expiry is separate.
        now = datetime.now(UTC)
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            db.execute(
                "UPDATE subscriptions SET current_period_start=?,current_period_end=? "
                "WHERE subscription_id=?",
                (
                    (now - timedelta(days=31)).isoformat(),
                    (now - timedelta(days=1)).isoformat(),
                    subscription.subscription_id,
                ),
            )
    after = client.get("/api/v1/audio/usage").json()
    tier, limit = ("FREE", 100) if expired else ("PREMIUM", 500)
    assert (after["tier"], after["limit"], after["remaining"]) == (tier, limit, limit - 1)
    assert after["window_start"] == before["window_start"]
    recovered = client.get(f"/api/v1/audio/operations/{operation}/result")
    replay = client.post("/api/v1/audio/noise", json=body, headers=headers)
    assert recovered.status_code == replay.status_code == 200
    assert recovered.content == replay.content == original.content
    assert replay.headers["x-fluctara-operation-id"] == operation
    new = client.post(
        "/api/v1/audio/noise", json=body, headers={"Idempotency-Key": "new-period-render"}
    )
    assert new.status_code == 200 and new.headers["x-fluctara-operation-id"] != operation
    assert client.get("/api/v1/audio/usage").json()["remaining"] == limit - 2
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute(
            "SELECT tier,admitted_limit FROM resource_operations WHERE operation_id=?", (operation,)
        ).fetchone() == ("PREMIUM", 500)
        assert db.execute(
            "SELECT tier,admitted_limit FROM resource_operations WHERE operation_id=?",
            (new.headers["x-fluctara-operation-id"],),
        ).fetchone() == (tier, limit)
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (2,)
