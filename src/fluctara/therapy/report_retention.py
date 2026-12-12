# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy report retention
"""Order therapy report writes against withdrawal across both HTTP versions."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.therapy.orm_compat_store import ORMTherapyCompatStore
from fluctara.therapy.suite import TherapySuite


def reserve_reports(store: PersistentEngineMixin, user_id: str) -> None:
    """Reserve the subject through commit or request rollback, even on first insert.

    Native compare-and-set releases clean reads. Reserve inside its callback
    on every attempt, then recheck permission. Compatibility writers replace
    the whole profile, so they reserve before loading it. PostgreSQL uses a
    transaction lock in the therapy namespace. SQLite reserves the writer.
    """
    db = store._db
    assert db is not None
    if db.get_bind().dialect.name == "sqlite":
        store._begin_immediate_if_sqlite()
    else:
        db.execute(
            text("SELECT pg_advisory_xact_lock(5523538, hashtext(:subject))"),
            {"subject": user_id},
        )


def forget_therapy_reports(user_id: str, db: Session) -> int:
    """Erase native answers and both diaries, keeping preferences and sessions.

    Count individual diary entries and scored reports. Rewrite only changed
    profiles with their original engine's sealing policy. Increment the version
    so a pending preference edit must reload the cleared profile on retry.
    """
    native = TherapySuite(db)
    reserve_reports(native, user_id)
    removed = 0
    stores = (native, ORMTherapyCompatStore(db))
    for store in stores:
        owned = (
            db.query(GenericStore)
            .filter_by(engine=store._engine_name, user_id=user_id, entity_id=user_id)
            .populate_existing()
            .with_for_update()
        )
        if store is native:
            outcome = owned.filter_by(entity_type="outcome").one_or_none()
            if outcome is not None:
                removed += len(native._decode_payload(outcome.data_json)["records"])
                db.delete(outcome)
        profile = owned.filter_by(entity_type="profile").one_or_none()
        if profile is None:
            continue
        data = store._decode_payload(profile.data_json)
        if not data.get("mood_entries") and not data.get("assessment_history"):
            continue
        for key in ("mood_entries", "assessment_history"):
            if entries := data.get(key):
                removed += len(entries)
                data[key] = []
        profile.data_json = store._encode_payload(data)
        profile.version += 1
    db.commit()
    return removed
