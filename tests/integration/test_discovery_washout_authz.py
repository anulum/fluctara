# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery Washout Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v1/discovery/washout/{user_id}/*.

The washout tracker is a per-caller resource holding health-adjacent
post-session effect-decay observations (EVS/coherence over time plus an
estimated personal half-life). The ``/washout/{user_id}/*`` routes were added
for the SvelteKit frontend, which passes the logged-in account's id in the
path. Before the ownership fix those routes trusted the path id and called the
tracker store directly with it, so any authenticated account could read another
account's washout remaining (confidentiality) and set its peak or record a
baseline into it (integrity) simply by naming the victim in the URL. These
tests pin the boundary — the path ``user_id`` is ignored and the token subject
is authoritative, so a caller can only ever read or mutate their own tracker.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/discovery/washout"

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


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(_app)


@pytest.fixture(autouse=True)
def reset_state(grant_biometrics: Callable[[str], None]) -> None:
    grant_biometrics("alice")
    grant_biometrics("bob")
    # Washout is DB-authoritative now: a fresh database per test is the isolation.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _seed_alice(client: TestClient) -> None:
    # alice builds a real decay curve in her own tracker (peak + two baselines).
    assert (
        client.post(f"{_E}/alice/peak", json={"peak_evs": 80}, headers=_auth("alice")).status_code
        == 200
    )
    for effect, hours in ((60.0, 2.0), (40.0, 6.0)):
        r = client.post(
            f"{_E}/alice/baseline",
            json={"measured_effect": effect, "hours_since_session": hours},
            headers=_auth("alice"),
        )
        assert r.status_code == 200


class TestWashoutRemainingConfinement:
    def test_foreign_read_sees_own_empty_not_victim(self, app_client: TestClient) -> None:
        _seed_alice(app_client)
        alice = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("alice"))
        assert alice.status_code == 200
        assert alice.json()["effect_remaining"] > 0

        # bob names alice in the path but only ever reads his own (empty) tracker.
        bob = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("bob"))
        assert bob.status_code == 200
        assert bob.json()["effect_remaining"] == 0.0

    def test_foreign_read_indistinguishable_from_no_tracker(self, app_client: TestClient) -> None:
        _seed_alice(app_client)
        # bob reading "alice" and bob reading a never-seen id both fold to his
        # own empty tracker — no signal that alice's tracker exists.
        via_victim = app_client.get(f"{_E}/alice/remaining", headers=_auth("bob"))
        via_missing = app_client.get(f"{_E}/nobody/remaining", headers=_auth("bob"))
        assert via_victim.status_code == via_missing.status_code == 200
        assert via_victim.json() == via_missing.json() == {"effect_remaining": 0.0}


class TestWashoutPeakConfinement:
    def test_foreign_peak_touches_caller_not_victim(self, app_client: TestClient) -> None:
        _seed_alice(app_client)
        before = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("alice"))
        baseline_remaining = before.json()["effect_remaining"]

        # bob writes a wild peak naming alice — it lands in bob's own tracker.
        r = app_client.post(f"{_E}/alice/peak", json={"peak_evs": 999}, headers=_auth("bob"))
        assert r.status_code == 200

        after = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("alice"))
        assert after.json()["effect_remaining"] == baseline_remaining


class TestWashoutBaselineConfinement:
    def test_foreign_baseline_touches_caller_not_victim(self, app_client: TestClient) -> None:
        _seed_alice(app_client)
        before = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("alice"))
        baseline_remaining = before.json()["effect_remaining"]

        # bob records a baseline naming alice — it lands in bob's own tracker,
        # and bob (one observation, no peak) gets no half-life estimate.
        r = app_client.post(
            f"{_E}/alice/baseline",
            json={"measured_effect": 5.0, "hours_since_session": 30.0},
            headers=_auth("bob"),
        )
        assert r.status_code == 200
        assert r.json()["half_life_hours"] is None

        after = app_client.get(f"{_E}/alice/remaining?hours_since=12", headers=_auth("alice"))
        assert after.json()["effect_remaining"] == baseline_remaining


class TestPathIdIsVestigial:
    def test_token_subject_is_authoritative_regardless_of_path_id(
        self, app_client: TestClient
    ) -> None:
        # alice reaches the SAME tracker whether the path names her or someone
        # else — the path id is a label, the token is the identity.
        seed = app_client.post(f"{_E}/alice/peak", json={"peak_evs": 70}, headers=_auth("alice"))
        assert seed.status_code == 200
        for effect, hours in ((55.0, 3.0), (30.0, 9.0)):
            app_client.post(
                f"{_E}/whoever/baseline",  # deliberately NOT alice
                json={"measured_effect": effect, "hours_since_session": hours},
                headers=_auth("alice"),
            )
        via_self = app_client.get(f"{_E}/alice/remaining?hours_since=10", headers=_auth("alice"))
        via_other = app_client.get(f"{_E}/whoever/remaining?hours_since=10", headers=_auth("alice"))
        assert via_self.json() == via_other.json()
        assert via_self.json()["effect_remaining"] > 0


class TestUnauthenticated:
    def test_washout_user_routes_require_a_token(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/alice/peak", json={"peak_evs": 70}).status_code == 401
        assert (
            app_client.post(
                f"{_E}/alice/baseline",
                json={"measured_effect": 10.0, "hours_since_session": 1.0},
            ).status_code
            == 401
        )
        assert app_client.get(f"{_E}/alice/remaining").status_code == 401
