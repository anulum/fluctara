# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved Studio project migration tests
"""Exercise Studio schema migrations and custody constraints against a real database."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Table, create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord


def test_studio_migration_retains_rows_on_refused_downgrade_and_reopens(
    studio_database_url: str,
) -> None:
    """Real migrations refuse empty and populated downgrade and preserve reopened revisions."""
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "src/fluctara/db/migrations"))
    url = studio_database_url
    config.attributes["fluctara_explicit_database_url"] = url
    command.upgrade(config, "c0d1e2f3a4b5")
    engine = create_engine(url)
    with pytest.raises(RuntimeError, match="Studio schema downgrade is disabled"):
        command.downgrade(config, "b0c1d2e3f4a5")
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.add(
            StudioProjectRecord(
                owner_id="owner",
                project_id="project",
                current_revision=1,
                created_at=now,
                updated_at=now,
            )
        )
        db.flush()
        # A separate migration connection must refuse while this insert is uncommitted.
        with pytest.raises(RuntimeError, match="Studio schema downgrade is disabled"):
            command.downgrade(config, "b0c1d2e3f4a5")
        db.commit()
    with pytest.raises(RuntimeError, match="Studio schema downgrade is disabled"):
        command.downgrade(config, "b0c1d2e3f4a5")
    with Session(engine) as db:
        db.add(
            StudioRevisionRecord(
                owner_id="owner",
                project_id="project",
                revision=1,
                idempotency_key="create",
                request_sha256="a" * 64,
                content_sha256="b" * 64,
                content_ciphertext="sealed-test-row",
                created_at=now,
            )
        )
        db.commit()
    engine.dispose()
    with pytest.raises(RuntimeError, match="Studio schema downgrade is disabled"):
        command.downgrade(config, "b0c1d2e3f4a5")
    engine = create_engine(url)
    with Session(engine) as db:
        row = db.get(StudioRevisionRecord, ("owner", "project", 1))
        assert row is not None and row.content_ciphertext == "sealed-test-row"
        assert db.get(StudioRevisionRecord, ("foreign", "project", 1)) is None
    assert "studio_projects" in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "c0d1e2f3a4b5"
    engine.dispose()
    command.upgrade(config, "c0d1e2f3a4b5")


def test_database_enforces_revision_owner_and_replay_uniqueness(tmp_path: Path) -> None:
    """Independent sessions cannot insert a foreign root or reuse an owner's replay key."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "constraints.db"))
    projects = StudioProjectRecord.__table__
    revisions = StudioRevisionRecord.__table__
    assert isinstance(projects, Table) and isinstance(revisions, Table)
    projects.create(engine)
    revisions.create(engine)
    now = datetime.now(UTC)
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(
            projects.insert(),
            {
                "owner_id": "owner",
                "project_id": "project",
                "current_revision": 1,
                "created_at": now,
                "updated_at": now,
            },
        )
    values = {
        "owner_id": "owner",
        "project_id": "project",
        "revision": 1,
        "idempotency_key": "same",
        "request_sha256": "a" * 64,
        "content_sha256": "b" * 64,
        "content_ciphertext": "sealed-test-row",
        "created_at": now,
    }
    with engine.begin() as connection:
        connection.execute(revisions.insert(), values)
    for changes in (
        {"owner_id": "foreign"},
        {"revision": 2},
        {"revision": 0, "idempotency_key": "new"},
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(revisions.insert(), {**values, **changes})
    with engine.connect() as connection:
        assert len(connection.execute(select(StudioRevisionRecord)).all()) == 1
    engine.dispose()
