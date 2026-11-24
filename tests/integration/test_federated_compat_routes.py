# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning Compat Routes Tests
"""Integration tests for the 16 /api/v3/federated/* compat routes.

The routes run against the real ORM-backed ``ORMFederatedCompatStore``
(``GenericStore``, engine ``"federated_compat"``) on a StaticPool test
database; restart survival lives in ``test_federated_persistence.py``.
"""

from __future__ import annotations

import json
import math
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


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    # A fresh schema per test so participants/experiments/rounds do not leak.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _register(client: TestClient, name: str = "node-a") -> str:
    r = client.post(
        "/api/v3/federated/participants",
        json={"node_name": name, "data_size": 1000},
    )
    assert r.status_code == 200
    pid: str = r.json()["id"]
    return pid


def _create_experiment(
    client: TestClient,
    participant_ids: list[str] | None = None,
    epsilon: float = 1.0,
) -> str:
    r = client.post(
        "/api/v3/federated/experiments",
        json={
            "name": "exp-1",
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


class TestStatus:
    def test_status_shape(self, client: TestClient) -> None:
        body = client.get("/api/v3/federated/status").json()
        assert body["status"] == "healthy"
        assert "fed_avg" in body["strategies"]
        assert "gaussian" in body["privacy_mechanisms"]


class TestParticipants:
    def test_register(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/participants",
            json={"node_name": "node-a", "data_size": 500},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["node_name"] == "node-a"
        assert body["data_size"] == 500
        assert body["status"] == "active"
        bool_resp = client.post(
            "/api/v3/federated/participants",
            json={"node_name": "node-bool", "data_size": True},
        )
        assert bool_resp.status_code == 422

    def test_register_empty_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/participants",
            json={"node_name": "", "data_size": 0},
        )
        assert r.status_code == 422

    def test_register_negative_data_size(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/participants",
            json={"node_name": "n", "data_size": -1},
        )
        assert r.status_code == 422

    def test_list_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/federated/participants").json()
        assert body == {"participants": []}

    def test_list_with_filter(self, client: TestClient) -> None:
        pid = _register(client)
        client.post(f"/api/v3/federated/participants/{pid}/drop")
        _register(client, "node-b")
        body = client.get("/api/v3/federated/participants", params={"status": "active"}).json()
        assert len(body["participants"]) == 1
        assert body["participants"][0]["status"] == "active"

    def test_list_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/federated/participants", params={"status": "ghost"})
        assert r.status_code == 400

    def test_get_participant(self, client: TestClient) -> None:
        pid = _register(client)
        body = client.get(f"/api/v3/federated/participants/{pid}").json()
        assert body["id"] == pid

    def test_get_participant_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/federated/participants/nope")
        assert r.status_code == 404

    def test_drop_participant(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.post(f"/api/v3/federated/participants/{pid}/drop")
        assert r.status_code == 200
        assert r.json() == {"dropped": True}

    def test_drop_already_dropped(self, client: TestClient) -> None:
        pid = _register(client)
        client.post(f"/api/v3/federated/participants/{pid}/drop")
        r = client.post(f"/api/v3/federated/participants/{pid}/drop")
        assert r.status_code == 400

    def test_drop_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/federated/participants/nope/drop")
        assert r.status_code == 400


class TestExperiments:
    def test_create_experiment_default(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        body = client.get(f"/api/v3/federated/experiments/{eid}").json()
        assert body["name"] == "exp-1"
        assert body["strategy"] == "fed_avg"
        assert body["privacy_mechanism"] == "gaussian"
        assert body["dp_budget"]["epsilon"] == 1.0

    def test_create_experiment_invalid_strategy(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/experiments",
            json={
                "name": "x",
                "model_type": "cnn",
                "strategy": "fed_god",
            },
        )
        assert r.status_code == 400

    def test_create_experiment_invalid_mechanism(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/experiments",
            json={
                "name": "x",
                "model_type": "cnn",
                "privacy_mechanism": "telepathy",
            },
        )
        assert r.status_code == 400

    def test_create_experiment_invalid_epsilon(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/experiments",
            json={"name": "x", "model_type": "cnn", "epsilon": 0.0},
        )
        assert r.status_code == 422
        for bad_payload in (
            {"name": "x", "model_type": "cnn", "epsilon": True},
            {"name": "x", "model_type": "cnn", "delta": False},
            {"name": "x", "model_type": "cnn", "epsilon": float("nan")},
            {"name": "x", "model_type": "cnn", "delta": float("inf")},
        ):
            bad = client.post(
                "/api/v3/federated/experiments",
                content=json.dumps(bad_payload, allow_nan=True),
                headers={"content-type": "application/json"},
            )
            assert bad.status_code == 422

    def test_list_experiments(self, client: TestClient) -> None:
        _create_experiment(client)
        _create_experiment(client)
        body = client.get("/api/v3/federated/experiments").json()
        assert len(body["experiments"]) == 2
        for e in body["experiments"]:
            assert "current_round" in e

    def test_get_experiment_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/federated/experiments/nope")
        assert r.status_code == 404

    def test_add_participant_to_experiment(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client)
        r = client.post(f"/api/v3/federated/experiments/{eid}/participants/{pid}")
        assert r.status_code == 200
        exp = client.get(f"/api/v3/federated/experiments/{eid}").json()
        assert pid in exp["participant_ids"]

    def test_add_participant_idempotent(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        client.post(f"/api/v3/federated/experiments/{eid}/participants/{pid}")
        exp = client.get(f"/api/v3/federated/experiments/{eid}").json()
        assert exp["participant_ids"].count(pid) == 1

    def test_add_participant_unknown_experiment(self, client: TestClient) -> None:
        pid = _register(client)
        r = client.post(f"/api/v3/federated/experiments/nope/participants/{pid}")
        assert r.status_code == 400

    def test_add_participant_unknown_participant(self, client: TestClient) -> None:
        eid = _create_experiment(client)
        r = client.post(f"/api/v3/federated/experiments/{eid}/participants/nope")
        assert r.status_code == 400
        dropped_pid = _register(client, "dropped-node")
        client.post(f"/api/v3/federated/participants/{dropped_pid}/drop")
        dropped_add = client.post(f"/api/v3/federated/experiments/{eid}/participants/{dropped_pid}")
        assert dropped_add.status_code == 400


class TestRounds:
    def test_start_round(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        r = client.post(f"/api/v3/federated/experiments/{eid}/rounds")
        assert r.status_code == 200
        body = r.json()
        assert body["round_number"] == 1
        assert body["status"] == "training"

    def test_start_round_unknown_experiment(self, client: TestClient) -> None:
        r = client.post("/api/v3/federated/experiments/nope/rounds")
        assert r.status_code == 400

    def test_start_round_budget_exhausted(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid], epsilon=1.0)
        # Force budget exhaustion in the stored record.
        with _TestSession() as db:
            store = ORMFederatedCompatStore(db=db)
            exp = store.get_experiment("test_user", eid)
            assert exp is not None
            exp["dp_budget"]["exhausted"] = True
            store.create_experiment("test_user", exp)
        r = client.post(f"/api/v3/federated/experiments/{eid}/rounds")
        assert r.status_code == 400

    def test_get_round(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        body = client.get(f"/api/v3/federated/rounds/{rid}").json()
        assert body["status"] == "training"
        assert body["participants"] == 1

    def test_get_round_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/federated/rounds/nope")
        assert r.status_code == 404

    def test_submit_update(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        r = client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={
                "participant_id": pid,
                "weights": {"w1": 0.5, "w2": 0.3},
                "metrics": {"loss": 0.1},
                "data_size": 100,
            },
        )
        assert r.status_code == 200
        assert r.json() == {"submitted": True}
        for bad_payload in (
            {"participant_id": pid, "weights": {"w1": float("nan")}},
            {"participant_id": pid, "weights": {"w1": 0.5}, "metrics": {"loss": float("inf")}},
            {"participant_id": pid, "weights": {"w1": True}},
            {"participant_id": pid, "weights": {"w1": 0.5}, "metrics": {"loss": False}},
            {"participant_id": pid, "weights": {"w1": 0.5}, "data_size": True},
        ):
            bad = client.post(
                f"/api/v3/federated/rounds/{rid}/updates",
                content=json.dumps(bad_payload, allow_nan=True),
                headers={"content-type": "application/json"},
            )
            assert bad.status_code == 422

    def test_submit_update_unknown_round(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/rounds/nope/updates",
            json={
                "participant_id": "p",
                "weights": {},
                "metrics": {},
                "data_size": 0,
            },
        )
        assert r.status_code == 400

    def test_submit_update_unknown_participant(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        r = client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={
                "participant_id": "ghost",
                "weights": {"w1": 0.1},
            },
        )
        assert r.status_code == 400
        client.post(f"/api/v3/federated/participants/{pid}/drop")
        dropped_submit = client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w1": 0.2}},
        )
        assert dropped_submit.status_code == 400

    def test_submit_update_completed_round(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w1": 0.1}},
        )
        client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        r = client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w1": 0.2}},
        )
        assert r.status_code == 400

    def test_aggregate_round(self, client: TestClient) -> None:
        p1 = _register(client, "n1")
        p2 = _register(client, "n2")
        eid = _create_experiment(client, [p1, p2])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={
                "participant_id": p1,
                "weights": {"w1": 0.4, "w2": 0.6},
                "metrics": {"loss": 0.1},
            },
        )
        client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={
                "participant_id": p2,
                "weights": {"w1": 0.6, "w2": 0.4},
                "metrics": {"loss": 0.2},
            },
        )
        r = client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "completed"
        # Mean of (0.4, 0.6) = 0.5
        assert body["aggregated_weights"]["w1"] == 0.5
        assert body["aggregated_weights"]["w2"] == 0.5
        # Mean loss: 0.15
        assert body["global_metrics"]["loss"] == 0.15

        # Extreme finite weights/metrics must not overflow intermediate sums to inf/null.
        rid_big = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        for p in (p1, p2):
            client.post(
                f"/api/v3/federated/rounds/{rid_big}/updates",
                json={"participant_id": p, "weights": {"w1": 1e308}, "metrics": {"loss": 1e308}},
            )
        big_agg = client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid_big}/aggregate")
        assert big_agg.status_code == 200
        assert big_agg.json()["aggregated_weights"]["w1"] == pytest.approx(1e308)
        assert big_agg.json()["global_metrics"]["loss"] == pytest.approx(1e308)

    def test_aggregate_no_updates(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        r = client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        assert r.status_code == 400

    def test_aggregate_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/federated/experiments/nope/rounds/nope/aggregate")
        assert r.status_code == 400

    def test_aggregate_charges_budget(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid], epsilon=1.0)
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w1": 0.1}},
        )
        client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        exp = client.get(f"/api/v3/federated/experiments/{eid}").json()
        assert exp["dp_budget"]["epsilon_spent"] == 0.1
        assert exp["dp_budget"]["remaining"] == 0.9

    def test_budget_exhaustion(self, client: TestClient) -> None:
        # Each aggregate charges epsilon/10. Pre-set spent to 0.95 so the
        # next 0.1 charge takes remaining negative → exhausted.
        pid = _register(client)
        eid = _create_experiment(client, [pid], epsilon=1.0)
        with _TestSession() as db:
            store = ORMFederatedCompatStore(db=db)
            exp = store.get_experiment("test_user", eid)
            assert exp is not None
            exp["dp_budget"]["epsilon_spent"] = 0.95
            exp["dp_budget"]["remaining"] = 0.05
            store.create_experiment("test_user", exp)
        rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
        client.post(
            f"/api/v3/federated/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w": 1.0}},
        )
        client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        exp = client.get(f"/api/v3/federated/experiments/{eid}").json()
        assert exp["dp_budget"]["exhausted"] is True

        # Small epsilon (< 0.0005) must still charge a positive step and exhaust in 10 rounds.
        small_eid = _create_experiment(client, [pid], epsilon=0.0001)
        for _ in range(10):
            small_rid = client.post(f"/api/v3/federated/experiments/{small_eid}/rounds").json()[
                "id"
            ]
            client.post(
                f"/api/v3/federated/rounds/{small_rid}/updates",
                json={"participant_id": pid, "weights": {"w": 1.0}},
            )
            agg = client.post(
                f"/api/v3/federated/experiments/{small_eid}/rounds/{small_rid}/aggregate"
            )
            assert agg.status_code == 200
            assert agg.json()["epsilon_cost"] > 0.0
        small_exp = client.get(f"/api/v3/federated/experiments/{small_eid}").json()
        assert small_exp["dp_budget"]["exhausted"] is True
        assert client.post(f"/api/v3/federated/experiments/{small_eid}/rounds").status_code == 400


