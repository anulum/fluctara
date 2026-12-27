# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio store integration tests
"""Exercise encrypted Studio custody and concurrent saves through real SQL sessions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier, Event, Lock, get_ident

import pytest
from sqlalchemy import create_engine, event, select, text, update
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    ReviseStudioProject,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import PHISealCorruption
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.store import (
    StudioConflict,
    StudioNotFound,
    StudioPolicyError,
    StudioRevision,
    StudioStore,
)


def request(key: str, title: str = "Private sleep programme") -> CreateStudioProject:
    """Create a valid public request with deliberately private content."""
    return CreateStudioProject(
        idempotency_key=key,
        content=StudioProjectContent(
            title=title, settings=StudioSettings(generator="noise", parameters={"duration_s": 2})
        ),
    )


def test_encrypted_restart_readback_and_idempotent_revisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stored ciphertext survives restart; a repeated request cannot append another revision."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    url = sqlite_url_for_path(tmp_path / "store.db")
    engine = create_engine(url)
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        store = StudioStore(db)
        first = store.create("owner", request("one"))
        assert store.create("owner", request("one")) == first
        with pytest.raises(StudioConflict):
            store.create("owner", request("one", "Different"))
        revised = ReviseStudioProject(**request("two", "Changed").model_dump(), expected_revision=1)
        second = store.revise("owner", first.project_id, revised)
        assert second.revision == 2
        assert store.revise("owner", first.project_id, revised) == second
        with pytest.raises(StudioConflict):
            store.revise(
                "owner",
                first.project_id,
                ReviseStudioProject(**request("stale").model_dump(), expected_revision=1),
            )
        with pytest.raises(StudioNotFound):
            store.get("foreign", first.project_id)
        assert store.list("foreign") == ()
        assert store.get("owner", first.project_id, revision=1) == first
        ciphertext = db.scalar(select(StudioRevisionRecord.content_ciphertext).limit(1))
        assert ciphertext and ciphertext.startswith("phi1:") and "Private sleep" not in ciphertext
    engine.dispose()
    engine = create_engine(url)
    with Session(engine) as db:
        assert StudioStore(db).get("owner", first.project_id) == second
        assert len(StudioStore(db).list("owner")) == 1
        disabled = StudioStore(db, writes_enabled=False)
        assert disabled.get("owner", first.project_id) == second
        with pytest.raises(StudioPolicyError):
            disabled.create("owner", request("disabled"))
    engine.dispose()


def test_delayed_identical_revision_replays_the_committed_competing_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real stale compare-and-swap replays an identical intent committed during its SQL wait."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-delayed-replay")
    engine = create_engine(sqlite_url_for_path(tmp_path / "delayed-replay.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        first = StudioStore(db).create("owner", request("initial"))
    intent = ReviseStudioProject(**request("shared-revision").model_dump(), expected_revision=1)
    update_reached = Event()
    competitor_committed = Event()
    delayed_thread: set[int] = set()

    def before_sql(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        """Let another actual transaction commit after the delayed writer's absent replay read."""
        if get_ident() in delayed_thread and statement.startswith("UPDATE studio_projects"):
            update_reached.set()
            assert competitor_committed.wait(timeout=120)

    def delayed_save() -> StudioRevision:
        """Submit the same validated intent through a separately owned SQL session."""
        delayed_thread.add(get_ident())
        with Session(engine) as db:
            return StudioStore(db).revise("owner", first.project_id, intent)

    event.listen(engine, "before_cursor_execute", before_sql)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(delayed_save)
            try:
                assert update_reached.wait(timeout=120)
                with Session(engine) as db:
                    winner = StudioStore(db).revise("owner", first.project_id, intent)
            finally:
                competitor_committed.set()
            assert delayed.result(timeout=120) == winner
        with Session(engine) as db:
            assert StudioStore(db).get("owner", first.project_id) == winner
            assert StudioStore(db).get("owner", first.project_id, revision=1) == first
            assert len(db.scalars(select(StudioRevisionRecord)).all()) == 2
    finally:
        event.remove(engine, "before_cursor_execute", before_sql)
        engine.dispose()


