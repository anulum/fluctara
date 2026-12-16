# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/federated`` route module.

Drives the real federated-learning HTTP surface through ``TestClient`` (no
mocks of the route or its stores): participant registration bound to the bearer
token (a client-sent ``user_id`` body key is ignored — identity is never
client-asserted), the experiment/round lifecycle, the FedAvg aggregation
contract (sample-weighted mean, the zero-sample unweighted fallback, the
ragged-dimension guard, no-submissions -> 400), the honest privacy report
(rounds on this surface do NOT apply DP and the report says so — the former
hardcoded "Laplace, 0.5 spent" body was fabrication), and the two real DP
releases: ``/aggregate`` (DP-FedAvg via ``fluctara.federated.aggregation``,
Rust or the identical Python floor — the noise assertions are calibration
bounds computed from ``fluctara.dp``, so they hold under either backend) and
``/stats/private`` (clamped-mean release; ``epsilon <= 0`` is now rejected at
validation — a "private" endpoint must not have a no-privacy mode). Plus every
404 branch and the auth contract (no exempt prefix -> 401 anonymous).

Shared deployment state now requires the existing verified-JWT operator role.
The foreign-account regression is a mandatory passing authorisation test.
Engine-level federated logic lives in ``tests/unit/test_federated.py``; this
file pins the HTTP route contract.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara import dp
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.federated.orm_registry import ORMFederatedRegistry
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
def app() -> FastAPI:
    return _app


@pytest.fixture(autouse=True)
def reset_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts from an empty store (fresh schema per test)."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "alice-fed")
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(app: FastAPI, uid: str) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _participant(client: TestClient, name: str = "Node A", samples: int = 0) -> str:
    r = client.post(
        "/api/v1/federated/participants",
        json={"display_name": name, "data_samples": samples},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["participant_id"])


def _experiment(client: TestClient, name: str = "Exp") -> str:
    r = client.post("/api/v1/federated/experiments", json={"name": name})
    assert r.status_code == 200, r.text
    return str(r.json()["experiment_id"])


