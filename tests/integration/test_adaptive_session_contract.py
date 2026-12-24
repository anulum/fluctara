# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive session identity and EEG consent
"""Exercise adaptive sessions through authenticated HTTP requests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.intelligence.adaptive_session_compat import (
    AdaptiveSessionCompatibilityService,
    get_adaptive_session_service,
)
from fluctara.platform.auth import create_token, get_auth_secret
from tests.overtaking_support import held_after_check

BASE = "/api/v2/adaptive"
SESSIONS = f"{BASE}/session"


@pytest.fixture
def owner(client: TestClient) -> Iterator[str]:
    """Give each case a unique account and discard only that account's sessions."""
    user = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(user, get_auth_secret())}"
    yield user
    get_adaptive_session_service().forget_owner(user)


@pytest.mark.parametrize("session_id", ["", ".", "..", "one/two", "a\x1fb", "a\nb"])
def test_unreachable_session_never_enters_the_catalogue(
    client: TestClient, owner: str, session_id: str
) -> None:
    """Reject identifiers that cannot safely address a single session path segment."""
    before = client.get(f"{BASE}/status").json()["active_sessions"]
    reply = client.post(
        f"{SESSIONS}/create",
        json={"session_id": session_id, "target_frequency": 10, "target_band": "alpha"},
    )
    assert reply.status_code == 422
    assert reply.json()["detail"][0]["loc"] == ["body", "session_id"]
    assert client.get(f"{BASE}/status").json()["active_sessions"] == before


def test_encoded_session_and_biometric_lifecycle(
    client: TestClient, owner: str, grant_biometrics: Callable[[str], None]
) -> None:
    """Address a Unicode session, grant EEG processing and withdraw it after a run."""
    session_id = "alfa č. 1"
    path = f"{SESSIONS}/{quote(session_id, safe='')}"
    assert client.get(f"{BASE}/frequency-bands").json()["bands"]["alpha"]["low"] == 8
    payload = {"session_id": session_id, "target_frequency": 10, "target_band": "alpha"}
    created = client.post(f"{SESSIONS}/create", json=payload)
    assert created.json()["session_id"] == session_id
    assert client.post(f"{path}/start").json()["state"] == "ramping_up"
    assert client.put(f"{path}/responsiveness", json={"level": 0.8}).json()["responsiveness"] == 0.8
    baseline = client.post(f"{path}/baseline", json={"duration_seconds": 1})
    assert baseline.json()["baseline_samples"] == 4
    simulated = client.post(f"{path}/sample", json={})
    assert simulated.status_code == 200
    previous = client.get(f"{path}/state").json()
    eeg = {"alpha_power": 8.0, "signal_quality": 0.9}
    batch = {"eeg_samples": [eeg, {"alpha_power": 4.0}]}
    assert client.post(f"{path}/baseline", json=batch).status_code == 403
    assert client.post(f"{path}/sample", json={"eeg_data": eeg}).status_code == 403
    after = client.get(f"{path}/state").json()
    assert after.pop("duration_seconds") >= previous.pop("duration_seconds")
    assert after == previous

    grant_biometrics(owner)
    measured = client.post(f"{path}/baseline", json=batch)
    assert measured.json()["average_powers"]["alpha"] == 6.0
    assert client.post(f"{path}/sample", json={"eeg_data": eeg}).status_code == 200
    summary = client.post(f"{path}/stop").json()
    assert summary["baseline_samples"] == 2
    assert summary["samples_processed"] == 2
    assert client.get(f"{path}/state").json()["current_state"] == "completed"
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").status_code == 200
    assert client.get(f"{path}/state").status_code == 404


def test_foreign_session_is_indistinguishable_from_missing(client: TestClient, owner: str) -> None:
    """Every reading and mutation denies a second account without revealing ownership."""
    payload = {"session_id": owner, "target_frequency": 10, "target_band": "alpha"}
    refused = client.post(f"{SESSIONS}/create", json={**payload, "target_band": "bogus"})
    assert refused.status_code == 400
    assert refused.json() == {"detail": "Unsupported target band: bogus"}
    assert client.post(f"{SESSIONS}/create", json=payload).status_code == 200
    path = f"{SESSIONS}/{owner}"
    before = client.get(f"{path}/state").json()
    other = {"Authorization": f"Bearer {create_token(str(uuid4()), get_auth_secret())}"}
    for reply in (
        client.get(f"{path}/state", headers=other),
        client.post(f"{path}/start", headers=other),
        client.post(f"{path}/baseline", headers=other, json={}),
        client.post(f"{path}/sample", headers=other, json={}),
        client.put(f"{path}/responsiveness", headers=other, json={"level": 0}),
        client.post(f"{path}/stop", headers=other),
    ):
        assert reply.status_code == 404
        assert reply.json() == {"detail": "Adaptive session not found."}
    after = client.get(f"{path}/state").json()
    assert after.pop("duration_seconds") >= before.pop("duration_seconds")
    assert after == before


