# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated round integrity
"""Check federation contracts through signed HTTP calls and durable session reads."""

import json
import math
import os
from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from fluctara.db.engine import get_session
from fluctara.db.models import GenericStore
from fluctara.federated.orm_registry import ORMFederatedRegistry
from fluctara.federated.refusals import FederatedUpdateShapeError
from fluctara.platform.auth import create_token, get_auth_secret

_BASE = "/api/v1/federated"
_PART = _BASE + "/participants"
_EXP = _BASE + "/experiments"
_ROUND = _BASE + "/rounds"
_UPDATE = {"protocol_id": "focus", "parameters": {"rate": 0.1}, "evs_score": 0.5}


@pytest.fixture
def operator(client: TestClient) -> Iterator[TestClient]:
    """Use the deployment allowlist and a signed bearer for a unique operator."""
    key = "FLUCTARA_OPERATOR_USERS"
    previous = {k: v for k, v in os.environ.items() if k == key}
    uid = uuid4().hex
    os.environ[key] = uid
    client.headers["Authorization"] = "Bearer " + create_token(uid, get_auth_secret())
    try:
        yield client
    finally:
        os.environ.pop(key)
        os.environ.update(previous)


def _open(client: TestClient) -> tuple[str, str, str, str]:
    """Open a two-member round and verify idempotent enrollment and roster visibility."""
    ids = [
        client.post(_PART, json={"display_name": name, "data_samples": 2}).json()["participant_id"]
        for name in ("A", "B")
    ]
    exp = client.post(_EXP, json={"name": "Trial"}).json()
    eid = exp["experiment_id"]
    assert exp in client.get(_EXP).json()["experiments"]
    assert client.post(f"{_EXP}/{eid}/rounds/start").status_code == 409
    for pid in [*ids, ids[0]]:
        assert client.post(f"{_EXP}/{eid}/join", params={"participant_id": pid}).status_code == 200
    assert client.get(f"{_EXP}/{eid}").json()["participants"] == ids
    assert client.get(f"{_BASE}/status").json()["active_nodes"] >= 2
    participant = client.get(f"{_PART}/{ids[0]}").json()
    assert participant in client.get(_PART).json()["participants"]
    rid = client.post(f"{_EXP}/{eid}/rounds/start").json()["round_id"]
    return eid, rid, ids[0], ids[1]


@pytest.mark.parametrize(
    ("url", "payload"),
    [
        (_PART, {"display_name": "   "}),
        (_PART, {"display_name": "Site", "data_samples": -1}),
        (_PART, {"display_name": "Site", "data_samples": 2**63}),
        (_PART, {"display_name": "Site", "data_samples": True}),
        (_EXP, {"name": "  "}),
        (_EXP, {"name": "Trial", "min_participants": 0}),
        (_EXP, {"name": "Trial", "min_participants": "2"}),
        (_BASE + "/aggregate", {"updates": [_UPDATE, {**_UPDATE, "protocol_id": "sleep"}]}),
        (_BASE + "/aggregate", {"updates": [{**_UPDATE, "evs_score": True}]}),
        (_BASE + "/aggregate", {"updates": [_UPDATE], "epsilon": True}),
        (_BASE + "/stats/private", {"values": [True]}),
    ],
)
def test_invalid_request(operator: TestClient, url: str, payload: dict[str, Any]) -> None:
    """Refuse malformed requests before writing any registry state or releasing data."""
    before = operator.get(_PART).json(), operator.get(_EXP).json()
    assert operator.post(url, json=payload).status_code == 422
    assert (operator.get(_PART).json(), operator.get(_EXP).json()) == before


@pytest.mark.parametrize(("samples", "weights"), [(-1, [2]), (True, [2]), (2, [False]), (2, ["3"])])
def test_invalid_submission(operator: TestClient, samples: int, weights: list[object]) -> None:
    """Keep the participant's one submission slot free after bad input."""
    _, rid, a, _ = _open(operator)
    url = f"{_ROUND}/{rid}"
    bad = {"participant_id": a, "weights": weights, "num_samples": samples}
    assert operator.post(url + "/submit", json=bad).status_code == 422
    assert operator.get(url).json()["submissions"] == []
    assert (
        operator.post(url + "/submit", json={"participant_id": a, "weights": [1]}).status_code
        == 200
    )


