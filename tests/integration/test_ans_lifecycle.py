# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ANS lifecycle integrity
"""Verify authenticated ANS transitions, consent, retries and final state through HTTP."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

_BASE = "/api/v1/ans"
_SESSION = f"{_BASE}/session"


@pytest.fixture
def account(client: TestClient, grant_biometrics: Callable[[str], None]) -> Iterator[TestClient]:
    """Use a signed account with real biometric consent and erase its sessions afterwards."""
    owner = "ans-integrity"
    grant_biometrics(owner)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    try:
        yield client
    finally:
        assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
            "withdrawn": True
        }


@pytest.fixture
def sid(account: TestClient) -> str:
    """Begin with a known phase and a recorded sample."""
    started = account.post(
        f"{_SESSION}/start",
        json={"protocol_type": "balanced", "initial_metrics": {"heart_rate": 72}},
    )
    key = str(started.json()["session_id"])
    recorded = account.post(
        f"{_SESSION}/update",
        json={"session_id": key, "metrics": {"heart_rate": 87}, "elapsed_seconds": 30},
    )
    assert recorded.json()["latest_metrics"]["heart_rate"] == 87
    return key


@pytest.mark.parametrize("action", ["advance", "end", "update"])
def test_finished_session_is_stable(account: TestClient, sid: str, action: str) -> None:
    """An early finish retains its time, phase index and last accepted measurement."""
    root = f"{_SESSION}/{sid}"
    summary = account.post(f"{root}/end").json()
    before = account.get(f"{root}/status").json()
    assert before["current_phase"] is None
    assert before["ended_at"] == summary["ended_at"]
    if action == "update":
        reply = account.post(
            f"{_SESSION}/update",
            json={"session_id": sid, "metrics": {"heart_rate": 101}, "elapsed_seconds": 40},
        )
        assert reply.status_code == 409
    elif action == "end":
        assert account.post(f"{root}/end").json() == summary
    else:
        assert account.post(f"{root}/advance").json() == before
    assert account.get(f"{root}/status").json() == before


@pytest.mark.parametrize(("elapsed", "status"), [(29, 409), (True, 422), (-1, 422)])
def test_rejected_time_preserves_readings(
    account: TestClient, sid: str, elapsed: int, status: int
) -> None:
    """Late and invalid timestamps cannot overwrite an accepted reading."""
    url = f"{_SESSION}/{sid}/status"
    before = account.get(url).json()
    reply = account.post(
        f"{_SESSION}/update",
        json={"session_id": sid, "metrics": {"heart_rate": 100}, "elapsed_seconds": elapsed},
    )
    assert reply.status_code == status
    assert account.get(url).json() == before


def test_concurrent_completion(account: TestClient, sid: str) -> None:
    """Concurrent final advances and explicit end share one completion time."""
    root = f"{_SESSION}/{sid}"
    state = account.get(f"{root}/status").json()
    for index in range(1, state["total_phases"]):
        state = account.post(f"{root}/advance").json()
        assert state["current_phase"] == state["phases"][index]
    barrier = Barrier(4, timeout=120)

    def finish(action: str) -> str:
        """Release all callers at the final phase."""
        barrier.wait()
        result = account.post(f"{root}/{action}").json()
        assert result["status"] == "completed"
        return str(result["ended_at"])

    with ThreadPoolExecutor(max_workers=4) as workers:
        stamps = list(workers.map(finish, ["advance", "end", "end", "advance"]))
    final = account.get(f"{root}/status").json()
    assert final["ended_at"] and set(stamps) == {final["ended_at"]}
    assert final["current_phase"] is None


def test_protocol_completion(account: TestClient) -> None:
    """Follow every listed plan through natural completion and reconcile its summary."""
    protocols = account.get(f"{_BASE}/protocols").json()["protocols"]
    assert len(protocols) == 5
    for protocol in protocols:
        mode = protocol["mode"]
        assert account.get(f"{_BASE}/protocols/{mode}").json() == protocol
        state = account.post(f"{_SESSION}/start", json={"protocol_type": mode}).json()
        assert sum(p["duration_min"] for p in state["phases"]) == protocol["duration_min"]
        root = f"{_SESSION}/{state['session_id']}"
        for _ in range(state["total_phases"]):
            state = account.post(f"{root}/advance").json()
        assert state["status"] == "completed" and state["current_phase"] is None
        assert account.post(f"{root}/end").json()["ended_at"] == state["ended_at"]
    assert account.get(f"{_BASE}/protocols/missing").status_code == 400


def test_unavailable_session(account: TestClient) -> None:
    """A missing session yields the same response on each lifecycle operation."""
    root = f"{_SESSION}/absent"
    for reply in (
        account.get(f"{root}/status"),
        account.post(f"{root}/end"),
        account.post(f"{root}/advance"),
        account.post(
            f"{_SESSION}/update",
            json={"session_id": "absent", "metrics": {"rmssd": 40}, "elapsed_seconds": 1},
        ),
    ):
        assert reply.status_code == 404
        assert reply.json() == {"detail": "Session not found"}


@pytest.mark.parametrize(
    ("ratio", "rmssd", "expected"),
    [
        (2, 40, "stress_recovery"),
        (1.5, 40, "parasympathetic"),
        (1, 19, "vagal_tone"),
        (0.8, 40, "sympathetic"),
        (1, 40, "balanced"),
    ],
)
def test_state_agrees_with_summary(
    account: TestClient, sid: str, ratio: float, rmssd: int, expected: str
) -> None:
    """An equal-time correction agrees with classification and the final summary."""
    metrics = {"lf_hf_ratio": ratio, "rmssd": rmssd, "heart_rate": 70}
    assert account.post(f"{_BASE}/classify", json=metrics).json()["ans_state"] == expected
    changed = account.post(
        f"{_SESSION}/update", json={"session_id": sid, "metrics": metrics, "elapsed_seconds": 30}
    )
    assert changed.json()["current_phase"]["state"] == expected
    assert account.post(f"{_SESSION}/{sid}/end").json()["final_state"] == expected


def test_recommendation_and_patterns(account: TestClient) -> None:
    """Discover both recommendation paths and cited breathing phases."""
    goal = account.post(f"{_BASE}/recommend", json={"goal": "calm"}).json()
    assert goal["selection_mode"] == "goal-guided" and goal["current_metrics"] is None
    guided = account.post(
        f"{_BASE}/recommend", json={"goal": "calm", "current_metrics": {"rmssd": 42}}
    ).json()
    assert guided["selection_mode"] == "hrv-guided" and guided["current_metrics"]["rmssd"] == 42
    patterns = account.get(f"{_BASE}/breath-patterns").json()["patterns"]
    assert patterns and all(p["citation"] and p["phases"] for p in patterns)
