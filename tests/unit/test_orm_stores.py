# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM-backed store tests

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base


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


# --- ORM User Store ---


def test_orm_create_user(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    user = store.create_user("a@test.com", "Alice", "pass123")
    assert user.id is not None
    assert user.email == "a@test.com"


def test_orm_get_user(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    created = store.create_user("b@test.com", "Bob", "pass")
    found = store.get_user(created.id)
    assert found is not None
    assert found.email == "b@test.com"


def test_orm_get_by_email(db: Session) -> None:
    """Email lookup resolves the created account, including its exact identity and name."""
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    created = store.create_user("c@test.com", "Carol", "pass")
    found = store.get_by_email("c@test.com")
    assert found is not None
    assert found.id == created.id
    assert found.email == "c@test.com"
    assert found.display_name == "Carol"


def test_orm_verify_password(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    store.create_user("d@test.com", "Dave", "secret")
    assert store.verify_password("d@test.com", "secret") is not None
    assert store.verify_password("d@test.com", "wrong") is None


def test_orm_delete_user(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    user = store.create_user("e@test.com", "Eve", "pass")
    assert store.delete_user(user.id) is True
    assert store.get_user(user.id) is None


def test_orm_list_users(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    store.create_user("f@test.com", "F", "p")
    store.create_user("g@test.com", "G", "p")
    assert len(store.list_users()) == 2


def test_orm_duplicate_email(db: Session) -> None:
    from fluctara.platform.orm_store import ORMUserStore

    store = ORMUserStore(db)
    store.create_user("dup@test.com", "A", "p")
    with pytest.raises(ValueError, match="already exists"):
        store.create_user("dup@test.com", "B", "p")


# --- ORM Privacy Store ---


def test_orm_privacy_consent(db: Session) -> None:
    from fluctara.db.models import User as UserORM
    from fluctara.privacy.orm_store import ORMPrivacyStore

    user = UserORM(email="p@test.com", display_name="P", password_hash="h")
    db.add(user)
    db.commit()

    eng = ORMPrivacyStore(db)
    status = eng.record_consent(user.id, "data_processing", True, "I agree")
    assert status.granted is True
    assert status.consent_hash is not None


def test_orm_privacy_check(db: Session) -> None:
    from fluctara.db.models import User as UserORM
    from fluctara.privacy.orm_store import ORMPrivacyStore

    user = UserORM(email="q@test.com", display_name="Q", password_hash="h")
    db.add(user)
    db.commit()

    eng = ORMPrivacyStore(db)
    eng.record_consent(user.id, "marketing", True)
    assert eng.check_consent(user.id, "marketing") is True
    assert eng.check_consent(user.id, "research") is False


def test_orm_privacy_withdraw(db: Session) -> None:
    from fluctara.db.models import User as UserORM
    from fluctara.privacy.orm_store import ORMPrivacyStore

    user = UserORM(email="r@test.com", display_name="R", password_hash="h")
    db.add(user)
    db.commit()

    eng = ORMPrivacyStore(db)
    eng.record_consent(user.id, "marketing", True)
    assert eng.withdraw_consent(user.id, "marketing") is True
    assert eng.check_consent(user.id, "marketing") is False


def test_orm_privacy_audit_log(db: Session) -> None:
    from fluctara.db.models import User as UserORM
    from fluctara.privacy.orm_store import ORMPrivacyStore

    user = UserORM(email="s@test.com", display_name="S", password_hash="h")
    db.add(user)
    db.commit()

    eng = ORMPrivacyStore(db)
    eng.record_consent(user.id, "data_processing", True)
    eng.export_user_data(user.id)
    log = eng.get_audit_log(user.id)
    assert len(log) >= 2


def test_orm_privacy_delete_data(db: Session) -> None:
    from fluctara.db.models import User as UserORM
    from fluctara.privacy.orm_store import ORMPrivacyStore

    user = UserORM(email="t@test.com", display_name="T", password_hash="h")
    db.add(user)
    db.commit()

    eng = ORMPrivacyStore(db)
    eng.record_consent(user.id, "a", True)
    eng.record_consent(user.id, "b", True)
    result = eng.delete_user_data(user.id)
    assert result["consents"] == 2


def test_orm_privacy_anonymize(db: Session) -> None:
    from fluctara.privacy.orm_store import ORMPrivacyStore
    from fluctara.privacy.suite import AnonymizationLevel

    eng = ORMPrivacyStore(db)
    record = {"email": "test@x.com", "score": 85}
    anon = eng.anonymize_record(record, AnonymizationLevel.PSEUDONYMIZED)
    assert anon["email"] != "test@x.com"
    assert anon["score"] == 85
