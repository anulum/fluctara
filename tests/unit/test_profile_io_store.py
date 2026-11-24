# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable Profile Store Tests
"""The stored portable profile: owner-scoped, merged under the lock, its baseline forgettable.

Runs :class:`PortableProfileStore` and :func:`forget_biometric_baseline` on a real SQLite
session; the HTTP contract is in ``tests/integration/test_profileio_routes.py``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.models import Base
from fluctara.platform.profile_io import ImportMode
from fluctara.platform.profile_io_store import PortableProfileStore, forget_biometric_baseline


@pytest.fixture
def db() -> Iterator[Session]:
    """A session on a fresh in-memory SQLite database."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session


def test_an_import_is_stored_per_account(db: Session) -> None:
    """Imports merge into the account's own stored profile and survive a new store."""
    store = PortableProfileStore(db)
    assert store.load("ada") == {}
    assert store.apply_import("ada", {"goals": ["a"]}, ImportMode.MERGE) == {"goals": ["a"]}
    assert store.apply_import("ada", {"identity": {"n": 1}}, ImportMode.MERGE) == {
        "goals": ["a"],
        "identity": {"n": 1},
    }
    assert store.load("bob") == {}
    assert PortableProfileStore(db).load("ada") == {"goals": ["a"], "identity": {"n": 1}}


def test_clear_removes_only_the_own_profile(db: Session) -> None:
    """Clear removes the account's own profile once and never another's."""
    store = PortableProfileStore(db)
    store.apply_import("ada", {"goals": ["a"]}, ImportMode.MERGE)
    assert store.clear("bob") is False
    assert store.clear("ada") is True
    assert store.clear("ada") is False
    assert store.load("ada") == {}


def test_the_baseline_forgetter_drops_only_that_section(db: Session) -> None:
    """The forgetter removes only ``biometric_baseline`` and says whether it did."""
    store = PortableProfileStore(db)
    assert forget_biometric_baseline("ada", db) == 0
    store.apply_import("ada", {"goals": ["a"]}, ImportMode.MERGE)
    assert forget_biometric_baseline("ada", db) == 0
    assert store.load("ada") == {"goals": ["a"]}
    store.apply_import("ada", {"biometric_baseline": {"hrv_rmssd": 42}}, ImportMode.MERGE)
    assert forget_biometric_baseline("ada", db) == 1
    assert store.load("ada") == {"goals": ["a"]}