@pytest.mark.parametrize(("count", "expected"), [(0, 2.0), (3, 2.5)])
def test_weighted_history(operator: TestClient, count: int, expected: float) -> None:
    """Retain a finite result even when an intermediate product exceeds binary64."""
    eid, rid, a, b = _open(operator)
    url = f"{_ROUND}/{rid}"
    assert operator.post(url + "/aggregate").status_code == 400
    first = {"participant_id": a, "weights": [1.0, 1e308], "num_samples": int(count > 0)}
    assert operator.post(url + "/submit", json=first).status_code == 200
    assert operator.post(url + "/submit", json=first).status_code == 409
    assert operator.post(url + "/aggregate").status_code == 409
    assert (
        operator.post(url + "/submit", json={"participant_id": b, "weights": [1]}).status_code
        == 422
    )
    second = {"participant_id": b, "weights": [3.0, 1e308], "num_samples": count}
    assert operator.post(url + "/submit", json=second).status_code == 200
    result = operator.post(url + "/aggregate")
    assert result.status_code == 200
    assert result.json()["global_weights"] == [expected, 1e308]
    assert operator.post(url + "/aggregate").status_code == 409
    assert operator.post(url + "/submit", json=second).status_code == 409
    history = operator.get(f"{_EXP}/{eid}/history").json()["rounds"]
    assert history == [operator.get(url).json()]
    assert history[0]["global_weights"] == [expected, 1e308]
    assert operator.get(f"{_EXP}/{eid}/privacy").json()["rounds_apply_dp"] is False
    with get_session() as db:
        assert ORMFederatedRegistry(db).get_round(rid) == history[0]


def test_missing_and_revoked(operator: TestClient) -> None:
    """Keep absent records distinct from refused membership and quorum failures."""
    eid, rid, a, b = _open(operator)
    for path in (
        _PART + "/missing",
        _EXP + "/missing",
        _EXP + "/missing/history",
        _EXP + "/missing/privacy",
        _ROUND + "/missing",
    ):
        assert operator.get(path).status_code == 404
    assert operator.post(_PART + "/missing/revoke").status_code == 404
    assert operator.post(_EXP + "/missing/rounds/start").status_code == 404
    assert operator.post(_ROUND + "/missing/aggregate").status_code == 404
    for experiment, round_id, pid in [("missing", "missing", a), (eid, rid, "missing")]:
        assert (
            operator.post(f"{_EXP}/{experiment}/join", params={"participant_id": pid}).status_code
            == 404
        )
        assert (
            operator.post(
                f"{_ROUND}/{round_id}/submit", json={"participant_id": pid, "weights": [1]}
            ).status_code
            == 404
        )
    assert operator.post(f"{_PART}/{b}/revoke").status_code == 200
    assert operator.post(f"{_EXP}/{eid}/join", params={"participant_id": b}).status_code == 409
    assert (
        operator.post(
            f"{_ROUND}/{rid}/submit", json={"participant_id": b, "weights": [1]}
        ).status_code
        == 409
    )
    assert (
        operator.post(
            f"{_ROUND}/{rid}/submit", json={"participant_id": a, "weights": []}
        ).status_code
        == 422
    )


@pytest.mark.parametrize("mechanism", ["laplace", "gaussian"])
def test_private_releases(
    client: TestClient, mechanism: str, grant_biometrics: Callable[[str], None]
) -> None:
    """Check authenticated stateless releases independently of operator access."""
    grant_biometrics("test_user")
    body = {"mechanism": mechanism, "epsilon": 4}
    release = client.post(_BASE + "/aggregate", json={**body, "updates": [_UPDATE]}).json()
    assert release["protocol_id"] == "focus" and math.isfinite(release["parameters"]["rate"])
    response = client.post(_BASE + "/stats/private", json={**body, "values": [-5, 3]})
    stat = response.json()
    assert stat["sensitivity"] == 0.5 and math.isfinite(stat["mean"])
    assert client.get(_EXP).status_code == 403


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("aggregate", {"updates": []}),
        ("aggregate", {"updates": [_UPDATE], "clip_norm": 1e308}),
        ("stats/private", {"values": []}),
        ("stats/private", {"values": [1], "lower": 2}),
        ("stats/private", {"values": [1], "lower": -1e308, "upper": 1e308}),
        ("stats/private", {"values": [1], "mechanism": "gaussian", "epsilon": 501}),
        ("stats/private", {"values": [1, 2], "upper": 5e-324}),
    ],
)
def test_unavailable_release(
    client: TestClient, route: str, body: dict[str, Any], grant_biometrics: Callable[[str], None]
) -> None:
    """Reject a release with no data or no representable noise calibration."""
    grant_biometrics("test_user")
    assert client.post(f"{_BASE}/{route}", json=body).status_code == 400


