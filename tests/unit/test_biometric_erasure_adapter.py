# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric Erasure Adapter Tests
"""``CMP-BIOMETRIC`` leaves the job's shared session usable when a forgetter fails.

The erasure adapter runs every declared forgetter on the session the job's later components
use. A forgetter that raises must not leave that session in a failed transaction; the adapter
rolls it back and lets the error reach the coordinator, which records a retryable failure.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.models import Base, GenericStore
from fluctara.privacy import biometric_retention
from fluctara.privacy.adapters import BiometricForgetterRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation


def failing_forgetter(user_id: str, db: Session) -> int:
    """A declared forgetter that fails after the session already holds an unsaved row."""
    del user_id, db
    raise RuntimeError("store unavailable")


def counting_forgetter(user_id: str, db: Session) -> int:
    """A declared forgetter that removes one reading."""
    del user_id, db
    return 1


def counting_forgetter_two(user_id: str, db: Session) -> int:
    """A declared forgetter that removes two readings."""
    del user_id, db
    return 2


@pytest.fixture
def db() -> Iterator[Session]:
    """A session on a fresh in-memory SQLite database."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def test_a_failing_forgetter_rolls_the_shared_session_back(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error reaches the caller, the unsaved row is gone and the session still works."""
    monkeypatch.setattr(
        biometric_retention,
        "BIOMETRIC_FORGETTERS",
        ("tests.unit.test_biometric_erasure_adapter:failing_forgetter",),
    )
    db.add(GenericStore(engine="e", entity_type="t", entity_id="pending", data_json="{}"))
    with pytest.raises(RuntimeError, match="failing_forgetter"):
        BiometricForgetterRightsAdapter(db).process(RightsOperation.ERASURE, "ada", "job-1")
    assert db.scalar(select(func.count()).select_from(GenericStore)) == 0
    db.add(GenericStore(engine="e", entity_type="t", entity_id="after", data_json="{}"))
    db.commit()
    assert db.scalar(select(func.count()).select_from(GenericStore)) == 1


def test_erasure_reports_what_the_forgetters_removed(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forgetters removing one and two readings report three removed."""
    monkeypatch.setattr(
        biometric_retention,
        "BIOMETRIC_FORGETTERS",
        (
            "tests.unit.test_biometric_erasure_adapter:counting_forgetter",
            "tests.unit.test_biometric_erasure_adapter:counting_forgetter_two",
        ),
    )
    result = BiometricForgetterRightsAdapter(db).process(RightsOperation.ERASURE, "ada", "job-2")
    assert (result.status, result.action_code, result.record_count) == (
        ComponentStatus.COMPLETED,
        "biometric.forgotten",
        3,
    )


def test_lost_connection_still_allows_independent_erasure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused DELETE and broken rollback cannot stop a later independent store."""
    from fluctara.db.sessions import RecordingSample, SessionStore
    from fluctara.privacy.consent_cleanup import CleanupFailed, run_cleanup

    engine = create_engine(f"sqlite:///{tmp_path / 'shared.db'}")
    owner = "private-owner"
    try:
        with (
            Session(engine) as db,
            closing(SessionStore(tmp_path / "first.db")) as first,
            closing(SessionStore(tmp_path / "second.db")) as second,
        ):
            a = first.create(user_id=owner).id
            b = second.create(user_id=owner).id
            first.add_recording_batch(a, [RecordingSample(t_s=1, heart_rate=63)])
            second.add_recording_batch(b, [RecordingSample(t_s=1, heart_rate=64)])
            with closing(sqlite3.connect(tmp_path / "first.db")) as blocker:
                blocker.execute(
                    "CREATE TRIGGER refuse BEFORE DELETE ON session_recordings "
                    "BEGIN SELECT RAISE(ABORT,'private cause'); END"
                )
            raw = db.connection().connection.driver_connection
            assert isinstance(raw, sqlite3.Connection)
            raw.close()
            with pytest.raises(CleanupFailed, match="first") as error:
                run_cleanup(
                    [
                        ("first", lambda: first.forget_recordings(owner)),
                        ("second", lambda: second.forget_recordings(owner)),
                    ],
                    db,
                )
            assert first.recording_sample_count(a) == 1
            assert second.recording_sample_count(b) == 0
            assert "rollback failed for first (ProgrammingError)" in caplog.text
            assert "private cause" not in caplog.text + str(error.value)
            assert owner not in caplog.text + str(error.value)
    finally:
        engine.dispose()
