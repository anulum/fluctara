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
ragged-dimension guard, no-submissions -> 400), the privacy report and the
differentially-private statistic (``epsilon <= 0`` disables noise, making the
mean exact; empty values -> 400), plus every 404 branch and the auth contract
(no exempt prefix -> 401 anonymous). The Rust-backed ``/aggregate`` route is
pinned on both sides of its optional-import boundary with a deterministic
``sys.modules`` stub (R37 precedent) — present (result marshalling and the
failed-aggregation body) and absent (error body).

The surface is operator-shaped (participants, experiments and rounds carry no
membership/role gate); the architectural BFLA finding is queued with the
operator-surface role layer (partners/global/federated/monitoring, E2E ledger)
and pinned here by a ``strict`` xfail that fires the moment a role model lands.
Engine-level federated logic lives in ``tests/unit/test_federated.py``; this
file pins the HTTP route contract.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.federated as fed
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    """Each test starts from empty module-global stores."""
    fed._participants.clear()
    fed._experiments.clear()
    fed._rounds.clear()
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

    @pytest.mark.xfail(
        strict=True,
        reason="operator-surface BFLA (E2E ledger queue: partners/global/federated/monitoring): "
        "any authenticated caller may revoke any participant until a role/membership "
        "model lands; this pin fires the moment it does",
    )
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

    def test_privacy_report_body(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        assert alice.get(f"/api/v1/federated/experiments/{eid}/privacy").json() == {
            "experiment_id": eid,
            "privacy_budget_used": 0.5,
            "epsilon_remaining": 0.5,
            "mechanism": "Laplace",
        }


class TestRoundsAndFedAvg:
    def _round(self, client: TestClient, eid: str) -> str:
        r = client.post(f"/api/v1/federated/experiments/{eid}/rounds/start")
        assert r.status_code == 200, r.text
        return str(r.json()["round_id"])

    def test_start_round_registers_on_experiment(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        rid = self._round(alice, eid)
        body = alice.get(f"/api/v1/federated/rounds/{rid}").json()
        assert body == {
            "round_id": rid,
            "experiment_id": eid,
            "submissions": [],
            "aggregated": False,
            "global_weights": None,
        }
        assert alice.get(f"/api/v1/federated/experiments/{eid}").json()["rounds"] == [rid]

    def test_submit_records_update(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        rid = self._round(alice, eid)
        pid = _participant(alice, samples=5)
        r = alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pid, "weights": [0.1, 0.2], "num_samples": 5},
        )
        assert r.status_code == 200
        assert r.json() == {"submitted": True, "round_id": rid}
        subs = alice.get(f"/api/v1/federated/rounds/{rid}").json()["submissions"]
        assert subs == [{"participant_id": pid, "weights": [0.1, 0.2], "num_samples": 5}]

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
        rid = self._round(alice, eid)
        pa = _participant(alice, "A", 5)
        pb = _participant(alice, "B", 15)
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pa, "weights": [0.1, 0.2], "num_samples": 5},
        )
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pb, "weights": [0.3, 0.4], "num_samples": 15},
        )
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
        rid = self._round(alice, eid)
        pa = _participant(alice, "A")
        pb = _participant(alice, "B")
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pa, "weights": [1.0], "num_samples": 0},
        )
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pb, "weights": [3.0], "num_samples": 0},
        )
        r = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.status_code == 200
        assert r.json()["global_weights"] == pytest.approx([2.0])

    def test_fedavg_ragged_submission_contributes_only_its_dims(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        rid = self._round(alice, eid)
        pa = _participant(alice, "A")
        pb = _participant(alice, "B")
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pa, "weights": [1.0, 1.0], "num_samples": 0},
        )
        alice.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": pb, "weights": [3.0], "num_samples": 0},
        )
        r = alice.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.status_code == 200
        # dim taken from the first submission; the shorter one adds nothing to dim 2.
        assert r.json()["global_weights"] == pytest.approx([2.0, 0.5])

    def test_aggregate_without_submissions_is_400(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        rid = self._round(alice, eid)
        assert alice.post(f"/api/v1/federated/rounds/{rid}/aggregate").status_code == 400

    def test_aggregate_and_get_missing_round_are_404(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.post("/api/v1/federated/rounds/nope/aggregate").status_code == 404
        assert alice.get("/api/v1/federated/rounds/nope").status_code == 404

    def test_history_returns_round_records(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        eid = _experiment(alice)
        rid = self._round(alice, eid)
        hist = alice.get(f"/api/v1/federated/experiments/{eid}/history").json()
        assert hist["experiment_id"] == eid
        assert [r["round_id"] for r in hist["rounds"]] == [rid]


class TestRustAggregateBoundary:
    """Both sides of the optional-import boundary, deterministic (R37 precedent)."""

    def test_aggregate_marshals_rust_result(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Weights:
            def __init__(self, protocol_id: str, parameters: dict[str, float], evs: float) -> None:
                self.protocol_id = protocol_id
                self.parameters = parameters
                self.evs_score = evs

        class _Aggregator:
            def __init__(self, epsilon: float) -> None:
                self.epsilon = epsilon

            def aggregate(self, updates: list[_Weights]) -> _Weights:
                return _Weights("proto-x", {"a": 1.5}, 0.75)

        stub = types.ModuleType("fluctara_engine")
        stub.RustFederatedAggregator = _Aggregator  # type: ignore[attr-defined]
        stub.RustProtocolWeights = _Weights  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "fluctara_engine", stub)
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/aggregate",
            json={
                "updates": [{"protocol_id": "p1", "parameters": {"a": 1.0}, "evs_score": 0.5}],
                "epsilon": 1.0,
            },
        )
        assert r.status_code == 200
        assert r.json() == {"protocol_id": "proto-x", "parameters": {"a": 1.5}, "avg_evs": 0.75}

    def test_aggregate_reports_failed_aggregation(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Weights:
            def __init__(self, protocol_id: str, parameters: dict[str, float], evs: float) -> None:
                pass

        class _Aggregator:
            def __init__(self, epsilon: float) -> None:
                pass

            def aggregate(self, updates: list[_Weights]) -> None:
                return None

        stub = types.ModuleType("fluctara_engine")
        stub.RustFederatedAggregator = _Aggregator  # type: ignore[attr-defined]
        stub.RustProtocolWeights = _Weights  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "fluctara_engine", stub)
        alice = _as(app, "alice-fed")
        r = alice.post("/api/v1/federated/aggregate", json={"updates": []})
        assert r.status_code == 200
        assert r.json() == {"error": "Aggregation failed"}

    def test_aggregate_rust_absent_reports_error(
        self, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A None entry forces `import fluctara_engine` to raise ImportError
        # deterministically, whether or not the Rust wheel is built.
        monkeypatch.setitem(sys.modules, "fluctara_engine", None)
        alice = _as(app, "alice-fed")
        r = alice.post("/api/v1/federated/aggregate", json={"updates": []})
        assert r.status_code == 200
        assert r.json() == {"error": "Rust engine not available"}


class TestStatusAndPrivateStats:
    def test_status_body(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        assert alice.get("/api/v1/federated/status").json() == {
            "algorithm": "FedAvg",
            "privacy": "Differential Privacy (DP)",
            "active_nodes": 42,
        }

    def test_private_stat_zero_epsilon_is_noiseless_exact_mean(self, app: FastAPI) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [1.0, 2.0, 3.0], "epsilon": 0.0},
        )
        assert r.status_code == 200
        assert r.json() == {"mean": 2.0, "epsilon": 0.0, "n": 3}

    def test_private_stat_positive_epsilon_adds_noise_but_keeps_contract(
        self, app: FastAPI
    ) -> None:
        alice = _as(app, "alice-fed")
        r = alice.post(
            "/api/v1/federated/stats/private",
            json={"values": [1.0, 2.0, 3.0], "epsilon": 1.0},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["epsilon"] == 1.0
        assert body["n"] == 3
        assert isinstance(body["mean"], float)

    def test_private_stat_empty_values_is_400(self, app: FastAPI) -> None:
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
