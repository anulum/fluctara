# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history routes under retries, rebinding, receipts and races
"""Session history through its routes: retries, rebinding, receipts and races.

Every case drives the production routes with records compiled and receipted the
way a client produces them. A race is reproduced by letting the production store
on a second connection commit between the route's own read and write, so each
refusal meets a real competing commit and a real database constraint.
"""

from __future__ import annotations

import base64
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from fluctara.contracts.qualification import (
    EvidenceKind,
    EvidenceResult,
    QualificationEvidence,
    QualificationEvidenceAppend,
)
from fluctara.db import engine as engine_mod
from fluctara.db.field_seal import seal
from fluctara.db.models import SessionHistoryRecord
from fluctara.history.contracts import (
    HistoryAnnotationCreate,
    HistorySnapshot,
    HistorySyncAcknowledgement,
    HistorySyncOperation,
)
from fluctara.history.store import HistoryNotFoundError, SessionHistoryStore, sync_request_digest
from fluctara.qualification.registry import QualificationRegistry
from tests.integration.test_session_history_routes import (
    API,
    OWNER,
    _client,
    _command,
    _compiled_event,
    _create_history,
    _seed_owner,
)
from tests.integration.test_session_history_routes import examples as examples
from tests.integration.test_session_history_routes import history_runtime as history_runtime

Runtime = tuple[Any, Path, Path, datetime]


@contextmanager
def _other_store() -> Iterator[SessionHistoryStore]:
    """Yield the production store on a second connection, as a concurrent request holds it."""
    session = engine_mod.get_session()
    try:
        yield SessionHistoryStore(session)
    finally:
        session.close()


def _before_first(competitor: Callable[..., None], call: Callable[..., Any]) -> Callable[..., Any]:
    """Return ``call``; on its first use ``competitor`` commits first with the same arguments."""
    pending = [competitor]

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if pending:
            pending.pop()(*args, **kwargs)
        return call(*args, **kwargs)

    return wrapped


def _after_first(call: Callable[..., Any], competitor: Callable[[], None]) -> Callable[..., Any]:
    """Return ``call``; right after its first use ``competitor`` commits on another connection."""
    pending = [competitor]

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        result = call(*args, **kwargs)
        if pending:
            pending.pop()()
        return result

    return wrapped


def _compiled(client: TestClient, command: dict[str, Any]) -> dict[str, Any]:
    """Compile ``command`` through the registered-constraint route."""
    response = client.post("/api/v1/personalization/constraint-compile/registered", json=command)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def _receipt(
    client: TestClient,
    result: dict[str, Any],
    identity: str,
    observed: datetime,
    *,
    checkpoints: bool = True,
) -> str:
    """Open a delivery receipt for ``result`` and, unless told not to, its checkpoints."""
    receipt = client.post(
        "/api/v1/delivery/receipts",
        json={
            "idempotency_key": f"race-receipt-{identity}",
            "ir_id": result["compilation"]["ir"]["ir_id"],
            "ir_digest": f"sha256:{result['compilation']['ir_sha256']}",
            "expected_channel_ids": [
                channel["channel_id"] for channel in result["compilation"]["ir"]["channels"]
            ],
        },
    )
    assert receipt.status_code == 201, receipt.text
    value = receipt.json()
    if checkpoints:
        for channel_id in value["expected_channel_ids"]:
            appended = client.post(
                f"/api/v1/delivery/receipts/{value['receipt_id']}/events",
                json=_compiled_event(channel_id, identity, observed),
            )
            assert appended.status_code == 200, appended.text
    return str(value["receipt_id"])


def _creation(
    key: str, receipt_id: str, command: dict[str, Any], result: dict[str, Any]
) -> dict[str, Any]:
    """Return the create-history body a client sends for one compiled, receipted result."""
    return {
        "idempotency_key": key,
        "receipt_id": receipt_id,
        "command": command,
        "expected_constraint_sha256": result["constraint_sha256"],
        "expected_ir_sha256": result["compilation"]["ir_sha256"],
    }


def _note(key: str, observed: datetime, **fields: Any) -> dict[str, Any]:
    """Return a note annotation body."""
    return {
        "idempotency_key": key,
        "kind": "note",
        "summary": "Calm session.",
        "observed_at": observed.isoformat(),
        **fields,
    }


