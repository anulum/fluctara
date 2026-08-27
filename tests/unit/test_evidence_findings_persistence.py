# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Persistence Tests
"""Real relational failure-mode proof for authenticated finding persistence."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, insert
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fluctara.contracts.evidence_findings import (
    EvidenceFindingCreate,
    FindingLifecycle,
)
from fluctara.db.models import (
    Base,
    EvidenceFindingHeadRecord,
    EvidenceFindingRevisionRecord,
)
from fluctara.evidence_findings.integrity import (
    build_revision,
    create_request_digest,
    genesis_mac,
    integrity_key_id,
)
from fluctara.evidence_findings.persistence import (
    FindingPersistenceConflict,
    FindingPersistenceError,
    calculate_head_mac,
    decode_revision,
    finding_content,
    persist_change,
    revision_record,
    verify_history,
)
from fluctara.evidence_findings.repository import find_head, revision_rows
from fluctara.evidence_findings.store import EvidenceFindingStore

FIXTURE = Path("tests/fixtures/evidence_findings_v1_examples.json")
KEY = b"persistence-integrity-key-material-at-least-32-bytes"
NOW = datetime(2026, 8, 27, 18, tzinfo=UTC)


def _request() -> EvidenceFindingCreate:
    payload: dict[str, Any] = deepcopy(json.loads(FIXTURE.read_text())["null_result"])
    return EvidenceFindingCreate.model_validate(payload)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def test_decode_empty_chain_and_key_mismatch_fail_closed(db: Session) -> None:
    """Missing, duplicated-field and wrong-key histories cannot be decoded."""
    first = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW).create(
        "owner", "operator", _request()
    )
    head = find_head(db, "owner", first.finding_id)
    assert head is not None
    rows = revision_rows(db, "owner", first.finding_id, 2)
    with pytest.raises(FindingPersistenceError, match="no immutable revisions"):
        verify_history(head, (), KEY, integrity_key_id(KEY))
    rows[0].revision_digest = f"sha256:{'0' * 64}"
    with pytest.raises(FindingPersistenceError, match="differs from canonical"):
        decode_revision(rows[0])
    db.refresh(rows[0])
    with pytest.raises(FindingPersistenceError, match="chain integrity failed"):
        verify_history(head, rows, KEY, "wrong-key-id")


def _head_for(revision_digest: str, revision_mac: str) -> EvidenceFindingHeadRecord:
    head = EvidenceFindingHeadRecord(
        owner_id="owner",
        finding_id="finding.null.1",
        idempotency_key="request.null.1",
        request_digest=create_request_digest(_request()),
        subject_ref="subject:" + "1" * 32,
        current_revision=1,
        current_digest=revision_digest,
        current_revision_mac=revision_mac,
        head_mac="0" * 64,
        integrity_key_id=integrity_key_id(KEY),
        created_at=NOW,
        updated_at=NOW,
    )
    head.head_mac = calculate_head_mac(KEY, head)
    return head


def test_genesis_and_predecessor_mac_must_match_exact_chain() -> None:
    """Individually valid revisions cannot lie about genesis or predecessor MACs."""
    content = finding_content(_request())
    bad_genesis = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=1,
        operator_id="operator",
        recorded_at=NOW,
        previous_revision_sha256=None,
        previous_revision_mac="0" * 64,
        correction_reason=None,
        lifecycle=FindingLifecycle.ACTIVE,
        content=content,
    )
    head = _head_for(bad_genesis.finding_sha256, bad_genesis.revision_mac)
    with pytest.raises(FindingPersistenceError, match="genesis MAC"):
        verify_history(
            head,
            (revision_record("owner", integrity_key_id(KEY), bad_genesis),),
            KEY,
            integrity_key_id(KEY),
        )

    first = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=1,
        operator_id="operator",
        recorded_at=NOW,
        previous_revision_sha256=None,
        previous_revision_mac=genesis_mac(KEY, "finding.null.1"),
        correction_reason=None,
        lifecycle=FindingLifecycle.ACTIVE,
        content=content,
    )
    second = build_revision(
        key=KEY,
        finding_id="finding.null.1",
        revision=2,
        operator_id="reviewer",
        recorded_at=NOW + timedelta(seconds=1),
        previous_revision_sha256=first.finding_sha256,
        previous_revision_mac="0" * 64,
        correction_reason="reviewed",
        lifecycle=FindingLifecycle.CORRECTED,
        content=content.model_copy(
            update={
                "observation": content.observation.model_copy(update={"reason_code": "reviewed"})
            }
        ),
    )
    head = _head_for(second.finding_sha256, second.revision_mac)
    head.current_revision = 2
    head.updated_at = second.recorded_at
    head.head_mac = calculate_head_mac(KEY, head)
    with pytest.raises(FindingPersistenceError, match="predecessor MAC"):
        verify_history(
            head,
            (
                revision_record("owner", integrity_key_id(KEY), first),
                revision_record("owner", integrity_key_id(KEY), second),
            ),
            KEY,
            integrity_key_id(KEY),
        )


def test_real_unique_revision_collision_rolls_back_as_conflict(db: Session) -> None:
    """A database-level duplicate successor is translated to a persistence conflict."""
    store = EvidenceFindingStore(db, integrity_key=KEY, now=lambda: NOW)
    current = store.create("owner", "operator", _request())
    head = find_head(db, "owner", current.finding_id)
    assert head is not None
    content = finding_content(current).model_copy(
        update={"observation": current.observation.model_copy(update={"reason_code": "reviewed"})}
    )

    def insert_collision(session: Session, *_args: object) -> None:
        pending = next(
            item for item in session.new if isinstance(item, EvidenceFindingRevisionRecord)
        )
        session.connection().execute(
            insert(EvidenceFindingRevisionRecord).values(
                owner_id=pending.owner_id,
                finding_id=pending.finding_id,
                revision=pending.revision,
                revision_json=pending.revision_json,
                revision_digest=pending.revision_digest,
                previous_digest=pending.previous_digest,
                previous_mac=pending.previous_mac,
                revision_mac=pending.revision_mac,
                integrity_key_id=pending.integrity_key_id,
                recorded_at=pending.recorded_at,
            )
        )

    event.listen(db, "before_flush", insert_collision, once=True)
    with pytest.raises(FindingPersistenceConflict, match="concurrent evidence finding revision"):
        persist_change(
            db,
            key=KEY,
            key_id=integrity_key_id(KEY),
            now=lambda: NOW + timedelta(seconds=1),
            head=head,
            current=current,
            operator_id="reviewer",
            expected_revision=1,
            expected_digest=current.finding_sha256,
            reason="reviewed",
            lifecycle=FindingLifecycle.CORRECTED,
            content=content,
            maximum_history=256,
        )