def test_creation_cursor_retains_ties_and_refuses_missing_or_foreign_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual tied creation rows paginate once within the owner namespace."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-tied-cursor")
    engine = create_engine(sqlite_url_for_path(tmp_path / "tied-cursor.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    try:
        with Session(engine) as db:
            store = StudioStore(db)
            owned = [store.create("owner", request(f"root-{index}")) for index in range(4)]
            foreign = store.create("foreign", request("foreign-root"))
            db.execute(
                update(StudioProjectRecord).values(created_at=datetime(2026, 1, 1, tzinfo=UTC))
            )
            db.commit()
            first = store.list("owner", limit=2)
            last = store.list("owner", before=first[-1].project_id)
            assert [row.project_id for row in first + last] == sorted(
                (row.project_id for row in owned), reverse=True
            )
            assert store.list("owner", before=last[-1].project_id) == ()
            for missing in (foreign.project_id, "studio-" + "0" * 32):
                with pytest.raises(StudioNotFound, match="pagination cursor"):
                    store.list("owner", before=missing)
    finally:
        engine.dispose()


def test_native_revision_refusal_replays_an_identical_retry_after_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real SQL refusal cannot hide an identical retry committed before recovery readback."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-refusal-retry")
    engine = create_engine(sqlite_url_for_path(tmp_path / "refusal-retry.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        first = StudioStore(db).create("owner", request("initial"))
        db.execute(
            text(
                "CREATE TRIGGER refuse_shared_revision BEFORE INSERT ON studio_revisions "
                "WHEN NEW.idempotency_key = 'shared-retry' "
                "BEGIN SELECT RAISE(ABORT, 'owned revision refusal'); END"
            )
        )
        db.commit()
    intent = ReviseStudioProject(**request("shared-retry").model_dump(), expected_revision=1)
    recovery_reached = Event()
    retry_committed = Event()
    refused_thread: set[int] = set()
    replay_reads: list[str] = []
    refusals: list[str] = []

    def before_sql(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        """Pause only the refused transaction's ordinary replay read after its rollback."""
        if (
            get_ident() in refused_thread
            and statement.startswith("SELECT")
            and "studio_revisions.idempotency_key =" in statement
        ):
            replay_reads.append(statement)
            if len(replay_reads) == 2:
                recovery_reached.set()
                assert retry_committed.wait(timeout=120)

    def retain_refusal(context: ExceptionContext) -> None:
        """Retain the actual SQL error to distinguish successful recovery from a missing refusal."""
        if get_ident() in refused_thread:
            refusals.append(str(context.original_exception))

    def refused_save() -> StudioRevision:
        """Attempt the original intent through the native transaction and recovery boundary."""
        refused_thread.add(get_ident())
        with Session(engine) as db:
            return StudioStore(db).revise("owner", first.project_id, intent)

    event.listen(engine, "before_cursor_execute", before_sql)
    event.listen(engine, "handle_error", retain_refusal)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            refused = pool.submit(refused_save)
            try:
                assert recovery_reached.wait(timeout=120)
                with Session(engine) as db:
                    db.execute(text("DROP TRIGGER refuse_shared_revision"))
                    db.commit()
                    winner = StudioStore(db).revise("owner", first.project_id, intent)
            finally:
                retry_committed.set()
            assert refused.result(timeout=120) == winner
        assert refusals == ["owned revision refusal"]
        with Session(engine) as db:
            assert StudioStore(db).get("owner", first.project_id) == winner
            assert StudioStore(db).get("owner", first.project_id, revision=1) == first
            assert len(db.scalars(select(StudioRevisionRecord)).all()) == 2
    finally:
        event.remove(engine, "before_cursor_execute", before_sql)
        event.remove(engine, "handle_error", retain_refusal)
        engine.dispose()


def test_two_independent_sessions_cannot_overwrite_same_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database compare-and-swap admits one writer and leaves the original revision intact."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "race.db"), connect_args={"timeout": 10})
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        first = StudioStore(db).create("owner", request("initial"))
    barrier = Barrier(2)

    def save(key: str) -> str:
        """Race a distinct revision intent after both sessions observe the same head."""
        with Session(engine) as db:
            store = StudioStore(db)
            assert store.get("owner", first.project_id).revision == 1
            barrier.wait(timeout=120)
            try:
                store.revise(
                    "owner",
                    first.project_id,
                    ReviseStudioProject(**request(key, key).model_dump(), expected_revision=1),
                )
                return "saved"
            except StudioConflict:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ["tab-a", "tab-b"])) == ["conflict", "saved"]
    with Session(engine) as db:
        assert StudioStore(db).get("owner", first.project_id).revision == 2
        assert StudioStore(db).get("owner", first.project_id, revision=1) == first
        assert len(db.scalars(select(StudioRevisionRecord)).all()) == 2
    engine.dispose()


def test_failed_insert_rolls_back_head_and_tampered_custody_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual database refusal cannot advance a head; encrypted content cannot move owners."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "refusal.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        store = StudioStore(db)
        first = store.create("owner", request("initial"))
        with pytest.raises(StudioNotFound):
            store.get("owner", first.project_id, revision=99)
        with pytest.raises(ValueError):
            store.list("owner", limit=101)
        db.execute(
            text(
                "CREATE TRIGGER refuse_revision BEFORE INSERT ON studio_revisions "
                "BEGIN SELECT RAISE(ABORT, 'storage refusal'); END"
            )
        )
        db.commit()
        with pytest.raises(IntegrityError):
            store.create("owner", request("refused-create"))
        with pytest.raises(IntegrityError):
            store.revise(
                "owner",
                first.project_id,
                ReviseStudioProject(**request("refused-revise").model_dump(), expected_revision=1),
            )
        assert store.get("owner", first.project_id) == first
        assert len(db.scalars(select(StudioProjectRecord)).all()) == 1
        db.execute(text("DROP TRIGGER refuse_revision"))
        db.execute(update(StudioRevisionRecord).values(content_sha256="c" * 64))
        db.commit()
        with pytest.raises(PHISealCorruption, match="custody"):
            store.get("owner", first.project_id)
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
        with pytest.raises(StudioPolicyError):
            store.create("owner", request("unencrypted"))
    engine.dispose()


def test_reordered_json_keys_replay_and_foreign_revision_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON object ordering cannot duplicate an operation or bypass the owner namespace."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    engine = create_engine(sqlite_url_for_path(tmp_path / "order.db"))
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        store = StudioStore(db)
        one = request("key")
        assert isinstance(one.content, StudioProjectContent)
        one.content.settings.parameters.update({"sample_rate": 48000})
        first = store.create("owner", one)
        two = request("key")
        assert isinstance(two.content, StudioProjectContent)
        two.content.settings.parameters.clear()
        two.content.settings.parameters.update({"sample_rate": 48000, "duration_s": 2})
        assert store.create("owner", two) == first
        with pytest.raises(StudioNotFound):
            store.revise(
                "foreign",
                first.project_id,
                ReviseStudioProject(**request("foreign").model_dump(), expected_revision=1),
            )
    engine.dispose()


@pytest.mark.parametrize("operation", ["create", "revise"])
def test_simultaneous_identical_requests_return_one_committed_revision(
    operation: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pause actual SQL reads so both writers observe the same absent replay record."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "duplicate.db"), connect_args={"timeout": 10}
    )
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        initial = StudioStore(db).create("owner", request("initial"))
    barrier = Barrier(2)
    seen: set[int] = set()
    guard = Lock()

    def after_sql(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        """Synchronize each writer after its first persisted replay-key lookup."""
        if statement.startswith("SELECT") and "studio_revisions.idempotency_key =" in statement:
            with guard:
                wait = get_ident() not in seen
                seen.add(get_ident())
            if wait:
                barrier.wait(timeout=120)

    event.listen(engine, "after_cursor_execute", after_sql)

    def save(_: int) -> tuple[str, int]:
        """Submit the shared intent through an independent database session."""
        with Session(engine) as db:
            store = StudioStore(db)
            if operation == "create":
                result = store.create("owner", request("simultaneous"))
            else:
                result = store.revise(
                    "owner",
                    initial.project_id,
                    ReviseStudioProject(
                        **request("simultaneous").model_dump(), expected_revision=1
                    ),
                )
            return result.project_id, result.revision

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, [0, 1]))
    event.remove(engine, "after_cursor_execute", after_sql)
    assert results[0] == results[1]
    with Session(engine) as db:
        assert len(db.scalars(select(StudioRevisionRecord)).all()) == 2
    engine.dispose()
