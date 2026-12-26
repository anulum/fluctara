# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop calibration integrity
"""Exercise the signed V2 loop with real consent and public state readback."""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

pytestmark = pytest.mark.usefixtures("pro_members")

_LOOP = "/api/v2/closedloop"


@pytest.fixture
def loop(client: TestClient, grant_biometrics: Callable[[str], None]) -> Iterator[TestClient]:
    """Calibrate a dedicated account and withdraw its choice after each scenario."""
    owner = "v2-calibration-inputs"
    grant_biometrics(owner)
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    try:
        started = client.post(
            f"{_LOOP}/start",
            json={"initial_frequency": 100, "initial_amplitude": 0.1, "aggressiveness": 0.1},
        )
        assert started.json()["state"] == "calibrating"
        yield client
    finally:
        withdrawn = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": False}
        )
        assert withdrawn.status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"initial_frequency": 0.09},
        {"initial_frequency": 101},
        {"initial_amplitude": 0},
        {"initial_amplitude": 1.1},
        {"aggressiveness": 0},
        {"aggressiveness": 1.1},
        {"initial_amplitude": True},
        {"initial_frequency_hz": 5},
    ],
)
def test_bad_restart_preserves_loop(loop: TestClient, body: dict[str, object]) -> None:
    """Reject malformed replacements before losing settings or signature history."""
    sample = loop.post(f"{_LOOP}/ingest", json={"heart_rate": 70}).json()
    assert loop.post(f"{_LOOP}/start", json=body).status_code == 422
    params = loop.get(f"{_LOOP}/parameters").json()
    assert (params["primary_frequency"], params["amplitude"]) == (100, 0.1)
    assert loop.get(f"{_LOOP}/history/signatures").json() == [sample["signature"]]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"heart_rate": None},
        {"source_device": "band", "quality_score": 1},
        {"heart_rate": False},
        {"eeg_theta": -0.1},
        {"heart_rate": 1e308},
        {"coherence": 1.01},
        {"hrv_rmssd": -1},
        {"heart_rate": 72, "quality_score": -0.1},
        {"heart_rate": 72, "quality_score": 1.1},
        {"heart_rate": 72, "source_device": "  "},
        {"heart_rate": 72, "unknown": 1},
    ],
)
def test_invalid_reading_does_not_count(loop: TestClient, body: dict[str, object]) -> None:
    """No invalid sample can contribute to the baseline or a signature."""
    assert loop.post(f"{_LOOP}/ingest", json=body).status_code == 422
    state = loop.get(f"{_LOOP}/status").json()
    assert state["metrics"]["total_samples"] == 0
    assert state["signature"] is None


def test_calibration_boundary(loop: TestClient) -> None:
    """Accept real zeroes, skip empty packets and run only on the thirtieth reading."""
    for _ in range(29):
        sample = loop.post(f"{_LOOP}/ingest", json={"coherence": 0, "quality_score": 0}).json()
        assert sample["state"] == "calibrating"
        assert sample["signature"]["components"]["coherence"] == 0
    assert loop.post(f"{_LOOP}/ingest", json={"temperature": None}).status_code == 422
    assert loop.get(f"{_LOOP}/status").json()["metrics"]["total_samples"] == 29
    last = loop.post(f"{_LOOP}/ingest", json={"temperature": -1}).json()
    assert (last["state"], last["metrics"]["total_samples"]) == ("running", 30)
    assert loop.get(f"{_LOOP}/history/adaptations").json() == []
    stopped = loop.post(f"{_LOOP}/stop").json()
    assert stopped["metrics"]["current_state"] == "idle"


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "0.09", "1.01"])
def test_rejected_tuning_preserves_rules(loop: TestClient, value: str) -> None:
    """Reject non-finite and out-of-range tuning without changing rule cooldowns."""
    assert loop.post(f"{_LOOP}/aggressiveness/1").json() == {"aggressiveness": 1.0}
    rules = loop.get(f"{_LOOP}/rules").json()
    assert rules
    assert loop.post(f"{_LOOP}/aggressiveness/{value}").status_code == 400
    assert loop.get(f"{_LOOP}/rules").json() == rules
