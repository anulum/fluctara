# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history store under replay, rebinding and races
"""The session history store refuses rebound identities and concurrent changes.

A real history is recorded through the routes, then the store itself is driven
through exact replays, idempotency keys rebound to other content, writers that
lose an insert race, revisions changed by another connection between a check and
a write, and cursors that were forged or altered.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from fluctara.db import engine as engine_mod
from fluctara.db.models import SessionHistoryRecord, SessionHistorySyncRecord
from fluctara.history.contracts import (
    HistoryAnnotationCreate,
    HistoryAnnotationKind,
    HistorySyncAcknowledgement,
)
from fluctara.history.store import (
    HistoryConflictError,
    HistoryNotFoundError,
    HistoryPolicyError,
    SessionHistoryStore,
)
from tests.integration.test_session_history_routes import (
    OWNER,
    _client,
    _create_history,
    _seed_owner,
)
from tests.integration.test_session_history_routes import examples as examples
from tests.integration.test_session_history_routes import history_runtime as history_runtime

Runtime = tuple[Any, Path, Path, datetime]


@contextmanager
def _store() -> Iterator[tuple[Session, SessionHistoryStore]]:
    """Yield a store bound to a fresh session of the runtime database."""
    session = engine_mod.get_session()
    try:
        yield session, SessionHistoryStore(session)
    finally:
        session.close()


def _recorded(runtime: Runtime, examples: dict[str, Any], identity: str) -> str:
    """Record one real history through the routes and return its identifier."""
    app, _, _, compile_at = runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    return str(_create_history(owner, compile_at, identity)["history_id"])


def _bump_revision_elsewhere(history_id: str) -> None:
    """Advance the stored revision on another connection, as a concurrent writer would."""
    other = engine_mod.get_session()
    try:
        other.execute(
            update(SessionHistoryRecord)
            .where(SessionHistoryRecord.history_id == history_id)
            .values(revision=SessionHistoryRecord.revision + 1)
        )
        other.commit()
    finally:
        other.close()


def _then(
    read: Callable[[str, str], SessionHistoryRecord], effect: Callable[[], None]
) -> Callable[[str, str], SessionHistoryRecord]:
    """Return ``read`` followed by ``effect``: the record is read, then changed elsewhere."""

    def stale_read(owner_id: str, history_id: str) -> SessionHistoryRecord:
        row = read(owner_id, history_id)
        effect()
        return row

    return stale_read


def _blind_once(
    lookup: Callable[[str, str], Any],
) -> Callable[[str, str], Any]:
    """Return ``lookup`` that misses once, as a writer that loses an insert race sees it."""
    calls: list[str] = []

    def lookup_after_race(owner_id: str, key: str) -> Any:
        calls.append(key)
        return None if len(calls) == 1 else lookup(owner_id, key)

    return lookup_after_race


def test_creation_replays_exactly_and_refuses_a_rebound_key_even_after_an_insert_race(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The original snapshot replays; other content under its key is refused."""
    history_id = _recorded(history_runtime, examples, "store-create")
    with _store() as (_, store):
        row = store.get(OWNER, history_id)
        snapshot = store.snapshot(row)
        replayed, replayed_snapshot = store.create(OWNER, row.idempotency_key, snapshot)
        assert (replayed.history_id, replayed_snapshot) == (history_id, snapshot)
        rebound = snapshot.model_copy(update={"recorded_at": snapshot.recorded_at + timedelta(1)})
        with pytest.raises(HistoryConflictError, match="bound to different content"):
            store.create(OWNER, row.idempotency_key, rebound)

        real_lookup = store._record_by_replay
        monkeypatch.setattr(store, "_record_by_replay", _blind_once(real_lookup))
        raced, raced_snapshot = store.create(OWNER, row.idempotency_key, snapshot)
        assert (raced.history_id, raced_snapshot) == (history_id, snapshot)
        monkeypatch.setattr(store, "_record_by_replay", _blind_once(real_lookup))
        with pytest.raises(HistoryConflictError, match="identity changed concurrently"):
            store.create(OWNER, row.idempotency_key, rebound)


