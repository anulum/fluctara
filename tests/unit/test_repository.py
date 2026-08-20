# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Repository

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, User
from fluctara.db.repository import BaseRepository


class UserRepository(BaseRepository[User]):
    model_class = User


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> Any:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


def test_create_and_get(db: Session) -> None:
    repo = UserRepository(db)
    user = User(email="r@test.com", display_name="R", password_hash="h")
    created = repo.create(user)
    assert created.id is not None
    found = repo.get(created.id)
    assert found is not None
    assert found.email == "r@test.com"


def test_list_all(db: Session) -> None:
    repo = UserRepository(db)
    repo.create(User(email="a@t.com", display_name="A", password_hash="h"))
    repo.create(User(email="b@t.com", display_name="B", password_hash="h"))
    users = repo.list_all()
    assert len(users) == 2


def test_delete(db: Session) -> None:
    repo = UserRepository(db)
    user = repo.create(User(email="d@t.com", display_name="D", password_hash="h"))
    assert repo.delete(user.id) is True
    assert repo.get(user.id) is None


def test_update_persists_changes(db: Session) -> None:
    repo = UserRepository(db)
    user = repo.create(User(email="update@t.com", display_name="Before", password_hash="h"))

    user.display_name = "After"
    updated = repo.update(user)

    assert updated is user
    found = repo.get(user.id)
    assert found is not None
    assert found.display_name == "After"


def test_failed_commit_rolls_back_and_keeps_session_usable(db: Session) -> None:
    from sqlalchemy.exc import IntegrityError

    repo = UserRepository(db)
    repo.create(User(email="dup@t.com", display_name="First", password_hash="h"))
    # A duplicate email violates the unique constraint → IntegrityError on commit.
    with pytest.raises(IntegrityError):
        repo.create(User(email="dup@t.com", display_name="Second", password_hash="h"))
    # Without the rollback the session would be poisoned; a fresh create must work.
    later = repo.create(User(email="fresh@t.com", display_name="Third", password_hash="h"))
    assert repo.get(later.id) is not None


def test_delete_nonexistent(db: Session) -> None:
    repo = UserRepository(db)
    assert repo.delete("nope") is False


def test_list_with_limit(db: Session) -> None:
    repo = UserRepository(db)
    for i in range(5):
        repo.create(User(email=f"u{i}@t.com", display_name=f"U{i}", password_hash="h"))
    assert len(repo.list_all(limit=3)) == 3
