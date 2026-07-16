# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Store Tests
"""Unit contract of ``UserPersonalizationStore`` on both storage backends.

Every test runs twice — once on the in-memory fallback (``db=None``) and once
on a real SQLite session — so the two backends cannot drift: merge semantics,
the identity-binding guard, the preference routing and the value-snapshot
contract behave identically wherever the store points.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.models import Base
from fluctara.personalization.profile_store import UserPersonalizationStore, default_profile

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(params=["memory", "db"])
def store(request: pytest.FixtureRequest) -> Iterator[UserPersonalizationStore]:
    if request.param == "memory":
        yield UserPersonalizationStore()
        return
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    db = _TestSession()
    try:
        yield UserPersonalizationStore(db=db)
    finally:
        db.close()


def test_default_profile_shape() -> None:
    assert default_profile("u1") == {
        "user_id": "u1",
        "intent": "relaxation",
        "experience_sessions": 0,
        "sound_sensitivity": 0.0,
    }


def test_load_profile_absent_is_none(store: UserPersonalizationStore) -> None:
    assert store.load_profile("u1") is None


def test_get_profile_serves_default_until_saved(store: UserPersonalizationStore) -> None:
    profile = store.get_profile("u1")
    assert profile == {**default_profile("u1"), "preferences": {}}


def test_update_profile_merges_and_returns_post_state(store: UserPersonalizationStore) -> None:
    first = store.update_profile("u1", {"intent": "focus"})
    assert first["intent"] == "focus"
    assert first["experience_sessions"] == 0  # default fields seeded

    second = store.update_profile("u1", {"experience_sessions": 12})
    assert second["intent"] == "focus"  # earlier field survives the merge
    assert second["experience_sessions"] == 12
    assert store.get_profile("u1") == second


def test_update_profile_drops_user_id_key(store: UserPersonalizationStore) -> None:
    updated = store.update_profile("u1", {"user_id": "mallory", "intent": "calm"})
    assert updated["user_id"] == "u1"
    assert store.load_profile("mallory") is None


def test_update_profile_routes_preferences(store: UserPersonalizationStore) -> None:
    updated = store.update_profile("u1", {"preferences": {"soundscape": "forest"}})
    assert updated["preferences"] == {"soundscape": "forest"}
    assert store.get_preferences("u1") == {"soundscape": "forest"}
    # The profile entity itself never duplicates the mapping.
    stored = store.load_profile("u1")
    assert stored is not None
    assert "preferences" not in stored


def test_update_profile_empty_preferences_creates_no_row(
    store: UserPersonalizationStore,
) -> None:
    store.update_profile("u1", {"preferences": {}})
    assert store._count_entities("preferences") == 0


def test_preferences_default_and_merge(store: UserPersonalizationStore) -> None:
    assert store.get_preferences("u1") == {}
    assert store.set_preferences("u1", {"soundscape": "rain"}) == {"soundscape": "rain"}
    merged = store.set_preferences("u1", {"volume": 0.4})
    assert merged == {"soundscape": "rain", "volume": 0.4}


def test_returned_snapshots_do_not_alias_store_state(store: UserPersonalizationStore) -> None:
    saved = store.update_profile("u1", {"intent": "sleep"})
    saved["intent"] = "tampered"
    saved["preferences"]["injected"] = True
    assert store.get_profile("u1")["intent"] == "sleep"
    assert store.get_preferences("u1") == {}


def test_profiles_and_preferences_are_per_user(store: UserPersonalizationStore) -> None:
    store.update_profile("u1", {"intent": "sleep"})
    store.set_preferences("u1", {"soundscape": "rain"})
    assert store.get_profile("u2")["intent"] == "relaxation"
    assert store.get_preferences("u2") == {}
