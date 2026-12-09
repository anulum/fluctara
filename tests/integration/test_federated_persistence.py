# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning Persistence Round-Trip Tests
"""Restart-survival round-trips for both ORM-backed federated surfaces.

The point of Tier 4.1 wiring: the federation roster, experiments, training
rounds and weight submissions written through the HTTP routes must land in
the ORM ``GenericStore`` and be served back by a *different* store on a
*different* session bound to the same database — the situation after a
process restart. The former module-global dicts lost the entire federation
(and, on the v3 surface, every tenant's differential-privacy budget
accounting) on each restart/redeploy.

Two engines, matching the two independent contracts:

- ``"federated"`` (``ORMFederatedRegistry``) behind ``/api/v1/federated`` —
  a shared operator-shaped roster; the registering account is recorded on
  the ``user_id`` column as provenance.
- ``"federated_compat"`` (``ORMFederatedCompatStore``) behind
  ``/api/v3/federated`` — tenant-scoped; the owner lives ONLY on the
  ``user_id`` column, never in the payload, so the wire shape stays
  byte-identical to the standalone contract. Each aggregation release
  charges the experiment's epsilon budget (re-aggregation charges again).
"""

from __future__ import annotations

from collections.abc import Iterator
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
from fluctara.federated.orm_compat_store import ORMFederatedCompatStore
from fluctara.federated.orm_registry import ORMFederatedRegistry
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_V1 = "/api/v1/federated"
_V3 = "/api/v3/federated"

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
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Reset the actual relational store and grant only the fixture operator identities."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "alice-fl,owner-fl")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(uid: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestRegistryRestartSurvival:
    """The v1 surface: shared roster, experiments, FedAvg rounds."""

    def test_roster_survives_a_restart_in_registration_order(self) -> None:
        alice = _as("alice-fl")
        for name in ("Node A", "Node B", "Node C"):
            r = alice.post(f"{_V1}/participants", json={"display_name": name})
            assert r.status_code == 200, r.text

        # "Restart": a brand-new store on a brand-new session, same database.
        with _TestSession() as fresh_db:
            roster = ORMFederatedRegistry(db=fresh_db).list_participants()
        assert [p["display_name"] for p in roster] == ["Node A", "Node B", "Node C"]
        assert all(p["user_id"] == "alice-fl" for p in roster)

    def test_experiment_round_and_submissions_survive_a_restart(self) -> None:
        alice = _as("alice-fl")
        eid = alice.post(f"{_V1}/experiments", json={"name": "Trial"}).json()["experiment_id"]
        pids = [
            alice.post(f"{_V1}/participants", json={"display_name": name}).json()["participant_id"]
            for name in ("A", "B")
        ]
        for pid in pids:
            alice.post(f"{_V1}/experiments/{eid}/join?participant_id={pid}")
        rid = alice.post(f"{_V1}/experiments/{eid}/rounds/start").json()["round_id"]
        alice.post(
            f"{_V1}/rounds/{rid}/submit",
            json={"participant_id": pids[0], "weights": [1.0, 3.0], "num_samples": 1},
        )
        alice.post(
            f"{_V1}/rounds/{rid}/submit",
            json={"participant_id": pids[1], "weights": [3.0, 5.0], "num_samples": 3},
        )

        with _TestSession() as fresh_db:
            revived = ORMFederatedRegistry(db=fresh_db)
            experiment = revived.get_experiment(eid)
            assert experiment is not None
            assert experiment["participants"] == pids
            assert experiment["rounds"] == [rid]
            # Aggregation AFTER the restart runs over the persisted
            # submissions: (1·1 + 3·3)/4 = 2.5 and (3·1 + 5·3)/4 = 4.5.
            aggregated = revived.aggregate_round(rid)
            assert aggregated is not None
            assert aggregated["global_weights"] == [2.5, 4.5]

    def test_revocation_survives_a_restart(self) -> None:
        alice = _as("alice-fl")
        pid = alice.post(f"{_V1}/participants", json={"display_name": "A"}).json()["participant_id"]
        alice.post(f"{_V1}/participants/{pid}/revoke")

        with _TestSession() as fresh_db:
            revived = ORMFederatedRegistry(db=fresh_db)
            participant = revived.get_participant(pid)
            assert participant is not None and participant["revoked"] is True
            assert revived.active_participant_count() == 0

    def test_registry_store_shape(self) -> None:
        alice = _as("alice-fl")
        pid = alice.post(f"{_V1}/participants", json={"display_name": "A"}).json()["participant_id"]
        pid_b = alice.post(f"{_V1}/participants", json={"display_name": "B"}).json()[
            "participant_id"
        ]
        eid = alice.post(f"{_V1}/experiments", json={"name": "T"}).json()["experiment_id"]
        for member in (pid, pid_b):
            alice.post(f"{_V1}/experiments/{eid}/join?participant_id={member}")
        rid = alice.post(f"{_V1}/experiments/{eid}/rounds/start").json()["round_id"]

        with _TestSession() as db:
            rows = {
                (r.entity_type, r.entity_id): r.user_id
                for r in db.query(GenericStore).filter(GenericStore.engine == "federated").all()
            }
        # The registering account is recorded as provenance on the
        # participant row; the shared experiment/round rows carry no owner.
        assert rows == {
            ("participant", pid): "alice-fl",
            ("participant", pid_b): "alice-fl",
            ("experiment", eid): None,
            ("round", rid): None,
        }

    def test_concurrent_submissions_all_land(self, tmp_path: Path) -> None:
        # Store-level pin on a FILE-backed database with one session per
        # thread: the submission append runs under the per-key stripe lock,
        # so eight concurrent workers serialise and every update survives —
        # the former bare `list.append` on a shared dict could lose one.
        engine = create_engine(sqlite_url_for_path(f"{tmp_path}/federated.db"))
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        with session_factory() as db:
            registry = ORMFederatedRegistry(db=db)
            eid = registry.create_experiment("Trial", 2)["experiment_id"]
            members = [
                registry.create_participant("alice-fl", f"Node {i}", 1)["participant_id"]
                for i in range(8)
            ]
            for member in members:
                registry.join_experiment(eid, member)
            rnd = registry.start_round(eid)
            assert rnd is not None
            rid = rnd["round_id"]

        def _submit(i: int) -> None:
            with session_factory() as db:
                assert (
                    ORMFederatedRegistry(db=db).submit_update(rid, members[i], [float(i)], 1)
                    is not None
                )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_submit, range(8)))

        with session_factory() as db:
            stored = ORMFederatedRegistry(db=db).get_round(rid)
        assert stored is not None
        assert len(stored["submissions"]) == 8


