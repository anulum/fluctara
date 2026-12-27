# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable render queue custody integration
"""Exercise queue custody against the real resource ledger on file-backed SQLite.

Every case uses the public ledger and queue methods on a temporary billing
database. The invariants are that the queue never admits, refunds or settles by
itself, that its entries are encrypted and bound to the admitted digest, and
that ordering is durable across connections and processes.
"""

import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.billing.resource_execution import ResourceQueueWaiting
from fluctara.billing.resource_ledger import (
    ResourceConflict,
    ResourceIntent,
    ResourceLedger,
    ResourceOperation,
)
from fluctara.billing.resource_queue import (
    RenderFailure,
    ResourceQueue,
    request_digest,
)
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.db.field_seal import PHISealCorruption, PHISealError, PHISealKeyUnset, seal

KEY = "synthetic-queue-key"


def _request(seconds: float) -> dict[str, object]:
    """Return a canonical render request whose digest distinguishes durations."""
    return {"schema": "audio-render.v1", "path": "/api/v1/audio/noise", "body": {"s": seconds}}


def _admit(
    ledger: ResourceLedger,
    queue: ResourceQueue,
    intent: str,
    request: dict[str, object],
    *,
    owner: str = "owner",
    limit: int = 10,
) -> ResourceOperation:
    """Reserve one unit in a fixed window and enqueue its request in the same transaction."""
    return ledger.reserve(
        ResourceIntent(
            owner,
            intent,
            "audio_generations",
            request_digest(request),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            limit,
        ),
        now=110,
        within=queue.admission(request),
    )


@pytest.fixture
def stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[ResourceLedger, ResourceQueue]]:
    """Open a ledger and queue on one encrypted temporary billing database."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    path = str(tmp_path / "billing.db")
    ledger, queue = ResourceLedger(path), ResourceQueue(path)
    yield ledger, queue
    queue.close()
    ledger.close()


def test_admission_and_entry_commit_together_and_are_encrypted(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """A new reservation carries its sealed request; no plaintext settings reach the file."""
    ledger, queue = stores
    request = {**_request(1.5), "body": {"marker": "plaintext-render-setting"}}
    operation = _admit(ledger, queue, "first", request)
    [work] = queue.pending(limit=10)
    assert work.operation == operation and work.request == request and work.error is None
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        stored = db.execute("SELECT request, failure FROM resource_queue").fetchall()
    assert len(stored) == 1 and stored[0][0].startswith("phi1:") and stored[0][1] is None
    assert b"plaintext-render-setting" not in (tmp_path / "billing.db").read_bytes()


def test_custody_failure_rolls_back_new_admission(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """A request that does not match the intent digest leaves neither operation nor entry."""
    ledger, queue = stores
    request = _request(1.0)
    intent = ResourceIntent(
        "owner",
        "mismatch",
        "audio_generations",
        request_digest(_request(2.0)),
        "technical-capacity.v1",
        "FREE",
        100,
        86500,
        10,
    )
    with pytest.raises(ResourceConflict, match="admitted digest"):
        ledger.reserve(intent, now=110, within=queue.admission(request))
    assert ledger.used("owner", "audio_generations", 100, 86500) == 0
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM resource_queue").fetchone() == (0,)


def test_missing_encryption_refuses_before_any_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the key the queue refuses to build custody, so capacity is never reserved."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    path = str(tmp_path / "billing.db")
    ledger, queue = ResourceLedger(path), ResourceQueue(path)
    try:
        with pytest.raises(PHISealKeyUnset):
            _admit(ledger, queue, "no-key", _request(1.0))
        assert ledger.used("owner", "audio_generations", 100, 86500) == 0
    finally:
        queue.close()
        ledger.close()


def test_retry_keeps_sequence_and_legacy_reservation_gains_one_entry(
    stores: tuple[ResourceLedger, ResourceQueue],
) -> None:
    """Same-intent retry keeps its place; a reserved operation without an entry is queued once."""
    ledger, queue = stores
    first = _admit(ledger, queue, "first", _request(1.0))
    legacy_request = _request(2.0)
    legacy = ledger.reserve(
        ResourceIntent(
            "owner",
            "legacy",
            "audio_generations",
            request_digest(legacy_request),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            10,
        ),
        now=110,
    )
    assert [work.operation.operation_id for work in queue.pending(limit=10)] == [first.operation_id]
    second = _admit(ledger, queue, "second", _request(3.0))
    assert _admit(ledger, queue, "legacy", legacy_request) == legacy
    assert _admit(ledger, queue, "first", _request(1.0)) == first
    order = [work.operation.operation_id for work in queue.pending(limit=10)]
    assert order == [first.operation_id, second.operation_id, legacy.operation_id]
    assert ledger.used("owner", "audio_generations", 100, 86500) == 3


def test_sequence_is_durable_across_connections_and_processes(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """Entries admitted by another connection and another process keep admission order."""
    ledger, queue = stores
    path = str(tmp_path / "billing.db")
    first = _admit(ledger, queue, "parent-first", _request(1.0))
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_queue import ResourceQueue, request_digest
ledger, queue = ResourceLedger(sys.argv[1]), ResourceQueue(sys.argv[1])
request = {"schema": "audio-render.v1", "path": "/api/v1/audio/noise", "body": {"s": 2.0}}
row = ledger.reserve(
    ResourceIntent("other", "child", "audio_generations", request_digest(request),
                   "technical-capacity.v1", "FREE", 100, 86500, 10),
    now=110, within=queue.admission(request))
print(row.operation_id)
""",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "FLUCTARA_PHI_ENCRYPTION_KEY": KEY},
    )
    assert child.returncode == 0, child.stderr
    other_ledger, other_queue = ResourceLedger(path), ResourceQueue(path)
    try:
        third = _admit(other_ledger, other_queue, "other-connection", _request(3.0))
    finally:
        other_queue.close()
        other_ledger.close()
    order = [work.operation.operation_id for work in queue.pending(limit=10)]
    assert order == [first.operation_id, child.stdout.strip(), third.operation_id]
    states = queue.states("owner", [first.operation_id, third.operation_id])
    assert (states[first.operation_id].ahead, states[third.operation_id].ahead) == (0, 2)
    assert queue.states("owner", [child.stdout.strip()]) == {}


