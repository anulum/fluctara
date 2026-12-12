# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence retention during cutover
"""Exercise a target retention rule that evicts a frame before cutover verification."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from fluctara.contracts.frames import parse_frame
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import EvidenceFrameKeyRecord, EvidenceFrameRecord, EvidenceMigrationRecord
from fluctara.evidence.store import EvidenceFrameStore
from fluctara.ops.evidence_store_migration import (
    EvidenceMigrationError,
    migrate_evidence_store,
    upgrade_database,
)


def test_target_eviction_aborts_cutover_and_allows_clean_retry(tmp_path: Path) -> None:
    """Reject partial copies, preserve the other tenant and retry after lifting retention."""
    source = sqlite_url_for_path(tmp_path / "source.db")
    target = sqlite_url_for_path(tmp_path / "target.db")
    upgrade_database(source)
    # Snapshot the empty upgraded schema once, before either tenant writes.
    with (
        closing(sqlite3.connect(tmp_path / "source.db")) as empty,
        closing(sqlite3.connect(tmp_path / "target.db")) as destination,
    ):
        empty.backup(destination)
    examples = Path(__file__).parents[1] / "fixtures/frame_contract_v1_examples.json"
    frames = [parse_frame(item) for item in json.loads(examples.read_text(encoding="utf-8"))[:2]]
    with Session(create_engine(source, poolclass=NullPool)) as session:
        for frame in frames:
            EvidenceFrameStore(session).ingest("owner", frame, tenant_id="incoming")

    engine = create_engine(target, poolclass=NullPool)
    with Session(engine) as session:
        original = EvidenceFrameStore(session).ingest("owner", frames[0], tenant_id="existing")
    # Retain only the last insert for each owner and tenant, including its idempotency key.
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TRIGGER retain_one_frame AFTER INSERT ON evidence_frames
            BEGIN
                DELETE FROM evidence_frame_keys
                WHERE owner_id = NEW.owner_id AND tenant_scope = NEW.tenant_scope
                    AND frame_id <> NEW.frame_id;
                DELETE FROM evidence_frames
                WHERE owner_id = NEW.owner_id AND tenant_scope = NEW.tenant_scope
                    AND frame_id <> NEW.frame_id;
            END
            """
        )

    with pytest.raises(EvidenceMigrationError, match="target row count or digest"):
        migrate_evidence_store(source, target, "evicted", backup_root=tmp_path / "backup")

    with Session(engine) as session:
        failed = session.get(EvidenceMigrationRecord, "evicted")
        assert failed is not None and failed.state == "failed"
        assert failed.source_rows == 2 and failed.target_sha256 is None
        assert (
            session.scalars(select(EvidenceFrameRecord.frame_id)).one() == original.frame.frame_id
        )
        assert (
            session.scalars(select(EvidenceFrameKeyRecord.frame_id)).one()
            == original.frame.frame_id
        )
        store = EvidenceFrameStore(session)
        assert store.get("owner", original.frame.frame_id, tenant_id="existing") == original

    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER retain_one_frame")
    retry = migrate_evidence_store(source, target, "retry", backup_root=tmp_path / "retry")
    assert retry.state == "complete"
    assert retry.imported_rows == retry.source_rows == 2
    assert retry.source_sha256 == retry.target_sha256
    with Session(engine) as session:
        store = EvidenceFrameStore(session)
        for frame in frames:
            stored = store.get("owner", frame.frame_id, tenant_id="incoming")
            assert stored is not None and stored.frame == frame
        assert store.get("owner", original.frame.frame_id, tenant_id="existing") == original
