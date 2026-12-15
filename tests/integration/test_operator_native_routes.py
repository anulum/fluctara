# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native Operator Route Authorisation Tests
"""Exercise verified-JWT operator gates through the real shared-state HTTP surface."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

STATEFUL = [
    ("GET", "/api/v1/federated/status"),
    ("POST", "/api/v1/federated/participants"),
    ("GET", "/api/v1/federated/participants"),
    ("GET", "/api/v1/federated/participants/missing"),
    ("POST", "/api/v1/federated/participants/missing/revoke"),
    ("POST", "/api/v1/federated/experiments"),
    ("GET", "/api/v1/federated/experiments"),
    ("GET", "/api/v1/federated/experiments/missing"),
    ("POST", "/api/v1/federated/experiments/missing/join"),
    ("POST", "/api/v1/federated/experiments/missing/rounds/start"),
    ("POST", "/api/v1/federated/rounds/missing/submit"),
    ("POST", "/api/v1/federated/rounds/missing/aggregate"),
    ("GET", "/api/v1/federated/rounds/missing"),
    ("GET", "/api/v1/federated/experiments/missing/history"),
    ("GET", "/api/v1/federated/experiments/missing/privacy"),
    ("POST", "/api/v1/hub/partners"),
    ("GET", "/api/v1/hub/partners"),
    ("GET", "/api/v1/hub/partners/missing"),
    ("PATCH", "/api/v1/hub/partners/missing/tier"),
    ("POST", "/api/v1/hub/webhooks"),
    ("GET", "/api/v1/hub/webhooks/missing"),
    ("DELETE", "/api/v1/hub/webhooks/missing"),
    ("POST", "/api/v1/researchcollab/dsa"),
    ("GET", "/api/v1/researchcollab/dsa"),
    ("GET", "/api/v1/researchcollab/dsa/missing"),
    ("POST", "/api/v1/researchcollab/dsa/missing/activate"),
    ("POST", "/api/v1/researchcollab/dsa/missing/revoke"),
    ("POST", "/api/v1/researchcollab/access"),
    ("POST", "/api/v1/researchcollab/access/missing/review"),
    ("GET", "/api/v1/researchcollab/access"),
    ("POST", "/api/v1/researchcollab/studies/missing/comments"),
    ("GET", "/api/v1/researchcollab/studies/missing/comments"),
    ("GET", "/api/v1/researchcollab/studies/missing/comments/missing/thread"),
    ("POST", "/api/v1/researchcollab/datasets/missing/versions"),
    ("GET", "/api/v1/researchcollab/datasets/missing/versions"),
    ("GET", "/api/v1/researchcollab/datasets/missing/versions/missing"),
    ("POST", "/api/v1/researchcollab/sites"),
    ("GET", "/api/v1/researchcollab/sites"),
    ("GET", "/api/v1/researchcollab/sites/missing"),
    ("PATCH", "/api/v1/researchcollab/sites/missing/status"),
    ("PATCH", "/api/v1/researchcollab/sites/missing/enrollment"),
    ("GET", "/api/v1/researchcollab/activity"),
]


@pytest.fixture(scope="module")
def operator_app() -> Iterator[FastAPI]:
    """Serve actual routers and role resolution with an isolated real relational store."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)

    def sessions() -> Iterator[Session]:
        """Provide actual database sessions without overriding authentication or roles."""
        with Session(engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = sessions
    yield app
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.mark.parametrize(("method", "path"), STATEFUL)
@pytest.mark.parametrize("identity", ["anonymous", "ordinary", "forged_role"])
def test_shared_state_requires_verified_operator(
    operator_app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    identity: str,
) -> None:
    """Every shared read/write rejects anonymous, ordinary and header-forged callers."""
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "approved-native-operator")
    headers: dict[str, str] = {}
    if identity != "anonymous":
        headers["Authorization"] = f"Bearer {create_token('ordinary-native-user', _AUTH_SECRET)}"
    if identity == "forged_role":
        headers.update({"X-Operator": "true", "X-User-Role": "operator"})
    client = TestClient(operator_app)
    try:
        response = client.request(method, path, headers=headers, json={})
    finally:
        client.close()
    assert response.status_code == (401 if identity == "anonymous" else 403)


def test_operator_rotation_is_live_and_stateless_surfaces_remain_authenticated(
    grant_biometrics: Callable[[str], None], operator_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A signed operator loses access immediately; stateless DP/catalogue remain usable."""
    uid = "approved-native-operator"
    grant_biometrics(uid)
    with TestClient(operator_app) as client:
        client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
        monkeypatch.delenv("FLUCTARA_OPERATOR_USERS", raising=False)
        assert client.get("/api/v1/hub/partners").status_code == 403
        assert client.get("/api/v1/researchcollab/dsa").status_code == 403
        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", uid)
        assert client.get("/api/v1/hub/partners").status_code == 200
        assert client.get("/api/v1/federated/participants").status_code == 200
        response = client.post(
            "/api/v1/researchcollab/dsa",
            json={"study_id": "operator-study", "title": "Operator record", "parties": ["Org"]},
        )
        assert response.status_code == 200
        dsa_id = response.json()["dsa_id"]
        assert client.get(f"/api/v1/researchcollab/dsa/{dsa_id}").status_code == 200
        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "")
        assert client.get("/api/v1/hub/partners").status_code == 403
        assert client.get("/api/v1/researchcollab/dsa").status_code == 403
        assert client.get("/api/v1/federated/participants").status_code == 403
        assert client.get(f"/api/v1/researchcollab/dsa/{dsa_id}").status_code == 403
        assert client.get("/api/v1/hub/templates").status_code == 200
        assert (
            client.post(
                "/api/v1/federated/stats/private", json={"values": [0.2, 0.4], "epsilon": 1.0}
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/federated/aggregate",
                json={
                    "updates": [{"protocol_id": "p", "parameters": {"w": 0.3}, "evs_score": 1.0}]
                },
            ).status_code
            == 200
        )