def test_annotations_replay_refuse_rebinding_unknown_or_repeated_corrections_and_races(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every annotation refusal leaves the record at the revision it had."""
    history_id = _recorded(history_runtime, examples, "store-annotations")
    observed = history_runtime[3]
    first = HistoryAnnotationCreate(
        idempotency_key="store-note-1",
        kind=HistoryAnnotationKind.NOTE,
        summary="First note.",
        observed_at=observed,
    )
    with _store() as (_, store):
        added, revision = store.append_annotation(OWNER, history_id, 1, first)
        assert revision == 2
        replayed, replay_revision = store.append_annotation(OWNER, history_id, 1, first)
        assert (replayed.annotation_id, replay_revision) == (added.annotation_id, 2)
        with pytest.raises(HistoryConflictError, match="bound to different content"):
            store.append_annotation(
                OWNER, history_id, 2, first.model_copy(update={"summary": "Other."})
            )

        def correction(key: str, target: str) -> HistoryAnnotationCreate:
            return first.model_copy(update={"idempotency_key": key, "correction_of": target})

        with pytest.raises(HistoryNotFoundError, match="annotation to correct was not found"):
            store.append_annotation(
                OWNER, history_id, 2, correction("store-fix-0", "annotation-absent")
            )
        _, revision = store.append_annotation(
            OWNER, history_id, 2, correction("store-fix-1", added.annotation_id)
        )
        assert revision == 3
        with pytest.raises(HistoryConflictError, match="annotation was already corrected"):
            store.append_annotation(
                OWNER, history_id, 3, correction("store-fix-2", added.annotation_id)
            )

        second = first.model_copy(update={"idempotency_key": "store-note-2"})
        with monkeypatch.context() as patch:
            patch.setattr(
                store, "get", _then(store.get, lambda: _bump_revision_elsewhere(history_id))
            )
            with pytest.raises(HistoryConflictError, match="session history changed concurrently"):
                store.append_annotation(OWNER, history_id, 3, second)

        current = store.get(OWNER, history_id).revision
        assert current == 4
        monkeypatch.setattr(
            store, "_annotation_by_replay", _blind_once(store._annotation_by_replay)
        )
        with pytest.raises(HistoryConflictError, match="annotation identity changed concurrently"):
            store.append_annotation(OWNER, history_id, current, first)
        assert store.get(OWNER, history_id).revision == current


def test_deletion_refuses_stale_revisions_concurrent_changes_and_rebound_keys(
    history_runtime: Runtime,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deletion redacts only the revision the caller saw, and only once per key."""
    history_id = _recorded(history_runtime, examples, "store-delete")
    with _store() as (_, store):
        with pytest.raises(
            HistoryConflictError, match="expected revision 7, current revision is 1"
        ):
            store.delete(OWNER, history_id, "store-delete-stale", 7)

        with monkeypatch.context() as patch:
            patch.setattr(
                store, "get", _then(store.get, lambda: _bump_revision_elsewhere(history_id))
            )
            with pytest.raises(HistoryConflictError, match="session history changed concurrently"):
                store.delete(OWNER, history_id, "store-delete-raced", 1)
        row = store.get(OWNER, history_id)
        assert (row.revision, row.deleted_at, row.snapshot_ciphertext is not None) == (
            2,
            None,
            True,
        )

        def competing_deletion() -> None:
            other = engine_mod.get_session()
            try:
                other.add(
                    SessionHistorySyncRecord(
                        owner_id=OWNER,
                        device_id="direct-delete",
                        operation_id="store-delete-contended",
                        request_sha256="0" * 64,
                        response_json="{}",
                        created_at=datetime.now(UTC),
                    )
                )
                other.commit()
            finally:
                other.close()

        with monkeypatch.context() as patch:
            patch.setattr(store, "get", _then(store.get, competing_deletion))
            with pytest.raises(HistoryConflictError, match="deletion changed concurrently"):
                store.delete(OWNER, history_id, "store-delete-contended", 2)
        assert store.get(OWNER, history_id).deleted_at is None

        deleted = store.delete(OWNER, history_id, "store-delete-final", 2)
        assert (deleted.revision, deleted.deleted_annotations) == (3, 0)
        with pytest.raises(HistoryNotFoundError, match="session history was deleted"):
            store.snapshot(row)
        with pytest.raises(HistoryConflictError, match="bound to different content"):
            store.delete(OWNER, history_id, "store-delete-final", 1)
        tombstone = store.tombstones(OWNER)
        assert [(item.history_id, item.revision) for item in tombstone] == [(history_id, 3)]


def test_offline_acknowledgements_and_cursors_refuse_rebinding_and_forgery(
    history_runtime: Runtime,
) -> None:
    """A remembered acknowledgement replays once per identity; cursors must be signed."""
    acknowledgement = HistorySyncAcknowledgement(
        operation_id="op-1",
        status="applied",
        history_id="history-1",
        revision=2,
        detail="annotation applied",
    )
    with _store() as (_, store):
        assert store.sync_replay(OWNER, "device-1", "op-1", "a" * 64) is None
        store.remember_sync(OWNER, "device-1", "op-1", "a" * 64, acknowledgement)
        replayed = store.sync_replay(OWNER, "device-1", "op-1", "a" * 64)
        assert replayed == acknowledgement.model_copy(update={"status": "replayed"})
        with pytest.raises(HistoryConflictError, match="bound to different content"):
            store.sync_replay(OWNER, "device-1", "op-1", "b" * 64)
        with pytest.raises(HistoryConflictError, match="offline operation changed concurrently"):
            store.remember_sync(OWNER, "device-1", "op-1", "a" * 64, acknowledgement)

        now = datetime.now(UTC)
        signed = store._encode_cursor(OWNER, now, "history-1")
        assert store.list_rows(OWNER, cursor=signed, limit=1) == ((), None)
        raw = base64.urlsafe_b64decode(signed + "=" * (-len(signed) % 4))
        altered = raw[:-32].replace(b"history-1", b"history-2") + raw[-32:]
        forged = (
            base64.urlsafe_b64encode(altered).decode().rstrip("="),
            store._encode_cursor(OWNER, now, ""),
            store._encode_cursor(OWNER, now, "h" * 129),
            store._encode_cursor("another-owner", now, "history-1"),
        )
        for cursor in forged:
            with pytest.raises(HistoryPolicyError, match="invalid or belongs to another owner"):
                store.list_rows(OWNER, cursor=cursor, limit=1)
