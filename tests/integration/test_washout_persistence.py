# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Washout Tracker Persistence Tests
"""Restart-survival and atomic-mutation contract for the washout store.

Pins the Tier 4.2 conversion of the per-user washout tracker onto the ORM store
(engine ``"intelligence_washout"``): a user's decay observations, peak effect
and the half-life estimated from them survive a process restart (a fresh store
over the same database); the row is owner-scoped so a caller only touches their
own tracker regardless of any id in the request path; the store is authoritative,
so a concurrent burst of baselines cannot lose an observation (atomic ``_mutate``,
not a lost-update-prone load-then-store); and the stored row shape is pinned.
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
from fluctara.intelligence.washout_persistence import WashoutStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/discovery/washout"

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
def _fresh_db(grant_biometrics: Callable[[str], None]) -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    response = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert response.status_code == 200
    return client


def _store() -> WashoutStore:
    return WashoutStore(_TestSession())


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "intelligence_washout")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


class TestStoreRoundTrip:
    def test_peak_and_baselines_round_trip_to_a_half_life(self) -> None:
        store = _store()
        store.set_peak("srt_a", 80.0)
        store.record_baseline("srt_a", 60.0, 2.0)
        store.record_baseline("srt_a", 40.0, 6.0)
        # A fresh store over the same database recovers the curve and its half-life.
        hl = _store().half_life("srt_a")
        assert hl is not None and hl > 0

    def test_absent_owner_loads_empty(self) -> None:
        tracker = _store().load("nobody")
        assert tracker.estimate_half_life() is None
        assert tracker.effect_remaining(1.0) == 0.0


class TestRestartSurvival:
    def test_decay_curve_survives_a_restart(self) -> None:
        client = _as("wash_alice")
        assert client.post(f"{_BASE}/peak", json={"peak_evs": 80}).status_code == 200
        for effect, hours in ((60.0, 2.0), (40.0, 6.0)):
            client.post(
                f"{_BASE}/baseline",
                json={"measured_effect": effect, "hours_since_session": hours},
            )
        before = client.get(f"{_BASE}/remaining?hours_since=12").json()["effect_remaining"]
        assert before > 0

        # "Restart": a brand-new client over the same database (no shared state).
        after = (
            _as("wash_alice").get(f"{_BASE}/remaining?hours_since=12").json()["effect_remaining"]
        )
        assert after == pytest.approx(before)

    def test_half_life_is_reported_after_restart(self) -> None:
        client = _as("wash_hl")
        client.post(f"{_BASE}/peak", json={"peak_evs": 100})
        client.post(f"{_BASE}/baseline", json={"measured_effect": 70.0, "hours_since_session": 3.0})
        hl = (
            _as("wash_hl")
            .post(f"{_BASE}/baseline", json={"measured_effect": 40.0, "hours_since_session": 9.0})
            .json()["half_life_hours"]
        )
        assert hl is not None and hl > 0


class TestOwnerIsolation:
    def test_foreign_read_sees_own_empty(self) -> None:
        alice = _as("iso_a")
        alice.post(f"{_BASE}/iso_a/peak", json={"peak_evs": 80})
        alice.post(
            f"{_BASE}/iso_a/baseline", json={"measured_effect": 50.0, "hours_since_session": 2.0}
        )
        # Bob names alice in the path but only ever reads his own (empty) tracker.
        bob = _as("iso_b").get(f"{_BASE}/iso_a/remaining?hours_since=12").json()
        assert bob["effect_remaining"] == 0.0

    def test_foreign_write_lands_in_callers_own_tracker(self) -> None:
        _as("iso2_a").post(f"{_BASE}/iso2_a/peak", json={"peak_evs": 80})
        # Bob writes a wild peak naming alice — it lands in bob's row, not alice's.
        _as("iso2_b").post(f"{_BASE}/iso2_a/peak", json={"peak_evs": 999})
        assert _rows()[("tracker", "iso2_b")] == "iso2_b"
        assert _rows()[("tracker", "iso2_a")] == "iso2_a"

    def test_row_carries_the_owner(self) -> None:
        _as("iso_row").post(f"{_BASE}/peak", json={"peak_evs": 70})
        assert _rows() == {("tracker", "iso_row"): "iso_row"}


class TestAtomicMutation:
    def test_concurrent_baselines_do_not_lose_observations(self, tmp_path: Path) -> None:
        # The lost-update guarantee: 32 concurrent baselines for one user must all
        # survive (a naive load-then-store would drop most). File-backed DB so the
        # writers use independent connections.
        db_file = tmp_path / "washout.db"
        file_engine = create_engine(
            sqlite_url_for_path(db_file), connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=file_engine)
        file_session = sessionmaker(bind=file_engine, autoflush=False, expire_on_commit=False)

        def _record(i: int) -> None:
            WashoutStore(file_session()).record_baseline("conc", float(50 - i), float(i + 1))

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_record, range(32)))

        tracker = WashoutStore(file_session()).load("conc")
        assert len(tracker.to_dict()["observations"]) == 32
        # Exactly one row despite 32 concurrent writers.
        with file_session() as db:
            count = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "intelligence_washout",
                    GenericStore.entity_id == "conc",
                )
                .count()
            )
        assert count == 1