def test_claimed_work_leaves_the_queue_and_its_request_is_erased(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """Only reserved entries are runnable; detach and prune erase settings of claimed work."""
    ledger, queue = stores
    first = _admit(ledger, queue, "first", _request(1.0))
    second = _admit(ledger, queue, "second", _request(2.0))
    third = _admit(ledger, queue, "third", _request(3.0))
    queue.detach(first.operation_id)
    assert len(queue.pending(limit=10)) == 3, "detach must not erase reserved work"
    assert ledger.start("owner", first.operation_id) is not None
    assert ledger.start("owner", second.operation_id) is not None
    queue.detach(first.operation_id)
    assert [work.operation.operation_id for work in queue.pending(limit=10)] == [third.operation_id]
    assert queue.prune() == 1
    assert queue.pending(limit=10, exclude={third.operation_id}) == []
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        rows = db.execute(
            "SELECT operation_id, request IS NULL FROM resource_queue ORDER BY sequence"
        ).fetchall()
    assert rows == [(first.operation_id, 1), (second.operation_id, 1), (third.operation_id, 0)]
    states = queue.states("owner", [first.operation_id, third.operation_id])
    assert not states[first.operation_id].queued and states[third.operation_id].queued
    with pytest.raises(ValueError, match="page size"):
        queue.pending(limit=0)


@pytest.mark.parametrize(
    "damage",
    [
        "plaintext",
        "wrong-operation",
        "wrong-schema",
        "changed-request",
        "wrong-key",
        "garbage",
        "nonfinite",
    ],
)
def test_unreadable_entries_are_reported_not_rendered_or_released(
    stores: tuple[ResourceLedger, ResourceQueue],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    damage: str,
) -> None:
    """Damaged custody yields an error entry while later valid work and capacity are intact."""
    import json

    ledger, queue = stores
    broken = _admit(ledger, queue, "broken", _request(1.0))
    valid = _admit(ledger, queue, "valid", _request(2.0))
    entry = {
        "schema": "fluctara.resource-queue-entry.v1",
        "owner": "owner",
        "operation_id": broken.operation_id,
        "request": _request(1.0),
    }
    if damage == "wrong-operation":
        entry["operation_id"] = valid.operation_id
    elif damage == "wrong-schema":
        entry["schema"] = "fluctara.resource-queue-entry.v2"
    elif damage == "changed-request":
        entry["request"] = _request(9.0)
    stored = {
        "plaintext": json.dumps(entry),
        "garbage": seal("not json"),
        "nonfinite": seal(json.dumps({**entry, "request": {"body": float("nan")}})),
    }.get(damage, seal(json.dumps(entry)))
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute(
            "UPDATE resource_queue SET request=? WHERE operation_id=?",
            (stored, broken.operation_id),
        )
    if damage == "wrong-key":
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "another-queue-key")
    work = queue.pending(limit=10)
    assert [row.operation_id for row in (item.operation for item in work)] == [
        broken.operation_id,
        valid.operation_id,
    ]
    assert work[0].request is None and work[0].error is not None
    assert [row.operation.operation_id for row in queue.pending(limit=1)] == [broken.operation_id]
    assert [
        row.operation.operation_id for row in queue.pending(limit=1, exclude={broken.operation_id})
    ] == [valid.operation_id]
    if damage == "wrong-key":
        assert work[1].error is not None
    else:
        assert work[1].request == _request(2.0)
    assert ledger.get("owner", broken.operation_id).status == "reserved"
    assert ledger.used("owner", "audio_generations", 100, 86500) == 2
    with pytest.raises(PHISealError):
        queue.states("owner", [broken.operation_id])
    assert queue.states("intruder", [broken.operation_id]) == {}