def test_creation_replays_retries_and_refuses_rebound_keys_mismatches_and_bad_receipts(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retry replays the original; every other binding fault is refused by name."""
    app, _, delivery_path, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    command = _command(compile_at)
    result = _compiled(owner, command)
    receipt_a = _receipt(owner, result, "a", compile_at)
    receipt_b = _receipt(owner, result, "b", compile_at)

    body = _creation("create-1", receipt_a, command, result)
    first = owner.post(API, json=body)
    assert first.status_code == 201, first.text
    retried = owner.post(API, json=body)
    assert retried.status_code == 201, retried.text
    assert (retried.json()["history_id"], retried.json()["created_at"]) == (
        first.json()["history_id"],
        first.json()["created_at"],
    )
    rebound = owner.post(API, json={**body, "receipt_id": receipt_b})
    assert (rebound.status_code, rebound.json()["detail"]) == (
        409,
        "history idempotency key is bound to different content",
    )

    refusals = (
        (
            {**body, "idempotency_key": "create-2", "expected_constraint_sha256": "0" * 64},
            409,
            "constraint digest does not match server result",
        ),
        (
            {**body, "idempotency_key": "create-3", "expected_ir_sha256": "0" * 64},
            409,
            "IR digest does not match server result",
        ),
        (
            {**body, "idempotency_key": "create-4", "receipt_id": "receipt-absent"},
            404,
            "delivery receipt not found",
        ),
    )
    for request, status, detail in refusals:
        response = owner.post(API, json=request)
        assert (response.status_code, response.json()["detail"]) == (status, detail)

    later_command = _command(compile_at + timedelta(seconds=1))
    later = _compiled(owner, later_command)
    other_ir = _receipt(owner, later, "other-ir", compile_at)
    unchecked = _receipt(owner, result, "unchecked", compile_at, checkpoints=False)
    altered = _receipt(owner, result, "altered", compile_at)
    with closing(sqlite3.connect(delivery_path)) as connection, connection:
        altered_rows = connection.execute(
            "UPDATE delivery_events SET event_json = event_json || ' ' WHERE receipt_id = ?",
            (altered,),
        ).rowcount
    assert altered_rows == 1
    for key, receipt_id, detail in (
        ("create-5", other_ir, "receipt does not match compiled output"),
        ("create-6", unchecked, "receipt lacks complete compiler checkpoints"),
        ("create-7", altered, "delivery receipt integrity failed"),
    ):
        response = owner.post(API, json=_creation(key, receipt_id, command, result))
        assert (response.status_code, response.json()["detail"]) == (409, detail)

    def same_request_first(plaintext: str) -> None:
        with _other_store() as other:
            other.create(OWNER, "create-8", HistorySnapshot.model_validate_json(plaintext))

    with monkeypatch.context() as patch:
        patch.setattr("fluctara.history.store.seal", _before_first(same_request_first, seal))
        raced = owner.post(API, json=_creation("create-8", receipt_a, command, result))
    assert raced.status_code == 201, raced.text
    with _other_store() as other:
        winner = other.get(OWNER, raced.json()["history_id"])
    assert winner.idempotency_key == "create-8"

    def other_receipt_first(plaintext: str) -> None:
        snapshot = HistorySnapshot.model_validate_json(plaintext)
        with _other_store() as other:
            other.create(OWNER, "create-9", snapshot.model_copy(update={"receipt_id": receipt_b}))

    with monkeypatch.context() as patch:
        patch.setattr("fluctara.history.store.seal", _before_first(other_receipt_first, seal))
        lost = owner.post(API, json=_creation("create-9", receipt_a, command, result))
    assert (lost.status_code, lost.json()["detail"]) == (
        409,
        "session history identity changed concurrently",
    )


def test_annotations_replay_and_refuse_rebinding_corrections_concurrency_and_bad_cursors(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each annotation refusal leaves the record at its revision; a cursor must stay signed."""
    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    first_id = _create_history(owner, compile_at, "notes-1")["history_id"]
    second_id = _create_history(owner, compile_at + timedelta(seconds=1), "notes-2")["history_id"]
    notes = f"{API}/{first_id}/annotations"

    added = owner.post(notes, params={"expected_revision": 1}, json=_note("note-1", compile_at))
    assert added.status_code == 200, added.text
    annotation_id = added.json()["annotations"][0]["annotation_id"]
    replayed = owner.post(notes, params={"expected_revision": 1}, json=_note("note-1", compile_at))
    assert replayed.status_code == 200, replayed.text
    assert (replayed.json()["revision"], len(replayed.json()["annotation_history"])) == (2, 1)

    for revision, body, status, detail in (
        (
            2,
            _note("note-1", compile_at, summary="Different session."),
            409,
            "annotation idempotency key is bound to different content",
        ),
        (
            2,
            _note("fix-0", compile_at, correction_of="annotation-absent"),
            404,
            "annotation to correct was not found",
        ),
    ):
        response = owner.post(notes, params={"expected_revision": revision}, json=body)
        assert (response.status_code, response.json()["detail"]) == (status, detail)
    corrected = owner.post(
        notes,
        params={"expected_revision": 2},
        json=_note("fix-1", compile_at, summary="Calmer than noted.", correction_of=annotation_id),
    )
    assert corrected.status_code == 200, corrected.text
    again = owner.post(
        notes,
        params={"expected_revision": 3},
        json=_note("fix-2", compile_at, correction_of=annotation_id),
    )
    assert (again.status_code, again.json()["detail"]) == (409, "annotation was already corrected")

    def another_note() -> None:
        with _other_store() as other:
            other.append_annotation(
                OWNER,
                first_id,
                3,
                HistoryAnnotationCreate.model_validate(_note("note-2", compile_at)),
            )

    with monkeypatch.context() as patch:
        patch.setattr(
            SessionHistoryStore, "get", _after_first(SessionHistoryStore.get, another_note)
        )
        stale = owner.post(notes, params={"expected_revision": 3}, json=_note("note-3", compile_at))
    assert (stale.status_code, stale.json()["detail"]) == (
        409,
        "session history changed concurrently",
    )
    assert owner.get(f"{API}/{first_id}").json()["revision"] == 4

    def same_key_elsewhere(plaintext: str) -> None:
        with _other_store() as other:
            other.append_annotation(
                OWNER, second_id, 1, HistoryAnnotationCreate.model_validate_json(plaintext)
            )

    with monkeypatch.context() as patch:
        patch.setattr("fluctara.history.store.seal", _before_first(same_key_elsewhere, seal))
        lost = owner.post(notes, params={"expected_revision": 4}, json=_note("note-4", compile_at))
    assert (lost.status_code, lost.json()["detail"]) == (
        409,
        "annotation identity changed concurrently",
    )
    assert owner.get(f"{API}/{first_id}").json()["revision"] == 4
    assert owner.get(f"{API}/{second_id}").json()["revision"] == 2

    page = owner.get(API, params={"limit": 1})
    cursor = page.json()["next_cursor"]
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    altered_body = raw[:-32].replace(b"history-", b"historx-")
    altered = base64.urlsafe_b64encode(altered_body + raw[-32:]).decode().rstrip("=")
    refused = owner.get(API, params={"cursor": altered})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "history cursor is invalid or belongs to another owner",
    )
    with _other_store() as other:
        for bad_id in ("", "h" * 129):
            bad_cursor = other._encode_cursor(OWNER, compile_at, bad_id)
            bad_page = owner.get(API, params={"cursor": bad_cursor})
            assert (bad_page.status_code, bad_page.json()["detail"]) == (
                422,
                "history cursor is invalid or belongs to another owner",
            )
        second_owner = "history-second-owner"
        base_snapshot = other.snapshot(other.get(OWNER, first_id))
        second_row, _ = other.create(
            second_owner,
            "second-owner-create-1",
            base_snapshot.model_copy(update={"receipt_id": "receipt-second-owner-1"}),
        )
        other.append_annotation(
            second_owner,
            second_row.history_id,
            1,
            HistoryAnnotationCreate.model_validate(
                _note("second-owner-note-1", compile_at, summary="Second owner note.")
            ),
        )
        owner_rows, owner_cursor = other.list_rows(OWNER, cursor=None, limit=10)
        assert ([row.history_id for row in owner_rows], owner_cursor) == (
            [second_id, first_id],
            None,
        )
        second_rows, second_cursor = other.list_rows(second_owner, cursor=None, limit=10)
        assert ([row.history_id for row in second_rows], second_cursor) == (
            [second_row.history_id],
            None,
        )
        assert other.list_rows("history-stranger", cursor=None, limit=10) == ((), None)

        owner_active, owner_history = other.annotations(OWNER, first_id)
        assert len(owner_active) >= 1 and len(owner_history) >= 2
        assert other.annotations(second_owner, first_id) == ((), ())
        assert other.annotations(OWNER, second_row.history_id) == ((), ())


