# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio store integration tests
"""Exercise encrypted Studio custody and concurrent saves through real SQL sessions."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock, get_ident

import pytest
from sqlalchemy import create_engine, event, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    ReviseStudioProject,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.db.field_seal import PHISealCorruption
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.store import StudioConflict, StudioNotFound, StudioPolicyError, StudioStore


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
    url = f"sqlite:///{tmp_path / 'store.db'}"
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


def test_two_independent_sessions_cannot_overwrite_same_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database compare-and-swap admits one writer and leaves the original revision intact."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-test-key")
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 10})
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
            barrier.wait(timeout=10)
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
    engine = create_engine(f"sqlite:///{tmp_path / 'refusal.db'}")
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
    engine = create_engine(f"sqlite:///{tmp_path / 'order.db'}")
    StudioProjectRecord.metadata.tables[StudioProjectRecord.__tablename__].create(engine)
    StudioRevisionRecord.metadata.tables[StudioRevisionRecord.__tablename__].create(engine)
    with Session(engine) as db:
        store = StudioStore(db)
        one = request("key")
        one.content.settings.parameters.update({"sample_rate": 48000})
        first = store.create("owner", one)
        two = request("key")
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
    engine = create_engine(f"sqlite:///{tmp_path / 'duplicate.db'}", connect_args={"timeout": 10})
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
                barrier.wait(timeout=10)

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