class TestPrivacy:
    def test_privacy_report(self, client: TestClient) -> None:
        eid = _create_experiment(client)
        body = client.get(f"/api/v3/federated/experiments/{eid}/privacy").json()
        assert body["experiment_id"] == eid
        assert body["epsilon_total"] == 1.0
        assert body["epsilon_spent"] == 0.0
        assert body["rounds_completed"] == 0
        assert body["privacy_mechanism"] == "gaussian"

    def test_privacy_report_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/federated/experiments/nope/privacy")
        assert r.status_code == 404

    def test_private_stats(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/private-stats",
            json={
                "values": [1.0, 2.0, 3.0, 4.0, 5.0],
                "epsilon": 1.0,
                "mechanism": "gaussian",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["n"] == 5
        assert body["mean"] == 3.0
        assert body["min"] == 1.0
        assert body["max"] == 5.0
        assert body["mechanism"] == "gaussian"

        for bad_payload in (
            {"values": [True, False], "epsilon": 1.0},
            {"values": [1.0, 2.0], "epsilon": True},
        ):
            assert client.post("/api/v3/federated/private-stats", json=bad_payload).status_code == (
                422
            )

        spread = client.post(
            "/api/v3/federated/private-stats",
            json={"values": [1e308, -1e308], "epsilon": 1.0},
        )
        assert spread.status_code == 200
        assert spread.json()["mean"] == 0.0
        assert spread.json()["std"] == pytest.approx(1e308)

        constant = client.post(
            "/api/v3/federated/private-stats",
            json={"values": [1e308, 1e308], "epsilon": 1.0},
        )
        assert constant.status_code == 200
        assert constant.json()["mean"] == pytest.approx(1e308)
        assert constant.json()["std"] == 0.0
        assert math.isfinite(constant.json()["mean"])

    def test_private_stats_invalid_mechanism(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/private-stats",
            json={
                "values": [1.0, 2.0],
                "epsilon": 1.0,
                "mechanism": "telepathy",
            },
        )
        assert r.status_code == 400

    def test_private_stats_empty_values(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/federated/private-stats",
            json={"values": [], "epsilon": 1.0},
        )
        assert r.status_code == 422


class TestHistory:
    def test_history_empty(self, client: TestClient) -> None:
        eid = _create_experiment(client)
        body = client.get(f"/api/v3/federated/experiments/{eid}/history").json()
        assert body == {"history": []}

    def test_history_after_rounds(self, client: TestClient) -> None:
        pid = _register(client)
        eid = _create_experiment(client, [pid])
        for _ in range(2):
            rid = client.post(f"/api/v3/federated/experiments/{eid}/rounds").json()["id"]
            client.post(
                f"/api/v3/federated/rounds/{rid}/updates",
                json={"participant_id": pid, "weights": {"w": 0.5}},
            )
            client.post(f"/api/v3/federated/experiments/{eid}/rounds/{rid}/aggregate")
        body = client.get(f"/api/v3/federated/experiments/{eid}/history").json()
        assert len(body["history"]) == 2
        assert body["history"][0]["round_number"] == 1
        assert body["history"][1]["round_number"] == 2