def test_deletion_refuses_stale_or_rebound_requests_and_changes_made_in_between(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deletion redacts only the revision the caller saw, and only once per key."""
    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    first_id = _create_history(owner, compile_at, "delete-1")["history_id"]
    second_id = _create_history(owner, compile_at + timedelta(seconds=1), "delete-2")["history_id"]

    def delete(history_id: str, key: str, revision: int) -> Any:
        return owner.request(
            "DELETE",
            f"{API}/{history_id}",
            json={"idempotency_key": key, "expected_revision": revision},
        )

    stale = delete(first_id, "delete-stale", 7)
    assert (stale.status_code, stale.json()["detail"]) == (
        409,
        "expected revision 7, current revision is 1",
    )

    def note_in_between() -> None:
        with _other_store() as other:
            other.append_annotation(
                OWNER,
                first_id,
                1,
                HistoryAnnotationCreate.model_validate(_note("late", compile_at)),
            )

    with monkeypatch.context() as patch:
        patch.setattr(
            SessionHistoryStore, "get", _after_first(SessionHistoryStore.get, note_in_between)
        )
        raced = delete(first_id, "delete-raced", 1)
    assert (raced.status_code, raced.json()["detail"]) == (
        409,
        "session history changed concurrently",
    )
    kept = owner.get(f"{API}/{first_id}").json()
    assert (kept["revision"], len(kept["annotations"])) == (2, 1)

    def same_key_elsewhere() -> None:
        with _other_store() as other:
            other.delete(OWNER, second_id, "delete-shared", 1)

    with monkeypatch.context() as patch:
        patch.setattr(
            SessionHistoryStore, "get", _after_first(SessionHistoryStore.get, same_key_elsewhere)
        )
        lost = delete(first_id, "delete-shared", 2)
    assert (lost.status_code, lost.json()["detail"]) == (409, "deletion changed concurrently")
    assert owner.get(f"{API}/{first_id}").status_code == 200
    assert owner.get(f"{API}/{second_id}").status_code == 404

    deleted = delete(first_id, "delete-final", 2)
    assert deleted.status_code == 200, deleted.text
    assert (deleted.json()["revision"], deleted.json()["deleted_annotations"]) == (3, 1)
    rebound = delete(first_id, "delete-final", 1)
    assert (rebound.status_code, rebound.json()["detail"]) == (
        409,
        "deletion idempotency key is bound to different content",
    )
    for gone in (
        owner.get(f"{API}/compare", params={"left": first_id, "right": second_id}),
        owner.post(
            f"{API}/{first_id}/annotations",
            params={"expected_revision": 3},
            json=_note("after", compile_at),
        ),
    ):
        assert (gone.status_code, gone.json()["detail"]) == (404, "session history not found")
    tombstones = owner.get(f"{API}/export").json()["tombstones"]
    assert sorted((item["history_id"], item["revision"]) for item in tombstones) == sorted(
        [(first_id, 3), (second_id, 2)]
    )
    with _other_store() as other:
        redacted_row = other._db.scalar(
            select(SessionHistoryRecord).where(SessionHistoryRecord.history_id == first_id)
        )
        assert redacted_row is not None
        assert redacted_row.snapshot_ciphertext is None
        with pytest.raises(HistoryNotFoundError, match="session history was deleted"):
            other.snapshot(redacted_row)
        assert len(other.tombstones(OWNER)) == 2
        assert other.tombstones("history-stranger") == ()


def test_offline_sync_acknowledges_conflicts_absent_records_deletions_and_lost_races(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every offline outcome is acknowledged, retained, and replayed on retry."""
    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history_id = _create_history(owner, compile_at, "sync-1")["history_id"]
    other_id = _create_history(owner, compile_at + timedelta(seconds=1), "sync-2")["history_id"]

    def operation(
        operation_id: str, target: str, revision: int, action: str = "add_annotation", **note: Any
    ) -> dict[str, Any]:
        value: dict[str, Any] = {
            "operation_id": operation_id,
            "history_id": target,
            "action": action,
            "expected_revision": revision,
        }
        if action == "add_annotation":
            value["annotation"] = _note(f"content-{operation_id}", compile_at, **note)
        return value

    def sync(*operations: dict[str, Any]) -> list[dict[str, Any]]:
        response = owner.post(
            f"{API}/sync", json={"device_id": "offline-tablet", "operations": list(operations)}
        )
        assert response.status_code == 200, response.text
        return cast(list[dict[str, Any]], response.json()["acknowledgements"])

    outcomes = sync(
        operation("op-1", history_id, 1),
        operation("op-2", history_id, 1),
        operation("op-3", history_id, 2, action="delete_history"),
        operation("op-4", history_id, 3),
    )
    assert [(item["status"], item["detail"]) for item in outcomes] == [
        ("applied", "annotation applied"),
        ("conflict", "expected revision 1, current revision is 2"),
        ("applied", "history redacted"),
        ("not_found", "session history not found"),
    ]
    rebound, absent_again = sync(
        operation("op-1", history_id, 1, summary="A different note."),
        operation("op-4", history_id, 3),
    )
    assert (rebound["status"], rebound["detail"]) == (
        "conflict",
        "offline operation identity is bound to different content",
    )
    assert (absent_again["status"], absent_again["detail"]) == (
        "replayed",
        "session history not found",
    )

    raced_operation = operation("op-5", other_id, 1)
    digest = sync_request_digest(HistorySyncOperation.model_validate(raced_operation))

    def same_operation_elsewhere() -> None:
        with _other_store() as other:
            other.remember_sync(
                OWNER,
                "offline-tablet",
                "op-5",
                digest,
                HistorySyncAcknowledgement(
                    operation_id="op-5",
                    status="applied",
                    history_id=other_id,
                    revision=2,
                    detail="annotation applied",
                ),
            )

    with monkeypatch.context() as patch:
        patch.setattr(
            SessionHistoryStore,
            "append_annotation",
            _after_first(SessionHistoryStore.append_annotation, same_operation_elsewhere),
        )
        (lost,) = sync(raced_operation)
    assert (lost["status"], lost["detail"]) == (
        "conflict",
        "offline operation changed concurrently",
    )
    (retried,) = sync(raced_operation)
    assert (retried["status"], retried["revision"]) == ("replayed", 2)


def test_replay_eligibility_export_and_comparison_follow_current_and_retired_sources(
    history_runtime: Runtime,
    examples: dict[str, Any],
) -> None:
    """A changed qualification or a retired receipt stops replay; export pages past 100."""
    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history_id = _create_history(owner, compile_at, "replay")["history_id"]
    assert owner.post(f"{API}/{history_id}/replay").status_code == 200

    session = engine_mod.get_session()
    try:
        registry = QualificationRegistry(session)
        current = registry.get_claim(OWNER, "qualification.audio.1")
        registry.append_evidence(
            OWNER,
            OWNER,
            current.qualification_id,
            QualificationEvidenceAppend(
                expected_version=current.version,
                evidence=(
                    QualificationEvidence(
                        evidence_id="evidence.audio.recheck",
                        kind=EvidenceKind.VERIFICATION,
                        result=EvidenceResult.POSITIVE,
                        artifact_sha256="6" * 64,
                        observed_at=compile_at,
                    ),
                ),
            ),
        )
    finally:
        session.close()
    replay = owner.post(f"{API}/{history_id}/replay")
    assert (replay.status_code, replay.json()["detail"]) == (
        409,
        "historical setup no longer reconstructs exactly",
    )
    assert owner.get(f"{API}/{history_id}").json()["replay"] == {
        "eligible": False,
        "reasons": ["historical_setup_no_longer_reconstructs_exactly"],
    }

    with _other_store() as store:
        snapshot = store.snapshot(store.get(OWNER, history_id))
        for index in range(100):
            store.create(
                OWNER,
                f"retired-{index:03d}",
                snapshot.model_copy(update={"receipt_id": f"receipt-retired-{index:03d}"}),
            )
    export = owner.get(f"{API}/export")
    assert export.status_code == 200, export.text
    entries = export.json()["entries"]
    assert len(entries) == 101
    retired = [item for item in entries if item["receipt_id"].startswith("receipt-retired-")]
    assert len(retired) == 100
    assert {(item["receipt_status"], tuple(item["replay"]["reasons"])) for item in retired} == {
        ("partial", ("delivery_receipt_not_found",))
    }
    missing = owner.get(f"{API}/compare", params={"left": history_id, "right": "history-absent"})
    assert (missing.status_code, missing.json()["detail"]) == (404, "session history not found")
