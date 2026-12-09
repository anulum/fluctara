# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tracker data under the privacy pipeline
"""Tracker observations and consents are exported and erased with the rest of an account.

The tracker keeps health data, which is exactly the kind a person is most entitled to take
with them or have deleted. These tests hold the promise: the rows the store writes are owned
by the account in the shared store, so the rights pipeline finds them without the tracker
having to register anything of its own — and erasing one account leaves another's untouched.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.store import HealthDataStore
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation

SUBJECT = "tracker-subject"
OTHER = "tracker-other"


def _moment(hours_ago: float = 0.0) -> str:
    """Return an ISO 8601 moment that far in the past, with an offset."""
    return (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()


@pytest.fixture
def db(tmp_path: Any) -> Iterator[Session]:
    """Open a file-backed application database created from the ORM metadata."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "app.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _fill(db: Session) -> dict[str, Any]:
    """Record tracker data for two accounts and return the subject's observation."""
    store = HealthDataStore(db=db)
    store.grant_consent(SUBJECT, source="oura", scope=["hrv_rmssd"])
    mine = store.record_self_report(SUBJECT, type_id="mood", started_at=_moment(2), value=7.0)
    store.record_self_report(OTHER, type_id="mood", started_at=_moment(2), value=3.0)
    db.commit()
    return mine


def _rows(db: Session, user_id: str) -> list[GenericStore]:
    """Return the tracker rows the store holds for one account."""
    return list(
        db.execute(
            select(GenericStore).where(
                GenericStore.engine == "health_data", GenericStore.user_id == user_id
            )
        )
        .scalars()
        .all()
    )


def test_tracker_rows_are_owned_by_the_account(db: Session) -> None:
    """Observations and consents carry their owner on the column the pipeline reads."""
    _fill(db)
    subject_rows = _rows(db, SUBJECT)
    assert {row.entity_type for row in subject_rows} == {"observation", "consent"}
    assert len(_rows(db, OTHER)) == 1


def test_export_carries_the_accounts_tracker_data(db: Session) -> None:
    """A portability export includes the account's observations and consents."""
    mine = _fill(db)
    result = GenericStoreRightsAdapter(db).process(
        RightsOperation.PORTABILITY, SUBJECT, "job-export"
    )
    exported = result.artifact
    assert exported is not None
    entity_ids = {entry["entity_id"] for entry in exported}
    assert mine["id"] in entity_ids
    assert any(entry["entity_type"] == "consent" for entry in exported)
    assert all(
        entry["entity_type"] != "observation" or entry["engine"] == "health_data"
        for entry in exported
    )


def test_erasure_removes_one_accounts_tracker_data_only(db: Session) -> None:
    """Erasing the subject deletes their observations and consents and nobody else's."""
    _fill(db)
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, SUBJECT, "job-erase")
    db.commit()
    assert _rows(db, SUBJECT) == []
    assert len(_rows(db, OTHER)) == 1
    assert HealthDataStore(db=db).count_observations(OTHER) == 1
    assert HealthDataStore(db=db).count_observations(SUBJECT) == 0


def test_observations_are_sealed_at_rest(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """With a key configured, the stored payload is ciphertext and reads still work.

    These rows hold heart rate, sleep and mood. A stolen database file must yield ciphertext,
    not somebody's health record.
    """
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "tracker-test-key")
    store = HealthDataStore(db=db)
    recorded = store.record_self_report(
        SUBJECT, type_id="mood", started_at=_moment(1), value=7.0, note="a private note"
    )
    db.commit()

    row = db.execute(
        select(GenericStore).where(
            GenericStore.engine == "health_data", GenericStore.entity_id == recorded["id"]
        )
    ).scalar_one()
    assert row.data_json.startswith("phi1:")
    assert "a private note" not in row.data_json
    assert "mood" not in row.data_json

    read_back = HealthDataStore(db=db).get_observation(SUBJECT, recorded["id"])
    assert read_back is not None
    assert read_back["note"] == "a private note"
    assert read_back["value"] == 7.0


def test_a_production_write_without_the_key_fails_closed(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In production, a missing key stops the write rather than storing health data in the clear."""
    from fluctara.db.field_seal import PHISealKeyUnset

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    store = HealthDataStore(db=db)
    with pytest.raises(PHISealKeyUnset):
        store.record_self_report(SUBJECT, type_id="mood", started_at=_moment(1), value=7.0)