def test_status_counts_only_the_callers_unfinished_sessions(
    client: TestClient, owner: str, grant_biometrics: Callable[[str], None]
) -> None:
    """A shared client identifier must not couple two accounts' activity counts."""
    status = f"{BASE}/status"
    peer_id = str(uuid4())
    peer = {"Authorization": f"Bearer {create_token(peer_id, get_auth_secret())}"}
    payload = {"session_id": owner, "target_frequency": 10, "target_band": "alpha"}
    path = f"{SESSIONS}/{owner}"
    grant_biometrics(owner)
    try:
        assert client.post(f"{SESSIONS}/create", json=payload).is_success
        assert client.get(status, headers=peer).json()["active_sessions"] == 0
        assert client.post(f"{SESSIONS}/create", json=payload, headers=peer).is_success
        assert client.post(f"{path}/start", headers=peer).is_success
        assert client.get(status).json()["active_sessions"] == 1
        assert client.get(status, headers=peer).json()["active_sessions"] == 1
        assert client.post(f"{path}/stop").is_success
        assert client.get(status).json()["active_sessions"] == 0
        assert client.post(f"{SESSIONS}/create", json=payload).is_success
        assert client.get(status).json()["active_sessions"] == 1
        assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
        assert client.get(status).json()["active_sessions"] == 0
        assert client.get(status, headers=peer).json()["active_sessions"] == 1
    finally:
        get_adaptive_session_service().forget_owner(peer_id)


def test_direct_status_keeps_unowned_sessions_separate() -> None:
    """The Python default namespace never aggregates signed-in accounts."""
    service = AdaptiveSessionCompatibilityService()
    service.create_session(session_id="shared", target_frequency=10, target_band="alpha", owner="a")
    assert service.status_payload()["active_sessions"] == 0
    service.create_session(session_id="shared", target_frequency=10, target_band="alpha")
    assert service.status_payload()["active_sessions"] == 1
    assert service.status_payload(owner="a")["active_sessions"] == 1
    service.stop_session("shared")
    assert service.status_payload()["active_sessions"] == 0
    assert service.status_payload(owner="a")["active_sessions"] == 1


def test_adaptive_stop_keeps_the_first_duration_and_summary(client: TestClient, owner: str) -> None:
    """State and repeated stops agree, even after the caller reads the catalogue."""
    payload = {"session_id": owner, "target_frequency": 10, "target_band": "alpha"}
    path = f"{SESSIONS}/{owner}"
    assert client.post(f"{SESSIONS}/create", json=payload).is_success
    assert client.post(f"{path}/start").is_success
    assert client.post(f"{path}/sample", json={}).is_success
    first = client.post(f"{path}/stop").json()
    assert first["samples_processed"] == 1
    assert client.get(f"{BASE}/status").json()["active_sessions"] == 0
    state = client.get(f"{path}/state").json()
    assert state["current_state"] == "completed"
    assert state["duration_seconds"] == first["duration_seconds"]
    assert client.post(f"{path}/stop").json() == first


def test_adaptive_stop_closes_writes_until_explicit_recreation(
    client: TestClient, owner: str, grant_biometrics: Callable[[str], None]
) -> None:
    """Stop before start, verify access checks and reopen only by creating a fresh record."""
    payload = {"session_id": owner, "target_frequency": 10, "target_band": "alpha"}
    path = f"{SESSIONS}/{owner}"
    assert client.post(f"{SESSIONS}/create", json=payload).is_success
    stopped = client.post(f"{path}/stop").json()
    eeg = {"eeg_data": {"alpha_power": 8.0}}
    assert client.post(f"{path}/sample", json=eeg).status_code == 403
    peer = {"Authorization": f"Bearer {create_token(str(uuid4()), get_auth_secret())}"}
    assert client.post(f"{path}/start", headers=peer).status_code == 404
    grant_biometrics(owner)
    replies = [
        client.post(f"{path}/start"),
        client.put(f"{path}/responsiveness", json={"level": 0.7}),
        client.post(f"{path}/baseline", json={"duration_seconds": 1}),
        client.post(f"{path}/baseline", json={"eeg_samples": [eeg["eeg_data"]]}),
        client.post(f"{path}/sample", json={}),
        client.post(f"{path}/sample", json=eeg),
    ]
    assert [r.status_code for r in replies] == [409] * len(replies)
    assert all(
        r.json()
        == {"detail": "This adaptive session has stopped. Create a new session to continue."}
        for r in replies
    )
    assert client.post(f"{path}/stop").json() == stopped
    assert client.post(f"{SESSIONS}/create", json=payload).is_success
    assert client.post(f"{path}/start").is_success
    assert client.post(f"{path}/sample", json=eeg).is_success
    assert client.post(f"{path}/stop").json()["samples_processed"] == 1
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").is_success
    assert client.get(f"{path}/state").status_code == 404


@pytest.mark.parametrize("sample_first", [True, False])
def test_adaptive_stop_orders_in_flight_eeg(
    client: TestClient, owner: str, grant_biometrics: Callable[[str], None], sample_first: bool
) -> None:
    """Stop includes a sample inside the write lock and refuses one still outside it."""
    grant_biometrics(owner)
    payload = {"session_id": owner, "target_frequency": 10, "target_band": "alpha"}
    path = f"{SESSIONS}/{owner}"
    assert client.post(f"{SESSIONS}/create", json=payload).is_success
    assert client.post(f"{path}/start").is_success
    check = (
        AdaptiveSessionCompatibilityService._open_session.__code__
        if sample_first
        else require_biometric_choice.__code__
    )
    with ThreadPoolExecutor(2) as pool, held_after_check(check) as (checked, resume):
        sample = pool.submit(client.post, f"{path}/sample", json={"eeg_data": {"alpha_power": 8.0}})
        assert checked.wait(60)
        stop = pool.submit(client.post, f"{path}/stop")
        try:
            if sample_first:
                with pytest.raises(TimeoutError):
                    stop.result(0.5)
            else:
                assert stop.result(60).is_success
        finally:
            resume.set()
        assert sample.result(60).status_code == (200 if sample_first else 409)
        summary = stop.result(60).json()
    assert summary["samples_processed"] == int(sample_first)
    assert client.post(f"{path}/stop").json() == summary