def test_failure_reason_is_recorded_before_release_and_kept_once(
    stores: tuple[ResourceLedger, ResourceQueue],
) -> None:
    """Reasons attach only to running or released owned work, and the first one wins."""
    ledger, queue = stores
    operation = _admit(ledger, queue, "fails", _request(1.0))
    reason = RenderFailure(422, {"environmental_mix_receipt": {"passed": False}})
    assert not queue.record_failure("owner", operation.operation_id, reason)
    worker = ledger.start("owner", operation.operation_id)
    assert worker is not None
    assert not queue.record_failure("intruder", operation.operation_id, reason)
    assert queue.record_failure("owner", operation.operation_id, reason)
    assert not queue.record_failure("owner", operation.operation_id, RenderFailure(500, "later"))
    ledger.release("owner", operation.operation_id, worker=worker)
    state = queue.states("owner", [operation.operation_id])[operation.operation_id]
    assert state.failure == reason and not state.queued and state.ahead is None
    assert queue.states("intruder", [operation.operation_id]) == {}


def test_failure_reason_bounds_and_damaged_reason_are_refused(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """Invalid statuses and oversized details are refused; damaged stored reasons do not vanish."""
    ledger, queue = stores
    for status, detail in ((200, "ok"), (600, "no"), (500, "x" * 20000)):
        with pytest.raises(ValueError):
            RenderFailure(status, detail)
    # A list detail breaks RenderFailure's typed signature on purpose, so it is built untyped.
    render_failure_untyped: Callable[..., RenderFailure] = RenderFailure
    with pytest.raises(ValueError, match="string or JSON object"):
        render_failure_untyped(500, ["not", "an", "object"])
    operation = _admit(ledger, queue, "damaged", _request(1.0))
    worker = ledger.start("owner", operation.operation_id)
    assert worker is not None
    ledger.release("owner", operation.operation_id, worker=worker)
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute("UPDATE resource_queue SET failure=?", (seal('{"schema":"other"}'),))
    with pytest.raises(PHISealCorruption, match="failure reason"):
        queue.states("owner", [operation.operation_id])
    with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
        db.execute("UPDATE resource_queue SET failure='plaintext'")
    with pytest.raises(PHISealCorruption, match="not encrypted"):
        queue.states("owner", [operation.operation_id])
    assert queue.states("owner", []) == {}


def test_recovery_cannot_release_queued_work_but_releases_unqueued_reservations(
    stores: tuple[ResourceLedger, ResourceQueue],
) -> None:
    """The release check shares the ledger transaction and protects only runnable entries."""
    ledger, queue = stores
    queued = _admit(ledger, queue, "queued", _request(1.0))
    legacy_request = _request(2.0)
    legacy = ledger.reserve(
        ResourceIntent(
            "owner",
            "legacy",
            "audio_generations",
            request_digest(legacy_request),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            10,
        ),
        now=110,
    )
    with pytest.raises(ResourceQueueWaiting, match="queued"):
        ledger.release("owner", queued.operation_id, within=queue.refuse_queued)
    assert ledger.get("owner", queued.operation_id).status == "reserved"
    assert ledger.release("owner", legacy.operation_id, within=queue.refuse_queued).status == (
        "released"
    )
    worker = ledger.start("owner", queued.operation_id)
    assert worker is not None
    released = ledger.release(
        "owner", queued.operation_id, worker=worker, within=queue.refuse_queued
    )
    assert released.status == "released"


def test_queue_requires_durable_storage_and_a_supported_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Volatile storage and unknown queue versions are refused without rewriting custody."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    with pytest.raises(ValueError, match="file-backed"):
        ResourceQueue(":memory:")
    path = str(tmp_path / "billing.db")
    ResourceQueue(path).close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE schema_version SET version=2 WHERE component='resource-queue'")
    with pytest.raises(ResourceSchemaError, match="Unsupported"):
        ResourceQueue(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert db.execute(
            "SELECT version FROM schema_version WHERE component='resource-queue'"
        ).fetchone() == (2,)


def test_guarded_recovery_reports_queued_work_as_pending(
    stores: tuple[ResourceLedger, ResourceQueue], tmp_path: Path
) -> None:
    """Exclusive recovery with no running worker still leaves runnable queued work charged."""
    from fluctara.billing.resource_execution import ResourcePending, reconcile_resource
    from fluctara.billing.resource_results import ResourceResults

    ledger, queue = stores
    results = ResourceResults(str(tmp_path / "billing.db"))
    try:
        queued = _admit(ledger, queue, "queued", _request(1.0))
        with pytest.raises(ResourcePending, match="queued"):
            reconcile_resource(
                ledger, results, "owner", queued.operation_id, keep_reserved=queue.refuse_queued
            )
        assert ledger.get("owner", queued.operation_id).status == "reserved"
        assert queue.states("owner", [queued.operation_id])[queued.operation_id].queued
    finally:
        results.close()
