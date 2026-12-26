# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ssgf Routes

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.ssgf import _HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app
from tests.integration.ssgf_runtime_support import SSGFRuntime
from tests.integration.ssgf_runtime_support import runtime as runtime

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


@pytest.fixture(autouse=True, scope="module")
def _paying_account(pro_members: None) -> None:
    """Every test of this module uses a tool of the Pro plan."""


_test_token = create_token("test", _AUTH_SECRET)

_app = None


def _fresh_client() -> TestClient:
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_test_token}"
    return c


def test_ssgf_init() -> None:
    client = _fresh_client()
    resp = client.post("/api/v1/ssgf/init")
    assert resp.status_code == 200
    assert resp.json()["status"] == "initialized"


def test_ssgf_step() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/step", params={"n_outer": 2})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["logs"]) == 2
    assert "audio_mapping" in data


def test_ssgf_state() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/state")
    assert resp.status_code == 200
    data = resp.json()
    assert "r_global" in data
    assert "step_count" in data


def test_ssgf_audio() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.get("/api/v1/ssgf/audio")
    assert resp.status_code == 200


def test_ssgf_reset() -> None:
    client = _fresh_client()
    client.post("/api/v1/ssgf/init")
    resp = client.post("/api/v1/ssgf/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reset"


def test_state_lazily_constructs_bridge_when_uninitialised() -> None:
    client = _fresh_client()
    assert client.post("/api/v1/ssgf/reset").is_success
    response = client.get("/api/v1/ssgf/state")
    assert response.status_code == 200
    assert response.json()["step_count"] == 0


def test_registered_accounts_own_all_five_geometry_operations(runtime: SSGFRuntime) -> None:
    """Alice's init, steps and reset preserve Bob's independently evolved state."""
    client = runtime.client
    alice, bob = runtime.headers(0), runtime.headers(1)
    assert client.post("/api/v1/ssgf/init", params={"seed": 7}, headers=alice).is_success
    assert client.post("/api/v1/ssgf/step", params={"n_outer": 2}, headers=alice).is_success
    assert client.get("/api/v1/ssgf/state", headers=bob).json()["step_count"] == 0
    assert client.post("/api/v1/ssgf/init", params={"seed": 42}, headers=bob).is_success
    assert client.post("/api/v1/ssgf/step", params={"n_outer": 3}, headers=bob).is_success
    bob_state = client.get("/api/v1/ssgf/state", headers=bob).json()
    bob_audio = client.get("/api/v1/ssgf/audio", headers=bob).json()
    assert client.get("/api/v1/ssgf/state", headers=alice).json()["step_count"] == 2
    assert client.post("/api/v1/ssgf/reset", headers=alice).json() == {"status": "reset"}
    assert client.get("/api/v1/ssgf/state", headers=alice).json()["step_count"] == 0
    assert client.get("/api/v1/ssgf/state", headers=bob).json() == bob_state
    assert client.get("/api/v1/ssgf/audio", headers=bob).json() == bob_audio


@pytest.mark.parametrize(
    "parameters",
    [{"n": 8}, {"lr_z": "nan"}, {"noise_amp": "inf"}, {"n_micro": 0}, {"seed": -1}],
)
def test_refused_init_preserves_the_callers_geometry(
    runtime: SSGFRuntime, parameters: dict[str, str | int | float | bool | None]
) -> None:
    """Ordinary parameter mistakes are deliberate422 and leave the valid engine intact."""
    client, headers = runtime.client, runtime.headers()
    assert client.post("/api/v1/ssgf/init", headers=headers).is_success
    assert client.post("/api/v1/ssgf/step", headers=headers).is_success
    before = client.get("/api/v1/ssgf/audio", headers=headers).json()
    response = client.post("/api/v1/ssgf/init", params=parameters, headers=headers)
    assert response.status_code == 422
    assert client.get("/api/v1/ssgf/audio", headers=headers).json() == before
    assert client.get("/api/v1/ssgf/state", headers=headers).json()["step_count"] == 1


def test_session_work_is_cumulative_and_refusal_is_atomic(runtime: SSGFRuntime) -> None:
    """Multiple valid requests cannot grow retained native history past200cycles."""
    client, headers = runtime.client, runtime.headers()
    assert client.post("/api/v1/ssgf/init", headers=headers).is_success
    for _ in range(2):
        response = client.post("/api/v1/ssgf/step", params={"n_outer": 100}, headers=headers)
        assert response.is_success and len(response.json()["logs"]) == 100
    before = client.get("/api/v1/ssgf/audio", headers=headers).json()
    refused = client.post("/api/v1/ssgf/step", headers=headers)
    assert (refused.status_code, refused.json()) == (
        422,
        {
            "detail": {
                "code": "session_limit",
                "message": "SSGF session limit reached; initialise or reset before further steps.",
            }
        },
    )
    assert client.get("/api/v1/ssgf/state", headers=headers).json()["step_count"] == 200
    assert client.get("/api/v1/ssgf/audio", headers=headers).json() == before
    assert client.post("/api/v1/ssgf/reset", headers=headers).is_success
    assert client.post("/api/v1/ssgf/step", headers=headers).json()["logs"][0]["step"] == 0


def test_same_account_concurrent_steps_are_serialized(runtime: SSGFRuntime) -> None:
    """Real simultaneous HTTP callers receive distinct coherent step sequences."""
    from concurrent.futures import ThreadPoolExecutor

    client, headers = runtime.client, runtime.headers()
    assert client.post("/api/v1/ssgf/init", headers=headers).is_success

    def advance() -> list[int]:
        response = client.post("/api/v1/ssgf/step", params={"n_outer": 5}, headers=headers)
        assert response.is_success
        return [row["step"] for row in response.json()["logs"]]

    with ThreadPoolExecutor(max_workers=4) as executor:
        sequences = list(executor.map(lambda _: advance(), range(4)))
    assert sorted(step for rows in sequences for step in rows) == list(range(20))
    assert client.get("/api/v1/ssgf/state", headers=headers).json()["step_count"] == 20


def test_all_geometry_operations_require_the_authenticated_account(runtime: SSGFRuntime) -> None:
    """The complete five-operation lifecycle rejects an absent or expired session."""
    from fluctara.platform.auth import get_auth_secret

    expired = create_token(runtime.users[0], get_auth_secret(), ttl_s=-1)
    for headers in ({}, {"Authorization": f"Bearer {expired}"}):
        for method, path in (
            ("post", "init"),
            ("post", "step"),
            ("get", "state"),
            ("get", "audio"),
            ("post", "reset"),
        ):
            assert (
                runtime.client.request(method, f"/api/v1/ssgf/{path}", headers=headers).status_code
                == 401
            )