def test_registry_rejects_invalid_direct_inputs() -> None:
    """Apply the same numerical constraints to direct persistent registry writes."""
    with get_session() as db:
        registry = ORMFederatedRegistry(db)
        with pytest.raises(ValueError, match="sample count"):
            registry.create_participant("local", "Clinic", -1)
        with pytest.raises(ValueError, match="minimum"):
            registry.create_experiment("Study", 0)
        pid = registry.create_participant("local", "A", 2)["participant_id"]
        eid = registry.create_experiment("Study", 1)["experiment_id"]
        registry.join_experiment(eid, pid)
        rnd = registry.start_round(eid)
        assert rnd
        rid = rnd["round_id"]
        with pytest.raises(FederatedUpdateShapeError, match="sample count"):
            registry.submit_update(rid, pid, [1.0], -1)
        with pytest.raises(FederatedUpdateShapeError, match="finite"):
            registry.submit_update(rid, pid, [float("inf")], 1)
        assert registry.get_round(rid) == rnd


@pytest.mark.parametrize("corruption", [{"num_samples": -1}, {"weights": [1, 2]}])
def test_legacy_round_integrity(operator: TestClient, corruption: dict[str, Any]) -> None:
    """Reject malformed stored updates and orphaned rounds without marking either complete."""
    eid, rid, a, b = _open(operator)
    url = f"{_ROUND}/{rid}"
    for pid in [a, b]:
        assert (
            operator.post(url + "/submit", json={"participant_id": pid, "weights": [1]}).status_code
            == 200
        )
    stored = operator.get(url).json()
    stored["submissions"][0].update(corruption)
    with get_session() as db:
        row = (
            db.query(GenericStore)
            .filter_by(engine="federated", entity_type="round", entity_id=rid)
            .one()
        )
        row.data_json = json.dumps(stored)
        db.commit()
    assert operator.post(url + "/aggregate").status_code == 409
    assert operator.get(url).json() == stored
    with get_session() as db:
        experiment = (
            db.query(GenericStore)
            .filter_by(engine="federated", entity_type="experiment", entity_id=eid)
            .one()
        )
        db.delete(experiment)
        db.commit()
    assert operator.post(url + "/aggregate").status_code == 409
    assert operator.get(url).json() == stored


def test_revoked_submission_does_not_count(operator: TestClient) -> None:
    """Remove the contribution of a participant revoked before closing a round."""
    _, rid, a, b = _open(operator)
    url = f"{_ROUND}/{rid}"
    for pid in [a, b]:
        assert (
            operator.post(url + "/submit", json={"participant_id": pid, "weights": [2]}).status_code
            == 200
        )
    assert operator.post(f"{_PART}/{b}/revoke").status_code == 200
    assert operator.post(url + "/aggregate").status_code == 409
    assert operator.get(url).json()["aggregated"] is False


def test_submission_reads_only_one_participant() -> None:
    """Count real participant reads while submitting to a multi-site experiment."""
    with get_session() as db:
        registry = ORMFederatedRegistry(db)
        eid = registry.create_experiment("Distributed", 3)["experiment_id"]
        ids = [registry.create_participant("local", str(i), 1)["participant_id"] for i in range(4)]
        for pid in ids:
            registry.join_experiment(eid, pid)
        rnd = registry.start_round(eid)
        assert rnd
        rid = rnd["round_id"]
        connection = db.get_bind()
        reads: list[str] = []

        def record(
            _conn: Any, _cursor: Any, statement: str, parameters: Any, _context: Any, _many: bool
        ) -> None:
            """Count queries that select a participant by its identifier."""
            bound = parameters.values() if isinstance(parameters, dict) else parameters
            if statement.startswith("SELECT") and "participant" in bound:
                reads.append(statement)

        event.listen(connection, "before_cursor_execute", record)
        try:
            assert registry.submit_update(rid, ids[0], [1e308], 1)
        finally:
            event.remove(connection, "before_cursor_execute", record)
        assert len(reads) == 1
        for pid, value, count in zip(ids[1:], [1.0, -1e308, 77.0], [1, 1, 0], strict=True):
            assert registry.submit_update(rid, pid, [value], count)
        result = registry.aggregate_round(rid)
        assert result and result["global_weights"] == [1 / 3]
