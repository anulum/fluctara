# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio store integration tests
"""Exercise project erasure and retained anti-replay custody through real SQL."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import Table, create_engine, select, text
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    DeleteStudioProject,
    ReviseStudioProject,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.deletion import delete_studio_project
from fluctara.studio.store import StudioConflict, StudioNotFound, StudioPolicyError, StudioStore


def test_delete_erases_content_and_old_requests_cannot_resurrect_after_restart(
    studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deletion replays safely while all earlier create and revise identities remain refused."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-delete-key")
    url = studio_database_url
    engine = create_engine(url)
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)
    create = CreateStudioProject(
        idempotency_key="create",
        content=StudioProjectContent(
            title="Private title",
            settings=StudioSettings(generator="noise", parameters={"duration_s": 1}),
        ),
    )
    with Session(engine) as db:
        store = StudioStore(db)
        first = store.create("owner", create)
        revise = ReviseStudioProject(
            **create.model_dump(exclude={"idempotency_key"}),
            idempotency_key="revise",
            expected_revision=1,
        )
        store.revise("owner", first.project_id, revise)
        stale = DeleteStudioProject(idempotency_key="delete", expected_revision=1)
        with pytest.raises(StudioConflict):
            delete_studio_project(db, "owner", first.project_id, stale)
        operation = DeleteStudioProject(idempotency_key="delete", expected_revision=2)
        with pytest.raises(StudioNotFound):
            delete_studio_project(db, "foreign", first.project_id, operation)
        with pytest.raises(StudioPolicyError):
            delete_studio_project(db, "owner", first.project_id, operation, writes_enabled=False)
        deleted = delete_studio_project(db, "owner", first.project_id, operation)
        assert delete_studio_project(db, "owner", first.project_id, operation) == deleted
        with pytest.raises(StudioConflict):
            delete_studio_project(db, "owner", first.project_id, stale)
        replays: tuple[Callable[[], object], ...] = (
            lambda: store.create("owner", create),
            lambda: store.revise("owner", first.project_id, revise),
            lambda: store.get("owner", first.project_id, revision=1),
        )
        for replay in replays:
            with pytest.raises(StudioNotFound):
                replay()
        assert store.list("owner") == ()
        rows = db.scalars(select(StudioRevisionRecord)).all()
        assert len(rows) == 2
        assert all(
            row.content_ciphertext == ""
            and row.content_sha256 == "0" * 64
            and row.request_sha256 == "0" * 64
            for row in rows
        )
    engine.dispose()
    engine = create_engine(url)
    with Session(engine) as db:
        assert delete_studio_project(db, "owner", first.project_id, operation) == deleted
        with pytest.raises(StudioNotFound):
            StudioStore(db).create("owner", create)
    engine.dispose()


def test_erasure_failure_rolls_back_tombstone(
    studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An actual database write refusal cannot hide a project whose content was not erased."""
    from sqlalchemy.exc import IntegrityError

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-delete-key")
    engine = create_engine(studio_database_url)
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)
    with Session(engine) as db:
        store = StudioStore(db)
        first = store.create(
            "owner",
            CreateStudioProject(
                idempotency_key="one",
                content=StudioProjectContent(
                    title="Retained",
                    settings=StudioSettings(generator="noise", parameters={"duration_s": 1}),
                ),
            ),
        )
        if engine.dialect.name == "sqlite":
            db.execute(
                text(
                    "CREATE TRIGGER refuse_erasure BEFORE UPDATE ON studio_revisions "
                    "BEGIN SELECT RAISE(ABORT, 'erasure refusal'); END"
                )
            )
        else:
            db.execute(
                text(
                    "CREATE FUNCTION refuse_erasure() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN RAISE EXCEPTION 'erasure refusal' USING ERRCODE = '23514'; END $$"
                )
            )
            db.execute(
                text(
                    "CREATE TRIGGER refuse_erasure BEFORE UPDATE ON studio_revisions "
                    "FOR EACH ROW EXECUTE FUNCTION refuse_erasure()"
                )
            )
        db.commit()
        with pytest.raises(IntegrityError):
            delete_studio_project(
                db,
                "owner",
                first.project_id,
                DeleteStudioProject(idempotency_key="delete", expected_revision=1),
            )
        assert store.get("owner", first.project_id) == first
    engine.dispose()


@pytest.mark.parametrize("second_operation", ["delete", "revise"])
def test_deletion_races_preserve_one_committed_outcome(
    second_operation: str, studio_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Independent SQL sessions serialize erasure and revision CAS without resurrecting content."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-delete-key")
    engine = create_engine(
        studio_database_url,
        connect_args={"timeout": 10} if studio_database_url.startswith("sqlite:") else {},
    )
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)
    initial = CreateStudioProject(
        idempotency_key="first",
        content=StudioProjectContent(
            title="Private",
            settings=StudioSettings(generator="noise", parameters={"duration_s": 1}),
        ),
    )
    with Session(engine) as db:
        first = StudioStore(db).create("owner", initial)
    barrier = Barrier(2)

    def write(operation: str) -> str:
        """Race deletion or revision from an independently observed project head."""
        with Session(engine) as db:
            assert StudioStore(db).get("owner", first.project_id).revision == 1
            barrier.wait(timeout=10)
            try:
                if operation == "delete":
                    delete_studio_project(
                        db,
                        "owner",
                        first.project_id,
                        DeleteStudioProject(idempotency_key="delete", expected_revision=1),
                    )
                else:
                    StudioStore(db).revise(
                        "owner",
                        first.project_id,
                        ReviseStudioProject(
                            **initial.model_dump(exclude={"idempotency_key"}),
                            idempotency_key="revise",
                            expected_revision=1,
                        ),
                    )
                return operation
            except (StudioConflict, StudioNotFound):
                return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["delete", second_operation]))
    with Session(engine) as db:
        if second_operation == "delete":
            assert results == ["delete", "delete"]
        else:
            assert results.count("refused") == 1
        if "delete" in results:
            assert StudioStore(db).list("owner") == ()
            assert all(
                not value for value in db.scalars(select(StudioRevisionRecord.content_ciphertext))
            )
        else:
            assert StudioStore(db).get("owner", first.project_id).revision == 2
    engine.dispose()
