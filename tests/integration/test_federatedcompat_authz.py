# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning Compat Route Authorisation Tests
"""Cross-user authorisation for the /api/v3/federated/* compat routes.

Every participant is bound to the account that registered it, every
experiment to the account that created it, and every round transitively to
its experiment's owner. A second authenticated caller ("attacker") must
never read another account's model weights, aggregated updates, differential
-privacy budget, privacy report, or training history, nor mutate its state:
a resource it does not own is indistinguishable from a missing one (404, or
the conflated 400 shared with the missing path for drop / add / start /
submit / aggregate), so ids cannot be probed. The single-owner contract
suite (test_federated_compat_routes.py) still passes because its calls all
run as one user who owns everything it touches.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.federated.orm_compat_store import ORMFederatedCompatStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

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


def _client(user_id: str) -> TestClient:
    # One shared app over one shared store, so distinct callers differ
    # only by their bearer-token subject.
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture
def owner() -> TestClient:
    return _client("owner-user")


@pytest.fixture
def attacker() -> TestClient:
    return _client("attacker-user")


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    # A fresh schema per test so no ownership rows leak across tests.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _register(client: TestClient, name: str = "owned-node") -> str:
    r = client.post(
        "/api/v3/federated/participants",
        json={"node_name": name, "data_size": 1000},
    )
    assert r.status_code == 200, r.text
    pid: str = r.json()["id"]
    return pid


def _create_experiment(
    client: TestClient, participant_ids: list[str] | None = None, epsilon: float = 1.0
) -> str:
    r = client.post(
        "/api/v3/federated/experiments",
        json={
            "name": "Owned Experiment",
            "model_type": "cnn",
            "strategy": "fed_avg",
            "privacy_mechanism": "gaussian",
            "epsilon": epsilon,
            "delta": 1e-5,
            "participant_ids": participant_ids or [],
        },
    )
    assert r.status_code == 200, r.text
    eid: str = r.json()["id"]
    return eid


def _started_round(client: TestClient, eid: str) -> str:
    r = client.post(f"/api/v3/federated/experiments/{eid}/rounds")
    assert r.status_code == 200, r.text
    rid: str = r.json()["id"]
    return rid


class TestListAndStatusScoping:
    def test_list_participants_shows_only_owned(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        mine = _register(owner, "mine")
        theirs = _register(attacker, "theirs")
        owner_list = owner.get("/api/v3/federated/participants").json()["participants"]
        attacker_list = attacker.get("/api/v3/federated/participants").json()["participants"]
        owner_ids = {p["id"] for p in owner_list}
        attacker_ids = {p["id"] for p in attacker_list}
        assert mine in owner_ids and theirs not in owner_ids
        assert theirs in attacker_ids and mine not in attacker_ids

    def test_list_experiments_shows_only_owned(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        mine = _create_experiment(owner)
        theirs = _create_experiment(attacker)
        owner_list = owner.get("/api/v3/federated/experiments").json()["experiments"]
        owner_ids = {e["id"] for e in owner_list}
        assert mine in owner_ids and theirs not in owner_ids

    def test_status_counts_are_scoped_to_caller(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        pid = _register(owner)
        eid = _create_experiment(owner, [pid])
        _started_round(owner, eid)
        # The attacker owns nothing, so every count is zero for it.
        attacker_body = attacker.get("/api/v3/federated/status").json()
        assert attacker_body["total_participants"] == 0
        assert attacker_body["total_experiments"] == 0
        assert attacker_body["total_rounds"] == 0
        owner_body = owner.get("/api/v3/federated/status").json()
        assert owner_body["total_participants"] == 1
        assert owner_body["total_experiments"] == 1
        assert owner_body["total_rounds"] == 1


class TestParticipantRoutesRefuseNonOwner:
    def test_get_participant_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        pid = _register(owner, "secret-node")
        r = attacker.get(f"/api/v3/federated/participants/{pid}")
        assert r.status_code == 404
        assert "secret-node" not in r.text

    def test_drop_participant_is_400_like_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        pid = _register(owner)
        # A non-owned participant yields the same 400 as an unknown id, and the
        # victim node stays active.
        assert attacker.post(f"/api/v3/federated/participants/{pid}/drop").status_code == 400
        assert attacker.post("/api/v3/federated/participants/nope/drop").status_code == 400
        assert owner.get(f"/api/v3/federated/participants/{pid}").json()["status"] == "active"


class TestExperimentRoutesRefuseNonOwner:
    def test_get_experiment_is_404_and_leaks_no_budget(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        eid = _create_experiment(owner, epsilon=7.0)
        r = attacker.get(f"/api/v3/federated/experiments/{eid}")
        assert r.status_code == 404
        assert "7.0" not in r.text

    def test_privacy_report_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        eid = _create_experiment(owner)
        assert attacker.get(f"/api/v3/federated/experiments/{eid}/privacy").status_code == 404

    def test_history_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        eid = _create_experiment(owner)
        eid_other = _create_experiment(owner)
        attacker_eid = _create_experiment(attacker)
        rid_1 = _started_round(owner, eid)
        _started_round(owner, eid_other)
        _started_round(attacker, attacker_eid)
        assert attacker.get(f"/api/v3/federated/experiments/{eid}/history").status_code == 404
        with _TestSession() as db:
            store = ORMFederatedCompatStore(db=db)
            assert store.rounds_for_experiment("attacker-user", eid) == []
            assert [r["id"] for r in store.rounds_for_experiment("owner-user", eid)] == [rid_1]

    def test_add_participant_refuses_foreign_experiment(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        eid = _create_experiment(owner)
        attacker_pid = _register(attacker)
        assert (
            attacker.post(
                f"/api/v3/federated/experiments/{eid}/participants/{attacker_pid}"
            ).status_code
            == 400
        )

    def test_add_participant_refuses_foreign_participant(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        eid = _create_experiment(owner)
        foreign_pid = _register(attacker, "foreign-node")
        # Owner owns the experiment but not the participant → conflated 400,
        # so the foreign participant's existence is not disclosed.
        r = owner.post(f"/api/v3/federated/experiments/{eid}/participants/{foreign_pid}")
        assert r.status_code == 400
        assert (
            foreign_pid
            not in owner.get(f"/api/v3/federated/experiments/{eid}").json()["participant_ids"]
        )

    def test_start_round_on_foreign_experiment_is_400(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        eid = _create_experiment(owner)
        assert attacker.post(f"/api/v3/federated/experiments/{eid}/rounds").status_code == 400
        # The owner's experiment advanced no rounds.
        assert owner.get(f"/api/v3/federated/experiments/{eid}").json()["current_round"] == 0


class TestRoundRoutesRefuseNonOwner:
    def test_get_round_is_404(self, owner: TestClient, attacker: TestClient) -> None:
        pid = _register(owner)
        eid = _create_experiment(owner, [pid])
        rid = _started_round(owner, eid)
        assert attacker.get(f"/api/v3/federated/rounds/{rid}").status_code == 404

    def test_submit_update_cannot_poison_foreign_round(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        pid = _register(owner)
        eid = _create_experiment(owner, [pid])
        rid = _started_round(owner, eid)
        # The attacker cannot inject weights into a round it does not own,
        # even naming a participant id of the victim experiment.
        r = attacker.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w": 9.9}},
        )
        assert r.status_code == 400
        with _TestSession() as db:
            stored = ORMFederatedCompatStore(db=db).get_round("owner-user", rid)
        assert stored is not None
        assert stored["updates"] == []

    def test_aggregate_on_foreign_experiment_cannot_charge_budget(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        pid = _register(owner)
        eid = _create_experiment(owner, [pid], epsilon=1.0)
        rid = _started_round(owner, eid)
        owner.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w": 0.5}},
        )
        # The attacker cannot exhaust the victim's differential-privacy budget.
        r = attacker.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        assert r.status_code == 400
        budget = owner.get(f"/api/v3/federated/experiments/{eid}").json()["dp_budget"]
        assert budget["epsilon_spent"] == 0.0
        assert budget["exhausted"] is False


class TestAggregateExperimentRoundMismatch:
    def test_aggregate_rejects_round_from_another_experiment(self, owner: TestClient) -> None:
        # Both resources are the caller's own, but the round belongs to a
        # different experiment than the one in the path — reject so the wrong
        # budget is never charged.
        pid = _register(owner)
        eid_a = _create_experiment(owner, [pid])
        eid_b = _create_experiment(owner, [pid])
        rid_b = _started_round(owner, eid_b)
        owner.post(
            f"/api/v3/federated/rounds/{rid_b}/updates",
            json={"participant_id": pid, "weights": {"w": 0.5}},
        )
        r = owner.post(f"/api/v3/federated/experiments/{eid_a}/rounds/{rid_b}/aggregate")
        assert r.status_code == 400
        # Round B stays in training and neither budget moved.
        with _TestSession() as db:
            stored = ORMFederatedCompatStore(db=db).get_round("owner-user", rid_b)
        assert stored is not None
        assert stored["status"] == "training"
        assert (
            owner.get(f"/api/v3/federated/experiments/{eid_b}").json()["dp_budget"]["epsilon_spent"]
            == 0.0
        )


class TestOwnerPathsUnaffected:
    def test_owner_full_lifecycle_still_works(self, owner: TestClient) -> None:
        pid = _register(owner)
        eid = _create_experiment(owner, [pid])
        rid = _started_round(owner, eid)
        assert (
            owner.post(
                f"/api/v3/federated/rounds/{rid}/updates",
                json={"participant_id": pid, "weights": {"w": 0.5}},
            ).status_code
            == 200
        )
        assert (
            owner.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate").status_code
            == 200
        )
        assert owner.get(f"/api/v3/federated/experiments/{eid}/privacy").status_code == 200
        assert owner.get(f"/api/v3/federated/experiments/{eid}/history").status_code == 200
        assert owner.get(f"/api/v3/federated/rounds/{rid}").status_code == 200
