# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Assessment Session Integration Tests
"""Integration tests for the chakra assessment session router."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient


def test_session_flow(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Record all four log types with a real biometric grant."""
    grant_biometrics("test_user")
    # A query user_id is ignored; the session belongs to the token user.
    started = client.post(
        "/api/v1/analytics/session/start",
        params={"user_id": "u1", "preset_id": "chakra-a", "goal": "balance"},
    )
    assert started.status_code == 200
    started_data = started.json()
    assert started_data["status"] == "ok"
    session = started_data["session"]
    session_id = session["session_id"]
    assert session["user_id"] == "test_user"
    assert session["preset_id"] == "chakra-a"
    assert session["goal"] == "balance"

    fetched = client.get(f"/api/v1/analytics/session/{session_id}")
    assert fetched.status_code == 200
    assert fetched.json()["session"]["session_id"] == session_id

    freq = client.post(
        f"/api/v1/analytics/session/{session_id}/log/frequency",
        params={"carrier_freq": 396.0, "beat_freq": 7.83, "duration_secs": 12.0},
    )
    assert freq.status_code == 200

    chakra = client.post(
        f"/api/v1/analytics/session/{session_id}/log/chakra",
        params={"chakra_num": 1, "duration_secs": 8.0},
    )
    assert chakra.status_code == 200

    scpn = client.post(
        f"/api/v1/analytics/session/{session_id}/log/scpn",
        params={"layers": "1, 3, 5"},
    )
    assert scpn.status_code == 200

    biofeedback = client.post(
        f"/api/v1/analytics/session/{session_id}/log/biofeedback",
        json={"hrv_coherence": 0.82, "brain_state": "calm", "arousal": 0.22},
    )
    assert biofeedback.status_code == 200

    ended = client.post(
        f"/api/v1/analytics/session/{session_id}/end",
        params={"rating": 5, "notes": "steady", "outcomes": "balanced"},
    )
    assert ended.status_code == 200
    ended_data = ended.json()["session"]
    assert ended_data["ended_at"] is not None
    assert ended_data["rating"] == 5
    assert ended_data["notes"] == "steady"
    assert ended_data["outcomes"] == "balanced"


def test_missing_session_returns_404(client: TestClient) -> None:
    """Do not disclose any session when the identifier is unknown."""
    response = client.get("/api/v1/analytics/session/nonexistent")
    assert response.status_code == 404


def _start(client: TestClient) -> str:
    """Open a session and return its resource URL."""
    root = "/api/v1/analytics/session"
    response = client.post(f"{root}/start")
    assert response.status_code == 200
    return f"{root}/{response.json()['session']['session_id']}"


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("frequency", {"carrier_freq": "NaN", "beat_freq": "4"}),
        ("frequency", {"carrier_freq": "440", "beat_freq": "1e999"}),
        ("frequency", {"carrier_freq": "440", "beat_freq": "4", "duration_secs": "-1"}),
        ("chakra", {"chakra_num": "1", "duration_secs": "Infinity"}),
        ("chakra", {"chakra_num": "8"}),
        ("scpn", {"layers": "1,broken,3"}),
        ("scpn", {"layers": "1,,3"}),
        ("scpn", {"layers": " "}),
    ],
)
def test_invalid_logs(client: TestClient, kind: str, params: dict[str, str]) -> None:
    """Reject the whole log and keep existing records readable and unchanged."""
    url = _start(client)
    prior = client.post(f"{url}/log/scpn", params={"layers": "1, 3, 5"}).json()["log"]
    assert prior["layers"] == [1, 3, 5]
    assert client.post(f"{url}/log/{kind}", params=params).status_code == 422
    assert client.get(url).json()["session"]["logs"] == [prior]


@pytest.mark.parametrize("field", ["hrv_coherence", "arousal"])
def test_reading_types(
    client: TestClient, grant_biometrics: Callable[[str], None], field: str
) -> None:
    """Do not recast a checkbox or text field as a reading."""
    grant_biometrics("test_user")
    url = _start(client)
    for value in (True, "0.5"):
        payload: dict[str, object] = {"hrv_coherence": 0.75, field: value}
        assert client.post(f"{url}/log/biofeedback", json=payload).status_code == 422
    assert client.get(url).json()["session"]["logs"] == []


def test_closed_session(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Reject late writes but let withdrawal remove readings from a finished record."""
    grant_biometrics("test_user")
    url = _start(client)
    assert client.post(f"{url}/log/chakra", params={"chakra_num": 7}).status_code == 200
    reading = {"hrv_coherence": 0.6}
    assert client.post(f"{url}/log/biofeedback", json=reading).status_code == 200
    ended = client.post(f"{url}/end", params={"notes": "final"}).json()["session"]
    assert client.post(f"{url}/end", params={"notes": "replacement"}).status_code == 409
    assert client.post(f"{url}/log/biofeedback", json=reading).status_code == 409
    assert client.post(f"{url}/log/chakra", params={"chakra_num": 1}).status_code == 409
    assert client.get(url).json()["session"] == ended
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.get(url).json()["session"] == {**ended, "logs": [ended["logs"][0]]}


def test_concurrent_end(client: TestClient) -> None:
    """Only one concurrent writer can publish the final session snapshot."""
    url = _start(client)
    barrier = Barrier(2)

    def finish(note: str) -> tuple[int, str]:
        """Submit one of two competing results."""
        barrier.wait(timeout=120)
        response = client.post(f"{url}/end", params={"notes": note, "outcomes": note})
        return response.status_code, note

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(finish, ["first", "second"]))
    assert [status for status, _ in results] == [200, 409]
    saved = client.get(url).json()["session"]
    assert saved["notes"] == saved["outcomes"] == results[0][1]
