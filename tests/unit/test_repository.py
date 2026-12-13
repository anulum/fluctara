# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Repository

"""Exercise repository transactions and pages against real SQLite tables."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from shutil import copyfile
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, User
from fluctara.db.repository import BaseRepository


class UserRepository(BaseRepository[User]):
    """Store user rows using the public generic repository."""

    model_class = User


@pytest.fixture(scope="module")
def schema(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the full database once and copy its empty tables for each transaction test."""
    path = tmp_path_factory.mktemp("schema") / "empty.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    return path


@pytest.fixture
def db(tmp_path: Path, schema: Path) -> Iterator[Session]:
    """Give each test a private database that independent sessions can read."""
    path = copyfile(schema, tmp_path / "repository.sqlite")
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> Any:
        """Enforce referential integrity on each connection."""
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session
    engine.dispose()


def test_create_and_get(db: Session) -> None:
    """Retrieve a newly generated identity."""
    repo = UserRepository(db)
    user = User(email="r@test.com", display_name="R", password_hash="h")
    created = repo.create(user)
    assert created.id is not None
    found = repo.get(created.id)
    assert found is not None
    assert found.email == "r@test.com"


def test_list_all(db: Session) -> None:
    """List every user on the default page."""
    repo = UserRepository(db)
    repo.create(User(email="a@t.com", display_name="A", password_hash="h"))
    repo.create(User(email="b@t.com", display_name="B", password_hash="h"))
    users = repo.list_all()
    assert len(users) == 2


def test_delete(db: Session) -> None:
    """Remove a user by primary key."""
    repo = UserRepository(db)
    user = repo.create(User(email="d@t.com", display_name="D", password_hash="h"))
    assert repo.delete(user.id) is True
    assert repo.get(user.id) is None


def test_update_persists_changes(db: Session) -> None:
    """Verify changes from an independent transaction."""
    repo = UserRepository(db)
    user = repo.create(User(email="update@t.com", display_name="Before", password_hash="h"))

    user.display_name = "After"
    updated = repo.update(user)

    assert updated is user
    found = repo.get(user.id)
    assert found is not None
    assert found.display_name == "After"
    with Session(db.get_bind()) as reader:
        stored = UserRepository(reader).get(user.id)
        assert stored is not None and stored.display_name == "After"


def test_failed_commit_rolls_back_and_keeps_session_usable(db: Session) -> None:
    """Recover the session after a uniqueness violation."""
    repo = UserRepository(db)
    repo.create(User(email="dup@t.com", display_name="First", password_hash="h"))
    # A duplicate email violates the unique constraint → IntegrityError on commit.
    with pytest.raises(IntegrityError):
        repo.create(User(email="dup@t.com", display_name="Second", password_hash="h"))
    # Without the rollback the session would be poisoned; a fresh create must work.
    later = repo.create(User(email="fresh@t.com", display_name="Third", password_hash="h"))
    assert repo.get(later.id) is not None


def test_delete_nonexistent(db: Session) -> None:
    """Report an absent row without deleting anything."""
    repo = UserRepository(db)
    assert repo.delete("nope") is False


def test_list_with_limit(db: Session) -> None:
    """Apply a smaller page size."""
    repo = UserRepository(db)
    for i in range(5):
        repo.create(User(email=f"u{i}@t.com", display_name=f"U{i}", password_hash="h"))
    assert len(repo.list_all(limit=3)) == 3


@pytest.mark.parametrize("operation", ["create", "update"])
def test_detached_write_cannot_commit_pending_changes(db: Session, operation: str) -> None:
    """Reject detached rows before committing other changes in the session."""
    repo = UserRepository(db)
    user = repo.create(User(email="old@example.org", display_name="Old", password_hash="h"))
    db.expunge(user)
    user.display_name = "Changed"
    pending = User(email="new@example.org", display_name="New", password_hash="h")
    db.add(pending)
    write = repo.create if operation == "create" else repo.update
    with pytest.raises(ValueError):
        write(user)
    assert pending in db.new
    with Session(db.get_bind()) as reader:
        assert [u.display_name for u in UserRepository(reader).list_all()] == ["Old"]


def test_update_cannot_commit_scheduled_deletion(db: Session) -> None:
    """Leave a queued delete for its caller to commit or cancel."""
    repo = UserRepository(db)
    user = repo.create(User(email="keep@example.org", display_name="Keep", password_hash="h"))
    db.delete(user)
    with pytest.raises(ValueError):
        repo.update(user)
    db.rollback()
    with Session(db.get_bind()) as reader:
        assert UserRepository(reader).get(user.id) is not None


def test_update_rejects_foreign_session(db: Session) -> None:
    """An object loaded elsewhere cannot be refreshed by the writer."""
    user = UserRepository(db).create(
        User(email="owner@example.org", display_name="A", password_hash="h")
    )
    with Session(db.get_bind()) as other, pytest.raises(ValueError):
        UserRepository(other).update(user)


def test_create_accepts_local_pending_row(db: Session) -> None:
    """An explicitly staged insert remains valid in its own session."""
    user = User(email="pending@example.org", display_name="Staged", password_hash="h")
    db.add(user)
    repo = UserRepository(db)
    with pytest.raises(ValueError):
        repo.update(user)
    assert repo.create(user) is user
    with pytest.raises(ValueError):
        repo.create(user)


def test_delete_recovers_from_autoflush_error(db: Session) -> None:
    """A failed lookup during deletion must leave the transaction reusable."""
    repo = UserRepository(db)
    first = repo.create(User(email="same@example.org", display_name="First", password_hash="h"))
    db.add(User(email=first.email, display_name="Duplicate", password_hash="h"))
    with pytest.raises(IntegrityError):
        repo.delete("absent")
    assert repo.get(first.id) is first


@pytest.mark.parametrize(
    ("limit", "offset"), [(-1, 0), (0, 0), (201, 0), (True, 0), (1, -1), (1, False), (1, 2**63)]
)
def test_invalid_page(db: Session, limit: int, offset: int) -> None:
    """Reject unbounded or ambiguous pages before automatic flush."""
    pending = User(email="pending@example.org", display_name="Pending", password_hash="h")
    db.add(pending)
    with pytest.raises(ValueError):
        UserRepository(db).list_all(limit, offset)
    assert pending in db.new


def test_adjacent_pages(db: Session) -> None:
    """Page by descending primary key independent of insertion order."""
    repo = UserRepository(db)
    for key in ("a", "d", "c", "b"):
        repo.create(User(id=key, email=f"{key}@example.org", display_name=key, password_hash="h"))
    assert [row.id for row in repo.list_all(2)] == ["d", "c"]
    assert [row.id for row in repo.list_all(200, 2)] == ["b", "a"]
    assert repo.list_all(1, 2**63 - 1) == []