class TestCompatRestartSurvival:
    """The v3 surface: tenant-scoped experiments with budget accounting."""

    @staticmethod
    def _experiment_with_completed_round(client: TestClient) -> tuple[str, str, str]:
        pid = client.post(
            f"{_V3}/participants", json={"node_name": "node-a", "data_size": 10}
        ).json()["id"]
        eid = client.post(
            f"{_V3}/experiments",
            json={"name": "E", "model_type": "cnn", "epsilon": 2.0, "participant_ids": [pid]},
        ).json()["id"]
        rid = client.post(f"{_V3}/experiments/{eid}/rounds").json()["id"]
        r = client.post(
            f"{_V3}/rounds/{rid}/updates",
            json={"participant_id": pid, "weights": {"w": 4.0}, "metrics": {"loss": 0.5}},
        )
        assert r.status_code == 200, r.text
        agg = client.post(f"{_V3}/experiments/{eid}/rounds/{rid}/aggregate")
        assert agg.status_code == 200, agg.text
        return pid, eid, rid

    def test_budget_accounting_survives_a_restart(self) -> None:
        owner = _as("owner-fl")
        _, eid, rid = self._experiment_with_completed_round(owner)

        with _TestSession() as fresh_db:
            revived = ORMFederatedCompatStore(db=fresh_db)
            experiment = revived.get_experiment("owner-fl", eid)
            assert experiment is not None
            assert experiment["dp_budget"]["epsilon_spent"] == 0.2  # 2.0 / 10
            assert experiment["dp_budget"]["remaining"] == 1.8
            stored_round = revived.get_round("owner-fl", rid)
            assert stored_round is not None
            assert stored_round["status"] == "completed"
            assert stored_round["aggregated_weights"] == {"w": 4.0}
            assert stored_round["epsilon_cost"] == 0.2

    def test_each_release_charges_the_persisted_budget(self) -> None:
        # Re-aggregating the same round is a second release and costs budget
        # again — the charge lands on the stored experiment, not in memory.
        owner = _as("owner-fl")
        _, eid, rid = self._experiment_with_completed_round(owner)
        again = owner.post(f"{_V3}/experiments/{eid}/rounds/{rid}/aggregate")
        assert again.status_code == 200, again.text

        with _TestSession() as fresh_db:
            experiment = ORMFederatedCompatStore(db=fresh_db).get_experiment("owner-fl", eid)
        assert experiment is not None
        assert experiment["dp_budget"]["epsilon_spent"] == 0.4

    def test_owner_lives_on_the_column_never_in_the_payload(self) -> None:
        owner = _as("owner-fl")
        pid, eid, rid = self._experiment_with_completed_round(owner)

        with _TestSession() as db:
            rows = db.query(GenericStore).filter(GenericStore.engine == "federated_compat").all()
        assert {(r.entity_type, r.entity_id) for r in rows} == {
            ("participant", pid),
            ("experiment", eid),
            ("round", rid),
        }
        for row in rows:
            assert row.user_id == "owner-fl"
            assert "owner-fl" not in row.data_json  # wire shape carries no owner

    def test_re_pointed_owner_column_folds_into_not_found(self) -> None:
        owner = _as("owner-fl")
        _, eid, _ = self._experiment_with_completed_round(owner)

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "federated_compat",
                    GenericStore.entity_type == "experiment",
                    GenericStore.entity_id == eid,
                )
                .one()
            )
            row.user_id = "mallory"
            db.commit()

        assert owner.get(f"{_V3}/experiments/{eid}").status_code == 404
        assert owner.get(f"{_V3}/experiments/{eid}/privacy").status_code == 404
        assert owner.get(f"{_V3}/experiments").json()["experiments"] == []

    def test_concurrent_updates_all_land(self, tmp_path: Path) -> None:
        engine = create_engine(sqlite_url_for_path(f"{tmp_path}/federated_compat.db"))
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        with session_factory() as db:
            store = ORMFederatedCompatStore(db=db)
            pids = [f"par_{i}" for i in range(8)]
            for pid in pids:
                store.register_participant(
                    "owner-fl",
                    {
                        "id": pid,
                        "node_name": pid,
                        "data_size": 1,
                        "status": "active",
                        "registered_at": "2026-07-16T00:00:00+00:00",
                    },
                )
            store.create_experiment(
                "owner-fl",
                {
                    "id": "exp_c",
                    "name": "C",
                    "model_type": "cnn",
                    "strategy": "fed_avg",
                    "privacy_mechanism": "gaussian",
                    "current_round": 0,
                    "participant_ids": pids,
                    "dp_budget": {
                        "epsilon": 1.0,
                        "delta": 1e-5,
                        "epsilon_spent": 0.0,
                        "remaining": 1.0,
                        "exhausted": False,
                    },
                    "created_at": "2026-07-16T00:00:00+00:00",
                },
            )
            rnd = store.start_round("owner-fl", "exp_c")
            assert rnd is not None
            rid = rnd["id"]

        def _submit(i: int) -> None:
            with session_factory() as db:
                assert ORMFederatedCompatStore(db=db).submit_update(
                    "owner-fl",
                    rid,
                    {
                        "participant_id": f"par_{i}",
                        "weights": {"w": float(i)},
                        "metrics": {},
                        "data_size": 1,
                        "submitted_at": "2026-07-16T00:00:01+00:00",
                    },
                )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_submit, range(8)))

        with session_factory() as db:
            stored = ORMFederatedCompatStore(db=db).get_round("owner-fl", rid)
        assert stored is not None
        assert len(stored["updates"]) == 8
