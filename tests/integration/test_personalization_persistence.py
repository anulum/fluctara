# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personalization Persistence Tests
"""Persistence contract for the personalization profile/preference store.

Pins the Tier 4.1 conversion of the profile and preference routes onto the ORM
store: saved fields survive a process restart (simulated by a brand-new store
over a brand-new session on the same database); the stored row shape
(engine/entity/owner column) is pinned; ownership lives on the owner COLUMN,
so a re-pointed row folds into the documented default rather than leaking; and
concurrent partial updates merge atomically — every PATCH survives.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.personalization.profile_store import UserPersonalizationStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/personalization"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Isolated empty database per test."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _fresh_store() -> UserPersonalizationStore:
    """A restart-equivalent reader: new store, new session, no shared state."""
    return UserPersonalizationStore(db=_TestSession())


class TestRestartSurvival:
    def test_profile_survives_restart(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("pp_alice")
        client = _as("pp_alice")
        saved = client.patch(
            f"{_BASE}/profile",
            json={"intent": "meditation", "iaf_hz": 10.5, "has_epilepsy": True},
        )
        assert saved.status_code == 200, saved.text

        profile = _fresh_store().get_profile("pp_alice")
        assert profile["intent"] == "meditation"
        assert profile["iaf_hz"] == 10.5
        assert profile["has_epilepsy"] is True
        assert profile["user_id"] == "pp_alice"
        # The REST read equals the restart-equivalent read.
        assert client.get(f"{_BASE}/profile").json() == profile

    def test_preferences_survive_restart_and_merge(self) -> None:
        client = _as("pp_bruno")
        assert client.post(f"{_BASE}/preferences", json={"soundscape": "rain"}).status_code == 200
        assert client.post(f"{_BASE}/preferences", json={"volume": 0.4}).status_code == 200

        prefs = _fresh_store().get_preferences("pp_bruno")
        assert prefs == {"soundscape": "rain", "volume": 0.4}

    def test_validate_and_recommend_read_persisted_flags(self) -> None:
        # The safety answers derive from the STORED profile: a client that saved
        # its flags earlier gets the warnings on a completely fresh request.
        writer = _as("pp_carla")
        writer.patch(f"{_BASE}/profile", json={"intent": "sleep", "has_pacemaker": True})

        reader = _as("pp_carla")
        val = reader.get(f"{_BASE}/validate").json()
        assert val["valid"] is False
        assert val["warnings"] == ["Pacemaker — avoid low-frequency protocols"]

        recommended = reader.get(f"{_BASE}/recommend").json()
        by_type = {r["type"]: r for r in recommended["recommendations"]}
        assert by_type["protocol"]["value"] == "sleep_induction"
        assert by_type["intensity"]["value"] == 0.0
        assert "pacemaker" in by_type["safety"]["reason"]


class TestStoreShape:
    def test_rows_carry_engine_entity_and_owner(self) -> None:
        client = _as("pp_dora")
        client.patch(f"{_BASE}/profile", json={"intent": "focus"})
        client.post(f"{_BASE}/preferences", json={"soundscape": "forest"})

        db = _TestSession()
        try:
            rows = db.query(GenericStore).order_by(GenericStore.entity_type).all()
            assert [(r.engine, r.entity_type, r.entity_id, r.user_id) for r in rows] == [
                ("personalization", "preferences", "pp_dora", "pp_dora"),
                ("personalization", "profile", "pp_dora", "pp_dora"),
            ]
        finally:
            db.close()


class TestOwnerScoping:
    def test_reads_trust_owner_column_not_payload(self) -> None:
        # Ownership is matched on the GenericStore.user_id COLUMN. A row whose
        # owner column is re-pointed elsewhere stops being served — even though
        # its JSON payload still names the caller — folding into the default.
        client = _as("pp_edith")
        client.patch(f"{_BASE}/profile", json={"intent": "focus"})

        db = _TestSession()
        try:
            row = db.query(GenericStore).filter(GenericStore.entity_type == "profile").one()
            row.user_id = "someone_else"
            db.commit()
        finally:
            db.close()

        assert _fresh_store().load_profile("pp_edith") is None
        assert client.get(f"{_BASE}/profile").json()["intent"] == "relaxation"

    def test_profiles_are_per_user(self) -> None:
        alice, bruno = _as("pp_alice"), _as("pp_bruno")
        alice.patch(f"{_BASE}/profile", json={"intent": "sleep"})

        assert bruno.get(f"{_BASE}/profile").json()["intent"] == "relaxation"
        assert bruno.get(f"{_BASE}/preferences").json()["preferences"] == {}


class TestConcurrentUpdateAtomicity:
    def test_concurrent_patches_all_survive(self, tmp_path: Path) -> None:
        # Eight concurrent partial updates of DISTINCT fields on one profile:
        # the atomic merge under the per-key lock means no update may overwrite
        # another's field — the lost-update shape of a load-then-store race.
        # This runs at the store level on a file-backed database with one
        # session PER THREAD: `update_profile` reads the post-state outside the
        # stripe lock, so the module's shared-single-connection StaticPool is
        # the wrong oracle here — production hands every request its own pooled
        # connection, and this arrangement reproduces that.
        engine = create_engine(sqlite_url_for_path(tmp_path / "race.db"))
        Base.metadata.create_all(bind=engine)
        race_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def _patch(i: int) -> dict[str, Any]:
            db = race_session()
            try:
                updated: dict[str, Any] = UserPersonalizationStore(db=db).update_profile(
                    "pp_race", {f"slot_{i}": i}
                )
                return updated
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_patch, range(8)))

        assert all(r["user_id"] == "pp_race" for r in results)
        db = race_session()
        try:
            profile = UserPersonalizationStore(db=db).get_profile("pp_race")
        finally:
            db.close()
        assert {f"slot_{i}" for i in range(8)} <= profile.keys()
        assert [profile[f"slot_{i}"] for i in range(8)] == list(range(8))
