# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dose-response Model Persistence Tests
"""Restart-survival and atomic-mutation contract for the dose-response store.

Pins the Tier 4.2 conversion of the per-user dose-response model onto the ORM
store (engine ``"intelligence_dose"``): a user's cumulative entrainment exposure,
session log and last-session wall-clock survive a process restart (a fresh store
over the same database); because the model's timestamps are wall-clock, the
decay that depends on ``hours since last session`` is still correct across the
boundary; the row is owner-scoped; a concurrent burst of sessions cannot lose a
dose (atomic ``_mutate``); and the stored row shape is pinned.
"""

from __future__ import annotations

import time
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
from fluctara.intelligence.dose_persistence import DoseStore
from fluctara.intelligence.dose_response import DoseResponseModel
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/discovery/dose"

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


def _store() -> DoseStore:
    return DoseStore(_TestSession())


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "intelligence_dose")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


class TestStoreRoundTrip:
    def test_add_session_round_trips(self) -> None:
        store = _store()
        store.add_session("srt_a", 60.0, 20.0)
        store.add_session("srt_a", 70.0, 30.0)
        state = _store().current_state("srt_a")
        assert state.session_count == 2
        assert state.cumulative_exposure_units > 0
        assert state.personal_parameter_fit_available is False

    def test_absent_owner_loads_empty(self) -> None:
        state = _store().current_state("nobody")
        assert state.session_count == 0
        assert state.cumulative_exposure_units == 0.0

    def test_guidance_is_grounded_in_the_persisted_model(self) -> None:
        from fluctara.intelligence.dose_response_advisor import AdvisoryKind

        store = _store()
        for evs in (80.0, 80.0, 50.0, 50.0):  # a declining per-session response
            store.add_session("guid_a", evs, 20.0)
        kinds = {advisory.kind for advisory in _store().guidance("guid_a")}
        assert AdvisoryKind.OBSERVED_RESPONSE_CHANGE in kinds
        assert AdvisoryKind.POPULATION_PRIOR_INTERVAL in kinds

    def test_guidance_for_absent_owner_reports_insufficient(self) -> None:
        from fluctara.intelligence.dose_response_advisor import AdvisoryKind

        advisories = _store().guidance("nobody")
        assert len(advisories) == 1
        assert advisories[0].kind is AdvisoryKind.INSUFFICIENT_DATA


class TestCoachGuidanceRoute:
    _GUIDANCE = "/api/v1/coach/dose-response/guidance"

    def test_route_grounds_guidance_in_the_callers_model(self) -> None:
        client = _as("route_alice")
        for evs, dur in ((80, 20), (80, 20), (50, 20), (50, 20)):  # a declining response
            assert (
                client.post(_BASE, json={"evs_score": evs, "duration_min": dur}).status_code == 200
            )
        resp = client.get(self._GUIDANCE)
        assert resp.status_code == 200
        advisories = resp.json()["advisories"]
        kinds = {a["kind"] for a in advisories}
        assert "observed_response_change" in kinds
        assert "population_prior_interval" in kinds
        observed = next(item for item in advisories if item["kind"] == "observed_response_change")
        assert "observed_retention_fraction" in observed["evidence"]
        assert observed["basis"] == "observed_uncontrolled_pattern"
        assert "uncontrolled" in observed["claim_boundary"]

    def test_route_reports_insufficient_for_a_fresh_user(self) -> None:
        resp = _as("route_bob").get(self._GUIDANCE)
        assert resp.status_code == 200
        assert resp.json()["advisories"][0]["kind"] == "insufficient_data"

    def test_route_requires_authentication(self) -> None:
        assert TestClient(_app).get(self._GUIDANCE).status_code == 401


class TestRestartSurvival:
    def test_exposure_survives_a_restart(self) -> None:
        client = _as("dose_alice")
        for evs, dur in ((60, 20), (70, 30)):
            assert (
                client.post(_BASE, json={"evs_score": evs, "duration_min": dur}).status_code == 200
            )
        before = client.get(_BASE).json()

        after = _as("dose_alice").get(_BASE).json()
        assert after["session_count"] == before["session_count"] == 2
        assert after["cumulative_exposure_units"] == pytest.approx(
            before["cumulative_exposure_units"]
        )

    def test_wall_clock_decay_is_correct_across_a_restart(self) -> None:
        # A session recorded 100 wall-clock hours ago must, once reloaded into a
        # fresh process, read a decayed current effect below its peak — the decay
        # depends on real elapsed hours, which only a wall-clock timestamp carries
        # across a restart.
        model = DoseResponseModel()
        model.add_session(80.0, 60.0)
        model._last_time = time.time() - 100 * 3600.0  # 100 h ago
        with _TestSession() as db:
            db_store = DoseStore(db=db)
            db_store._store("model", "clk", model.to_dict(), user_id="clk")
        state = _store().current_state("clk")
        assert state.projected_current_response_units < state.projected_peak_response_units

    def test_population_prior_timing_survives_a_restart(self) -> None:
        client = _as("dose_other")
        client.post(_BASE, json={"evs_score": 60, "duration_min": 20})
        r = _as("dose_other").get(f"{_BASE}/prior-timing")
        assert r.status_code == 200
        assert r.json()["population_prior_next_session_interval_hours"] > 0
        assert r.json()["basis"] == "uncalibrated_population_prior"
        assert r.json()["decay_half_life_prior"]["uncertainty"] == "unquantified"


class TestOwnerIsolation:
    def test_foreign_read_sees_own_empty(self) -> None:
        alice = _as("iso_a")
        alice.post(_BASE, json={"evs_score": 80, "duration_min": 40})
        bob = _as("iso_b").get(_BASE).json()
        assert bob["session_count"] == 0
        assert bob["cumulative_exposure_units"] == 0.0

    def test_row_carries_the_owner(self) -> None:
        _as("iso_row").post(_BASE, json={"evs_score": 70, "duration_min": 20})
        assert _rows() == {("model", "iso_row"): "iso_row"}


class TestAtomicMutation:
    def test_concurrent_sessions_do_not_lose_a_dose(self, tmp_path: Path) -> None:
        db_file = tmp_path / "dose.db"
        file_engine = create_engine(
            sqlite_url_for_path(db_file), connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=file_engine)
        file_session = sessionmaker(bind=file_engine, autoflush=False, expire_on_commit=False)

        def _add(i: int) -> None:
            DoseStore(file_session()).add_session("conc", 50.0, 10.0)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_add, range(32)))

        state = DoseStore(file_session()).current_state("conc")
        assert state.session_count == 32
        with file_session() as db:
            count = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "intelligence_dose",
                    GenericStore.entity_id == "conc",
                )
                .count()
            )
        assert count == 1
