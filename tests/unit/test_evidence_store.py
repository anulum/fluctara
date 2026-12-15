# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measurement Frame Evidence Store Tests
"""Behavioural tests for owner-scoped frame custody on the SQLite runtime."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import PHISealKeyUnset
from fluctara.db.models import Base, EvidenceFrameRecord
from fluctara.evidence.store import (
    EvidenceFrameConflict,
    EvidenceFrameStore,
    EvidenceIntegrityError,
    StoredEvidenceFrame,
)
from tests.orm_session_support import owned_session


@pytest.fixture()
def examples() -> list[FrameEnvelope]:
    """Load the real cross-runtime frame contract fixtures."""

    path = Path(__file__).parents[1] / "fixtures/frame_contract_v1_examples.json"
    return [parse_frame(item) for item in json.loads(path.read_text(encoding="utf-8"))]


@pytest.fixture()
def database(tmp_path: Path) -> Path:
    """Create one file-backed SQLite database through production metadata."""

    path = tmp_path / "evidence.db"
    engine = create_engine(sqlite_url_for_path(path))
    Base.metadata.create_all(engine)
    engine.dispose()
    return path


def _session(database: Path) -> Session:
    engine = create_engine(
        sqlite_url_for_path(database),
        connect_args={"check_same_thread": False, "timeout": 5},
    )
    return owned_session(engine)


def test_ingest_is_idempotent_and_owner_tenant_isolated(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """A frame is stable within one scope and invisible across other scopes."""

    received = datetime(2026, 8, 9, 0, 0, tzinfo=UTC)
    with _session(database) as session:
        store = EvidenceFrameStore(session)
        first = store.ingest("owner-a", examples[0], tenant_id="tenant-a", received_at=received)
        repeated = store.ingest(
            "owner-a",
            examples[0],
            tenant_id="tenant-a",
            received_at=received + timedelta(days=1),
        )
        store.ingest("owner-b", examples[0], tenant_id="tenant-a", received_at=received)
        store.ingest("owner-a", examples[0], tenant_id="tenant-b", received_at=received)

        assert repeated == first
        assert store.count("owner-a", tenant_id="tenant-a") == 1
        assert store.get("owner-b", examples[0].frame_id, tenant_id="tenant-a") is not None
        assert store.get("owner-a", examples[0].frame_id, tenant_id="tenant-b") is not None
        assert store.get("owner-a", examples[0].frame_id) is None
        assert store.get("owner-a", "absent", tenant_id="tenant-a") is None


def test_identity_reuse_with_changed_content_fails_closed(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """One owner/frame identity cannot be rebound to a different payload."""

    changed = parse_frame(
        {**examples[0].model_dump(mode="json", by_alias=True), "stream_id": "changed-stream"}
    )
    with _session(database) as session:
        store = EvidenceFrameStore(session)
        store.ingest("owner-a", examples[0])
        with pytest.raises(EvidenceFrameConflict, match="different canonical content"):
            store.ingest("owner-a", changed)


def test_sensitive_payload_is_sealed_and_tampering_is_detected(
    database: Path,
    examples: list[FrameEnvelope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AES-GCM ciphertext is stored and authenticated before frame parsing."""

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "evidence-store-test-key")
    with _session(database) as session:
        store = EvidenceFrameStore(session)
        stored = store.ingest("owner-a", examples[0])
        row = session.scalar(select(EvidenceFrameRecord))
        assert row is not None
        assert row.payload_json.startswith("phi1:")
        assert examples[0].frame_id not in row.payload_json
        assert store.get("owner-a", examples[0].frame_id) == stored

        row.payload_sha256 = "0" * 64
        session.commit()
        with pytest.raises(EvidenceIntegrityError, match="digest mismatch"):
            store.get("owner-a", examples[0].frame_id)


