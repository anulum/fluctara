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
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from fluctara.contracts.calibration_passport import IafComponent, IafProvenance
from fluctara.db.models import GenericStore
from fluctara.personalization.calibration_passport import CalibrationPassportService
from fluctara.privacy.adapters import BiometricForgetterRightsAdapter
from fluctara.privacy.consent_cleanup import CleanupFailed
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from tests.biometric_storage import BiometricStores
from tests.biometric_storage import biometric_stores as biometric_stores


def test_a_failing_forgetter_rolls_the_shared_session_back(
    biometric_stores: BiometricStores,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Refuse a passport revision, then verify rollback, independent removal and retry."""
    owner = "retention-owner"
    db = biometric_stores.db
    passports = CalibrationPassportService(db)
    measured = IafComponent(
        iaf_hz=10.2, provenance=IafProvenance.MEASURED_EEG, measured_at=datetime.now(UTC)
    )
    passports.record_measured(owner, iaf=measured)
    db.execute(
        text(
            "CREATE TRIGGER preserve_passport BEFORE UPDATE ON generic_store "
            "WHEN OLD.engine='calibration_passports' "
            "BEGIN SELECT RAISE(ABORT, 'private write failure'); END"
        )
    )
    db.commit()
    adapter = BiometricForgetterRightsAdapter(db)
    operation = RightsOperation.ERASURE
    pending = select(func.count()).select_from(GenericStore).where(GenericStore.engine == "job")
    db.add(GenericStore(engine="job", entity_type="t", entity_id="pending", data_json="{}"))
    db.flush()
    assert db.scalar(pending) == 1
    with pytest.raises(CleanupFailed, match="forget_measured_anchors") as failure:
        adapter.process(operation, owner, "job-1")
    assert not db.in_transaction()
    assert db.scalar(pending) == 0
    assert "private write failure" not in str(failure.value) + caplog.text
    assert owner not in str(failure.value) + caplog.text
    assert "forget_measured_anchors" in caplog.text
    unchanged = passports.current(owner)
    assert unchanged is not None and unchanged.components.iaf == measured
    assert biometric_stores.counts(owner) == (0, 0)
    assert biometric_stores.counts("retention-neighbour") == (1, 2)

    db.add(GenericStore(engine="job", entity_type="t", entity_id="after", data_json="{}"))
    db.execute(text("DROP TRIGGER preserve_passport"))
    db.commit()
    assert db.scalar(pending) == 1
    retry = adapter.process(operation, owner, "job-1")
    assert (retry.status, retry.record_count) == (ComponentStatus.COMPLETED, 1)
    cleared = passports.current(owner)
    assert cleared is not None and cleared.components.iaf is None
    assert adapter.process(operation, owner, "job-1").record_count == 0
    assert db.scalar(pending) == 1
    assert biometric_stores.counts("retention-neighbour") == (1, 2)


def test_erasure_reports_what_the_forgetters_removed(biometric_stores: BiometricStores) -> None:
    """Count one recording sample and two questionnaire answers exactly once."""
    adapter = BiometricForgetterRightsAdapter(biometric_stores.db)
    result = adapter.process(RightsOperation.ERASURE, "retention-owner", "job-2")
    assert (result.status, result.action_code, result.record_count) == (
        ComponentStatus.COMPLETED,
        "biometric.forgotten",
        3,
    )
    assert biometric_stores.counts("retention-owner") == (0, 0)
    assert biometric_stores.counts("retention-neighbour") == (1, 2)
    repeat = adapter.process(RightsOperation.ERASURE, "retention-owner", "job-2")
    assert (repeat.status, repeat.record_count) == (ComponentStatus.COMPLETED, 0)
    assert not biometric_stores.db.in_transaction()


def test_lost_connection_still_allows_independent_erasure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused DELETE and broken rollback cannot stop a later independent store."""
    from fluctara.db.sessions import RecordingSample, SessionStore
    from fluctara.privacy.consent_cleanup import run_cleanup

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
