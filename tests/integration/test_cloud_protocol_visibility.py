# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud protocol visibility
"""Exercise protocol visibility and account erasure through authenticated HTTP."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.cloudcompat import erase_user_data
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_ROOT = "/api/v3/cloud"


@pytest.fixture
def accounts(app: FastAPI) -> Iterator[tuple[TestClient, TestClient]]:
    """Open two independent sessions and erase their records after each scenario."""
    ids = (uuid4().hex, uuid4().hex)
    owner, peer = (
        TestClient(app, headers={"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"})
        for uid in ids
    )
    try:
        for client, uid in zip((owner, peer), ids, strict=True):
            assert client.post(f"{_ROOT}/login", json={}).json()["user_id"] == uid
        yield owner, peer
    finally:
        for uid in ids:
            erase_user_data(uid)


def _share(client: TestClient, goal: str, privacy: str = "public") -> str:
    """Share a protocol and return the server-assigned identifier."""
    data = {
        "name": "Rain",
        "goal": goal,
        "description": "Water",
        "parameters": {},
        "privacy": privacy,
    }
    response = client.post(f"{_ROOT}/protocols/share", json=data)
    assert response.status_code == 200, response.text
    return str(response.json()["protocol_id"])


@pytest.mark.parametrize("privacy", ["friends", "private"])
def test_hidden_rating(accounts: tuple[TestClient, TestClient], privacy: str) -> None:
    """Knowing a hidden ID gives another account no evidence of its existence."""
    owner, peer = accounts
    pid = _share(owner, uuid4().hex, privacy)
    path = f"{_ROOT}/protocols/rate"
    missing = peer.post(path, json={"protocol_id": uuid4().hex, "rating": 1})
    hidden = peer.post(path, json={"protocol_id": pid, "rating": 1})
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json()["detail"] == missing.json()["detail"]
    result = owner.post(path, json={"protocol_id": pid, "rating": 5}).json()
    assert result["rating_count"] == 1
    assert result["average_rating"] == 5


def test_page_and_erasure(accounts: tuple[TestClient, TestClient]) -> None:
    """Page visible results and retain the peer's own rating and backups after erasure."""
    owner, peer = accounts
    goal = uuid4().hex
    _share(owner, goal, "private")
    _share(owner, goal)
    _share(peer, uuid4().hex)
    pid = _share(peer, goal)
    query: dict[str, str | int] = {"goal": goal, "offset": 1, "limit": 1}
    page = peer.get(f"{_ROOT}/protocols/browse", params=query).json()
    assert page["total"] == 2
    assert [item["protocol_id"] for item in page["protocols"]] == [pid]
    assert "owner" not in page["protocols"][0]
    rate = f"{_ROOT}/protocols/rate"
    for client, score in ((peer, 2), (owner, 4)):
        result = client.post(rate, json={"protocol_id": pid, "rating": score}).json()
        for label in ("a", "b", "c"):
            backup = {"session_id": label, "session_data": {"score": score}}
            assert client.post(f"{_ROOT}/backup", json=backup).status_code == 200
    assert result["rating_count"] == 2
    assert result["average_rating"] == 3
    uid = owner.get(f"{_ROOT}/status").json()["user_id"]
    assert erase_user_data(uid) == 7
    assert erase_user_data(uid) == 0
    assert owner.get(f"{_ROOT}/backups").status_code == 401
    assert owner.post(rate, json={"protocol_id": pid, "rating": 1}).status_code == 401
    assert owner.post(f"{_ROOT}/login", json={}).status_code == 200
    assert owner.get(f"{_ROOT}/backups").json()["backups"] == []
    backups = peer.get(f"{_ROOT}/backups?limit=2").json()["backups"]
    assert [(b["session_id"], b["session_data"]["score"]) for b in backups] == [("b", 2), ("c", 2)]
    assert peer.get(f"{_ROOT}/protocols/browse", params=query).json()["total"] == 1
    result = peer.post(rate, json={"protocol_id": pid, "rating": 5}).json()
    assert result["rating_count"] == 1
    assert result["average_rating"] == 5