def test_sensitive_production_write_requires_sealing_key(
    database: Path,
    examples: list[FrameEnvelope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production never persists a sensitive plaintext frame."""

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    with _session(database) as session, pytest.raises(PHISealKeyUnset, match="must be set"):
        EvidenceFrameStore(session).ingest("owner-a", examples[0])


def test_public_payload_does_not_require_phi_key(
    database: Path,
    examples: list[FrameEnvelope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The explicit public privacy class remains readable JSON in production."""

    public = parse_frame(
        {**examples[3].model_dump(mode="json", by_alias=True), "privacy_class": "public"}
    )
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    with _session(database) as session:
        EvidenceFrameStore(session).ingest("owner-a", public)
        row = session.scalar(select(EvidenceFrameRecord))
        assert row is not None
        assert row.payload_json.startswith("{")


def test_time_query_export_delete_and_retention_are_bounded(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """Range queries, exports and erasure retain exact owner boundaries."""

    base = datetime(2026, 8, 1, tzinfo=UTC)
    with _session(database) as session:
        store = EvidenceFrameStore(session)
        for index, frame in enumerate(examples):
            store.ingest("owner-a", frame, received_at=base + timedelta(days=index))
        store.ingest("owner-b", examples[0], received_at=base)

        selected = store.list_frames(
            "owner-a",
            stream_id=examples[2].stream_id,
            start=base + timedelta(days=1),
            end=base + timedelta(days=4),
        )
        assert [item.frame.frame_id for item in selected] == [examples[2].frame_id]
        export = store.export("owner-a", limit=6)
        assert len(export.frames) == 6
        assert len(export.sha256) == 64
        assert export.to_json()["schema"] == "fluctara.evidence-frame-export.v1"
        assert export.truncated is False
        assert store.export("owner-a", limit=5).truncated is True
        ranged_export = store.export(
            "owner-a",
            start=base + timedelta(days=1),
            end=base + timedelta(days=3),
        )
        assert [item.frame.frame_id for item in ranged_export.frames] == [
            examples[1].frame_id,
            examples[2].frame_id,
        ]
        assert ranged_export.truncated is False

        assert store.delete("owner-a", examples[-1].frame_id) is True
        assert store.delete("owner-a", examples[-1].frame_id) is False
        assert store.purge_before("owner-a", base + timedelta(days=2), limit=1) == 1
        assert store.purge_before("owner-a", base + timedelta(days=2), limit=10) == 1
        assert store.purge_before("owner-a", base + timedelta(days=2), limit=10) == 0
        assert store.count("owner-b") == 1


@pytest.mark.parametrize("limit", [0, 1001])
def test_query_and_export_reject_unbounded_limits(
    database: Path,
    limit: int,
) -> None:
    """Callers cannot turn list/export into an unbounded database scan."""

    with _session(database) as session:
        store = EvidenceFrameStore(session)
        with pytest.raises(ValueError, match="limit must be between"):
            store.list_frames("owner", limit=limit)
        with pytest.raises(ValueError, match="limit must be between"):
            store.export("owner", limit=limit)


@pytest.mark.parametrize("limit", [0, 10_001])
def test_retention_rejects_unbounded_batches(database: Path, limit: int) -> None:
    """Retention locks and WAL volume remain explicitly bounded."""

    with _session(database) as session, pytest.raises(ValueError, match="retention batch limit"):
        EvidenceFrameStore(session).purge_before("owner", datetime.now(UTC), limit=limit)


@pytest.mark.parametrize("value", ["", "x" * 129, "bad\nowner"])
def test_owner_identifiers_are_bounded(
    database: Path,
    examples: list[FrameEnvelope],
    value: str,
) -> None:
    """Storage authority identifiers reject empty, oversized and control text."""

    with _session(database) as session, pytest.raises(ValueError, match="owner_id"):
        EvidenceFrameStore(session).ingest(value, examples[0])


def test_concurrent_identical_ingest_collapses_to_one_row(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """Real concurrent SQLite sessions converge on one idempotent frame."""

    def ingest() -> str:
        with _session(database) as session:
            return EvidenceFrameStore(session).ingest("owner-a", examples[0]).payload_sha256

    with ThreadPoolExecutor(max_workers=8) as executor:
        digests = list(executor.map(lambda _: ingest(), range(16)))
    assert len(set(digests)) == 1
    with _session(database) as session:
        assert EvidenceFrameStore(session).count("owner-a") == 1


def test_an_ingest_that_loses_the_insert_race_returns_the_winners_frame(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """A session that misses the key and then loses the insert returns the stored frame.

    The second session looks the key up before the first commits and inserts after it:
    the interleaving the threaded test above reaches only when its threads collide. The
    first session's ingest runs from the second's ``before_commit`` event, after the
    lookup and before the insert is flushed, so the order is the same on every run.
    """

    frame = examples[0]
    winner: list[StoredEvidenceFrame] = []
    with _session(database) as first, _session(database) as second:

        def commit_the_twin_first(_committing: Session) -> None:
            winner.append(EvidenceFrameStore(first).ingest("owner-a", frame))

        event.listen(second, "before_commit", commit_the_twin_first, once=True)
        loser = EvidenceFrameStore(second).ingest("owner-a", frame)
    assert len(winner) == 1
    assert loser == winner[0]
    with _session(database) as session:
        assert EvidenceFrameStore(session).count("owner-a") == 1


def test_orphan_key_and_indexed_provenance_corruption_fail_closed(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """Missing payload rows and altered indexed provenance are never served."""

    with _session(database) as session:
        store = EvidenceFrameStore(session)
        store.ingest("owner-a", examples[0])
        row = session.scalar(select(EvidenceFrameRecord))
        assert row is not None
        row.stream_id = "tampered-stream"
        session.commit()
        with pytest.raises(EvidenceIntegrityError, match="indexed provenance"):
            store.get("owner-a", examples[0].frame_id)

        session.delete(row)
        session.commit()
        with pytest.raises(EvidenceIntegrityError, match="no matching payload"):
            store.get("owner-a", examples[0].frame_id)
        with pytest.raises(EvidenceIntegrityError, match="no matching payload"):
            store.ingest("owner-a", examples[0])


def test_insert_integrity_error_without_competing_key_is_propagated(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """A real database rejection cannot be misreported as an idempotent race."""

    with _session(database) as session:
        session.execute(
            text(
                "CREATE TRIGGER reject_evidence_insert BEFORE INSERT ON evidence_frames "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        )
        session.commit()
        with pytest.raises(IntegrityError):
            EvidenceFrameStore(session).ingest("owner-a", examples[0])
        assert EvidenceFrameStore(session).count("owner-a") == 0


def test_delete_commit_failure_rolls_back_payload_and_key(
    database: Path,
    examples: list[FrameEnvelope],
) -> None:
    """A key-deletion failure restores the payload deleted earlier in the transaction."""

    with _session(database) as session:
        store = EvidenceFrameStore(session)
        store.ingest("owner-a", examples[0])
        session.execute(
            text(
                "CREATE TRIGGER reject_key_delete BEFORE DELETE ON evidence_frame_keys "
                "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
            )
        )
        session.commit()
        with pytest.raises(IntegrityError):
            store.delete("owner-a", examples[0].frame_id)
        assert store.get("owner-a", examples[0].frame_id) is not None
