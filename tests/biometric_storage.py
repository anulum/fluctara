# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric records for retention and erasure checks
"""Exercise the registered operations against separate recording and questionnaire files."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.db.sessions import RecordingSample, SessionStore
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager
from tests.recording_store_support import recording_files


@dataclass(frozen=True)
class BiometricStores:
    """Use the job's database session alongside a recording store with its own connection."""

    db: Session
    recordings: SessionStore

    def record(self, subject: str) -> None:
        """Save one sample and two answers, one of them outside the recording session."""
        session = self.recordings.create(user_id=subject)
        self.recordings.add_recording_batch(session.id, [RecordingSample(t_s=1.0, heart_rate=63.0)])
        questions = ORMQuestionnaireManager(self.db)
        for link in (session.id, None):
            questions.submit("pre_session_v1", {"stress": 3}, session_id=link, user_id=subject)

    def counts(self, subject: str) -> tuple[int, int]:
        """Read stored sample and answer counts, including answers without a session ID."""
        (session,) = self.recordings.list_recent_for_user(subject)
        with Session(self.db.get_bind()) as reader:
            answers = ORMQuestionnaireManager(reader).get_for_user(subject)
        return self.recordings.recording_sample_count(session.id), len(answers)


@pytest.fixture
def biometric_stores(tmp_path: Path) -> Iterator[BiometricStores]:
    """Give two subjects independent records and restore the caller's recording store."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "questionnaires.db"))
    try:
        # SQLite would otherwise commit each table and index separately.
        with engine.begin() as connection:
            connection.exec_driver_sql("BEGIN")
            Base.metadata.create_all(connection)
        with (
            closing(SessionStore(tmp_path / "sessions.db")) as recordings,
            recording_files(tmp_path, recordings),
            Session(engine) as db,
        ):
            stores = BiometricStores(db, recordings)
            for subject in ("retention-owner", "retention-neighbour"):
                stores.record(subject)
                assert stores.counts(subject) == (1, 2)
            yield stores
    finally:
        engine.dispose()