class TestParticipants:
    def test_create_binds_identity_to_token_and_ignores_client_user_id(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/participants",
            # A forged user_id body key must be ignored: identity comes from the token.
            json={"user_id": "someone-else", "display_name": "Node A", "data_samples": 10},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "alice-fed"
        assert body["display_name"] == "Node A"
        assert body["data_samples"] == 10
        assert body["revoked"] is False
        assert len(body["participant_id"]) == 12

    def test_list_and_get_return_the_registered_record(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        pid = _participant(alice, "Node A", 10)
        listed = alice.get("/api/v1/federated/participants").json()["participants"]
        assert [p["participant_id"] for p in listed] == [pid]
        got = alice.get(f"/api/v1/federated/participants/{pid}")
        assert got.status_code == 200
        assert got.json() == listed[0]

    def test_revoke_marks_the_record(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        pid = _participant(alice)
        r = alice.post(f"/api/v1/federated/participants/{pid}/revoke")
        assert r.status_code == 200
        assert r.json() == {"revoked": True, "participant_id": pid}
        assert alice.get(f"/api/v1/federated/participants/{pid}").json()["revoked"] is True

    def test_get_and_revoke_missing_are_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.get("/api/v1/federated/participants/nope").status_code == 404
        assert alice.post("/api/v1/federated/participants/nope/revoke").status_code == 404

    def test_foreign_revoke_should_be_denied(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        pid = _participant(alice)
        bob = _as(app, "bob-fed")
        assert bob.post(f"/api/v1/federated/participants/{pid}/revoke").status_code in (403, 404)


class TestExperimentLifecycle:
    def test_create_get_list_exact_body(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/experiments", json={"name": "Trial", "min_participants": 3}
        )
        assert r.status_code == 200
        eid = r.json()["experiment_id"]
        assert r.json() == {
            "experiment_id": eid,
            "name": "Trial",
            "min_participants": 3,
            "participants": [],
            "rounds": [],
            "status": "created",
            "created_at": r.json()["created_at"],
        }
        assert alice.get(f"/api/v1/federated/experiments/{eid}").json() == r.json()
        listed = alice.get("/api/v1/federated/experiments").json()["experiments"]
        assert [e["experiment_id"] for e in listed] == [eid]

    def test_join_records_participant(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pid = _participant(alice)
        r = alice.post(f"/api/v1/federated/experiments/{eid}/join?participant_id={pid}")
        assert r.status_code == 200
        assert r.json() == {"joined": True, "experiment_id": eid}
        assert alice.get(f"/api/v1/federated/experiments/{eid}").json()["participants"] == [pid]

    def test_join_vanishing_experiment_mid_append_is_404(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Both gates pass, then the experiment vanishes before the atomic
        # append lands — the route folds the race into the same 404.
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pid = _participant(alice)
        monkeypatch.setattr(ORMFederatedRegistry, "join_experiment", lambda self, *a: None)
        r = alice.post(f"/api/v1/federated/experiments/{eid}/join?participant_id={pid}")
        assert r.status_code == 404

    def test_join_missing_experiment_or_participant_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        pid = _participant(alice)
        assert (
            alice.post(f"/api/v1/federated/experiments/nope/join?participant_id={pid}").status_code
            == 404
        )
        eid = _experiment(alice)
        assert (
            alice.post(f"/api/v1/federated/experiments/{eid}/join?participant_id=nope").status_code
            == 404
        )

    def test_experiment_missing_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.get("/api/v1/federated/experiments/nope").status_code == 404
        assert alice.post("/api/v1/federated/experiments/nope/rounds/start").status_code == 404
        assert alice.get("/api/v1/federated/experiments/nope/history").status_code == 404
        assert alice.get("/api/v1/federated/experiments/nope/privacy").status_code == 404

    def test_privacy_report_is_honest_about_no_dp_rounds(self, app: FastAPI) -> None:
        # Rounds on this surface aggregate WITHOUT DP; the report must say so
        # (the former body fabricated a half-spent Laplace budget).
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        assert alice.get(f"/api/v1/federated/experiments/{eid}/privacy").json() == {
            "experiment_id": eid,
            "mechanism": "none",
            "epsilon_spent": 0.0,
            "rounds_apply_dp": False,
            "dp_endpoints": [
                "/api/v1/federated/aggregate",
                "/api/v1/federated/stats/private",
            ],
        }


class TestRoundsAndFedAvg:
    def _members(self, client: TestClient, eid: str, *samples: int) -> list[str]:
        """Register one participant per sample count and join each to ``eid``."""
        pids: list[str] = []
        for index, count in enumerate(samples):
            pid = _participant(client, f"Node {index}", count)
            joined = client.post(
                f"/api/v1/federated/experiments/{eid}/join", params={"participant_id": pid}
            )
            assert joined.status_code == 200, joined.text
            pids.append(pid)
        return pids

    def _round(self, client: TestClient, eid: str) -> str:
        r = client.post(f"/api/v1/federated/experiments/{eid}/rounds/start")
        assert r.status_code == 200, r.text
        return str(r.json()["round_id"])

    def _submit(
        self, client: TestClient, rid: str, pid: str, weights: list[float], samples: int = 0
    ) -> int:
        response = client.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pid, "weights": weights, "num_samples": samples},
        )
        return int(response.status_code)

    def test_start_round_registers_on_experiment(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        body = alice.get(f"/api/v1/federated/rounds/{rid}").json()
        assert body == {
            "round_id": rid,
            "experiment_id": eid,
            "submissions": [],
            "aggregated": False,
            "global_weights": None,
            "started_at": body["started_at"],
        }
        assert alice.get(f"/api/v1/federated/experiments/{eid}").json()["rounds"] == [rid]

    def test_submit_records_update(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pid, _other = self._members(alice, eid, 5, 0)
        rid = self._round(alice, eid)
        r = alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pid, "weights": [0.1, 0.2], "num_samples": 5},
        )
        assert r.status_code == 200
        assert r.json() == {"submitted": True, "round_id": rid}
        subs = alice.get(f"/api/v1/federated/rounds/{rid}").json()["submissions"]
        assert subs == [{"participant_id": pid, "weights": [0.1, 0.2], "num_samples": 5}]

    def test_submit_vanishing_round_mid_append_is_404(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Both gates pass, then the round vanishes before the atomic append
        # lands — the route folds the race into the same 404.
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pid, _other = self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        monkeypatch.setattr(ORMFederatedRegistry, "submit_update", lambda self, *a: None)
        r = alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pid, "weights": [0.1]},
        )
        assert r.status_code == 404

    def test_submit_missing_round_or_participant_is_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        pid = _participant(alice)
        assert (
            alice.post(
                "/api/v1/federated/rounds/nope/submit",
                json={"participant_id": pid, "weights": [0.1]},
            ).status_code
            == 404
        )
        eid = _experiment(alice)
        self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        assert (
            alice.post(
                f"/api/v1/federated/rounds/{rid}/submit",
                json={"participant_id": "nope", "weights": [0.1]},
            ).status_code
            == 404
        )

    def test_fedavg_is_sample_weighted(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pa, pb = self._members(alice, eid, 5, 15)
        rid = self._round(alice, eid)
        assert self._submit(alice, rid, pa, [0.1, 0.2], 5) == 200
        assert self._submit(alice, rid, pb, [0.3, 0.4], 15) == 200
        r = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.status_code == 200
        # global = Σ(n_k · w_k) / Σ(n_k) = ([0.5+4.5]/20, [1.0+6.0]/20)
        assert r.json()["global_weights"] == pytest.approx([0.25, 0.35])
        after = alice.get(f"/api/v1/federated/rounds/{rid}").json()
        assert after["aggregated"] is True
        assert after["global_weights"] == pytest.approx([0.25, 0.35])

    def test_fedavg_zero_samples_falls_back_to_unweighted_mean(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pa, pb = self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        assert self._submit(alice, rid, pa, [1.0]) == 200
        assert self._submit(alice, rid, pb, [3.0]) == 200
        r = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.status_code == 200
        assert r.json()["global_weights"] == pytest.approx([2.0])

    def test_a_ragged_update_is_refused(self, app: FastAPI) -> None:
        """A ragged update is refused."""
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pa, pb = self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        assert self._submit(alice, rid, pa, [1.0, 1.0]) == 200
        refused = alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pb, "weights": [3.0], "num_samples": 0},
        )
        assert refused.status_code == 422
        assert refused.json() == {"detail": "round updates have 2 weights"}
        assert self._submit(alice, rid, pb, []) == 422

    def test_aggregate_without_submissions_is_400(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        assert alice.post(f"/api/v1/federated/rounds/{rid}/aggregate").status_code == 400

    def test_aggregate_and_get_missing_round_are_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.post("/api/v1/federated/rounds/nope/aggregate").status_code == 404
        assert alice.get("/api/v1/federated/rounds/nope").status_code == 404

    def test_history_returns_round_records(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        self._members(alice, eid, 0, 0)
        rid = self._round(alice, eid)
        hist = alice.get(f"/api/v1/federated/experiments/{eid}/history").json()
        assert hist["experiment_id"] == eid
        assert [r["round_id"] for r in hist["rounds"]] == [rid]


class TestMembershipRevocationAndQuorum:
    """Revocation ends a participant's part in rounds; no round runs below its quorum."""

    _rounds = TestRoundsAndFedAvg()

    def test_a_round_needs_min_participants_active_members(self, app: FastAPI) -> None:
        """A round needs min participants active members."""
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        refused = alice.post(f"/api/v1/federated/experiments/{eid}/rounds/start")
        assert refused.status_code == 409
        assert refused.json() == {"detail": "experiment has 0 active members; a round needs 2"}
        pa, _pb = self._rounds._members(alice, eid, 0, 0)
        assert alice.post(f"/api/v1/federated/participants/{pa}/revoke").status_code == 200
        assert alice.post(f"/api/v1/federated/experiments/{eid}/rounds/start").status_code == 409

    def test_a_repeated_join_is_listed_once_and_a_revoked_participant_cannot_join(
        self, app: FastAPI
    ) -> None:
        """A repeated join is listed once and a revoked participant cannot join."""
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        (pa,) = self._rounds._members(alice, eid, 0)
        again = alice.post(
            f"/api/v1/federated/experiments/{eid}/join", params={"participant_id": pa}
        )
        assert again.status_code == 200
        assert alice.get(f"/api/v1/federated/experiments/{eid}").json()["participants"] == [pa]
        pb = _participant(alice, "B")
        alice.post(f"/api/v1/federated/participants/{pb}/revoke")
        refused = alice.post(
            f"/api/v1/federated/experiments/{eid}/join", params={"participant_id": pb}
        )
        assert refused.status_code == 409
        assert refused.json() == {"detail": "participant is revoked"}

    def test_only_active_members_submit_once_each(self, app: FastAPI) -> None:
        """Only active members submit once each."""
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pa, pb = self._rounds._members(alice, eid, 0, 0)
        rid = self._rounds._round(alice, eid)
        outsider = _participant(alice, "Outsider")
        assert self._rounds._submit(alice, rid, outsider, [1.0]) == 409
        assert self._rounds._submit(alice, rid, pa, [1.0]) == 200
        assert self._rounds._submit(alice, rid, pa, [1.0]) == 409
        alice.post(f"/api/v1/federated/participants/{pb}/revoke")
        assert self._rounds._submit(alice, rid, pb, [1.0]) == 409

    def test_revoked_updates_leave_the_aggregate_and_quorum_holds(self, app: FastAPI) -> None:
        """Revoked updates leave the aggregate and quorum holds."""
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        pa, pb, pc = self._rounds._members(alice, eid, 0, 0, 0)
        rid = self._rounds._round(alice, eid)
        assert self._rounds._submit(alice, rid, pa, [1.0]) == 200
        assert self._rounds._submit(alice, rid, pb, [100.0]) == 200
        alice.post(f"/api/v1/federated/participants/{pb}/revoke")
        below = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert below.status_code == 409
        assert below.json() == {
            "detail": "round has 1 updates from active members; aggregation needs 2"
        }
        assert self._rounds._submit(alice, rid, pc, [3.0]) == 200
        released = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert released.status_code == 200
        assert released.json()["global_weights"] == pytest.approx([2.0])  # pb's 100 left out
        assert alice.post(f"/api/v1/federated/rounds/{rid}/aggregate").status_code == 409
        assert self._rounds._submit(alice, rid, pc, [3.0]) == 409


def test_the_registry_answers_none_for_a_submit_to_a_missing_round() -> None:
    """The registry answers None for a submit to a missing round."""
    assert ORMFederatedRegistry().submit_update("nope", "pid", [1.0], 1) is None


class TestDpAggregate:
    """The DP-FedAvg release through the real backend (Rust or Python floor).

    Noise assertions are calibration bounds computed from ``fluctara.dp``:
    with ε = 400 the per-coordinate noise is tiny, so a 40·b (Laplace) or
    8·σ (Gaussian) window is astronomically unlikely to be exceeded
    (P < 1e-13) while still proving the released value tracks the clipped
    uniform mean. The optional-import boundary itself is unit-pinned in
    ``tests/unit/test_federated_aggregation.py``.
    """

    _UPDATES = [
        {"protocol_id": "p1", "parameters": {"a": 0.2}, "evs_score": 0.5},
        {"protocol_id": "p1", "parameters": {"a": 0.4}, "evs_score": 0.5},
    ]

    def test_laplace_release_tracks_the_clipped_uniform_mean(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={"updates": self._UPDATES, "epsilon": 400.0, "mechanism": "laplace"},
        )
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"protocol_id", "parameters", "avg_evs", "mechanism", "epsilon"}
        assert body["protocol_id"] == "p1"
        assert body["mechanism"] == "laplace"
        assert body["epsilon"] == 400.0
        # C = 1, n = 2 → Δ₁ = (2C + 1)/n = 1.5, b = Δ₁/400.
        b = dp.laplace_scale(400.0, 1.5)
        assert abs(body["parameters"]["a"] - 0.3) < 40.0 * b
        assert abs(body["avg_evs"] - 0.5) < 40.0 * b
        assert 0.0 <= body["avg_evs"] <= 1.0

    def test_gaussian_release_tracks_the_clipped_uniform_mean(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={"updates": self._UPDATES, "epsilon": 400.0, "mechanism": "gaussian"},
        )
        assert r.status_code == 200
        body = r.json()
        sigma = dp.analytic_gaussian_sigma(400.0, 1e-5, math.sqrt(5.0) / 2.0)
        assert abs(body["parameters"]["a"] - 0.3) < 8.0 * sigma
        assert body["mechanism"] == "gaussian"

    def test_clipping_bounds_a_hostile_update(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        # A 1e9 parameter must not drag the release beyond the clip ball:
        # each clipped vector has |a| <= 1, so the mean lies in [-1, 1].
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={
                "updates": [
                    {"protocol_id": "p1", "parameters": {"a": 0.2}, "evs_score": 0.5},
                    {"protocol_id": "p1", "parameters": {"a": 1e9}, "evs_score": 0.5},
                ],
                "epsilon": 400.0,
                "mechanism": "laplace",
            },
        )
        assert r.status_code == 200
        b = dp.laplace_scale(400.0, 1.5)
        assert abs(r.json()["parameters"]["a"]) <= 1.0 + 40.0 * b

    def test_aggregate_empty_updates_is_400(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.post("/api/v1/federated/aggregate", json={"updates": []}).status_code == 400

    def test_aggregate_rejects_a_zero_epsilon(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={"updates": self._UPDATES, "epsilon": 0.0},
        )
        assert r.status_code == 422

    def test_aggregate_rejects_an_unknown_mechanism(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={"updates": self._UPDATES, "mechanism": "exponential"},
        )
        assert r.status_code == 422


class TestStatusAndPrivateStats:
    def test_status_reports_the_real_participant_count(self, app: FastAPI) -> None:
        # The former body hardcoded "active_nodes": 42 with no participants.
        alice = _as(app, "alice-fed")
        assert alice.get("/api/v1/federated/status").json() == {
            "algorithm": "FedAvg",
            "dp_mechanisms": ["laplace", "gaussian"],
            "active_nodes": 0,
        }
        pid = _participant(alice, "Node A")
        _participant(alice, "Node B")
        assert alice.get("/api/v1/federated/status").json()["active_nodes"] == 2
        alice.post(f"/api/v1/federated/participants/{pid}/revoke")
        assert alice.get("/api/v1/federated/status").json()["active_nodes"] == 1

    def test_private_stat_zero_epsilon_is_rejected(self, app: FastAPI) -> None:
        # ε = 0 used to return the exact mean — a full disclosure from an
        # endpoint whose name promises privacy. It is now a validation error.
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [1.0, 2.0, 3.0], "epsilon": 0.0},
        )
        assert r.status_code == 422

    def test_private_stat_releases_the_clamped_noised_mean_only(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [0.2, 0.4, 0.6], "epsilon": 400.0, "mechanism": "laplace"},
        )
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"mean", "epsilon", "n", "mechanism", "sensitivity"}
        assert body["n"] == 3
        assert body["sensitivity"] == pytest.approx(1.0 / 3.0)
        # b = Δ/ε; a 40·b window fails with probability e⁻⁴⁰.
        b = dp.laplace_scale(400.0, 1.0 / 3.0)
        assert abs(body["mean"] - 0.4) < 40.0 * b

    def test_private_stat_clamps_values_into_the_declared_bounds(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        # [5.0, -3.0] clamps to [1.0, 0.0] under the default [0, 1] bounds —
        # without the clamp no finite sensitivity (and no guarantee) exists.
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [5.0, -3.0], "epsilon": 400.0, "mechanism": "laplace"},
        )
        assert r.status_code == 200
        b = dp.laplace_scale(400.0, 0.5)
        assert abs(r.json()["mean"] - 0.5) < 40.0 * b

    def test_private_stat_gaussian_mechanism(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [0.2, 0.6], "epsilon": 400.0, "mechanism": "gaussian"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mechanism"] == "gaussian"
        sigma = dp.analytic_gaussian_sigma(400.0, 1e-5, 0.5)
        assert abs(body["mean"] - 0.4) < 8.0 * sigma

    def test_private_stat_invalid_bounds_are_400(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [0.5], "lower": 1.0, "upper": 0.0},
        )
        assert r.status_code == 400

    def test_private_stat_empty_values_is_400(
        self, app: FastAPI, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fed")
        alice = _as(app, "alice-fed")
        r = alice.post("/api/v1/federated/stats/private", json={"values": []})
        assert r.status_code == 400


class TestAuthContract:
    def test_routes_require_a_token(self, app: FastAPI) -> None:
        anon = TestClient(app)
        assert anon.get("/api/v1/federated/status").status_code == 401
        assert anon.get("/api/v1/federated/participants").status_code == 401
        assert (
            anon.post("/api/v1/federated/participants", json={"display_name": "Node"}).status_code
            == 401
        )
        assert anon.post("/api/v1/federated/experiments", json={"name": "E"}).status_code == 401
        assert (
            anon.post("/api/v1/federated/stats/private", json={"values": [1.0]}).status_code == 401
        )
