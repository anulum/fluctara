# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tracker self-report retention
"""Order self-report inserts and selective erasure across database workers."""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.health_data.observations import Provenance
from fluctara.health_data.store import HealthDataStore


def reserve_tracker(store: HealthDataStore, user_id: str) -> None:
    """Reserve the writer before admission or removal, even for an empty tracker.

    SQLite reserves the write transaction. PostgreSQL uses a transaction lock
    per subject in the tracker namespace. Commit or request rollback releases
    it, so an admitted insert cannot land after a completed purge.
    """
    db = store._db
    assert db is not None
    if db.get_bind().dialect.name == "sqlite":
        store._begin_immediate_if_sqlite()
    else:
        db.execute(
            text("SELECT pg_advisory_xact_lock(5526091, hashtext(:subject))"),
            {"subject": user_id},
        )


def forget_tracker_reports(user_id: str, db: Session) -> int:
    """Remove only the subject's typed observations, including notes and intervals.

    Provenance lives in each sealed payload. Read bounded batches in primary
    key order, including legacy plaintext rows. Keep the source consents and
    imported records intact. Never page by offset while deleting rows.
    """
    store = HealthDataStore(db)
    reserve_tracker(store, user_id)
    owned = (
        GenericStore.engine == store._engine_name,
        GenericStore.entity_type == "observation",
        GenericStore.user_id == user_id,
    )
    page = (
        select(GenericStore.id, GenericStore.data_json)
        .where(*owned)
        .order_by(GenericStore.id)
        .limit(500)
    )
    removed = 0
    batch = page
    while rows := db.execute(batch).all():
        batch = page.where(GenericStore.id > rows[-1].id)
        ids = [
            row.id
            for row in rows
            if store._decode_payload(row.data_json)["provenance"] == Provenance.SELF_REPORT
        ]
        if ids:
            removed += (
                db.query(GenericStore)
                .filter(*owned, GenericStore.id.in_(ids))
                .delete(synchronize_session=False)
            )
    db.commit()
    return removed
