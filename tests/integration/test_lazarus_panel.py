# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus simulator controls
"""Exercise signed catalogue selections, state readback and invalid replacements."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

_ROOT = "/api/v1/lazarus"


@pytest.mark.parametrize(
    "bad",
    [
        {"track_id": "sleep_debt"},
        {"target": "jet_lag"},
        {"target": "longevity", "track_id": "burnout"},
    ],
)
def test_invalid_replacement(client: TestClient, bad: dict[str, str]) -> None:
    """Unknown targets and obsolete page fields cannot silently replace a running session."""
    url = f"{_ROOT}/sessions/start"
    started = client.post(url, json={"target": "emotional_balance"}).json()
    try:
        expected = 422 if "track_id" in bad else 400
        assert client.post(url, json=bad).status_code == expected
        current = client.get(f"{_ROOT}/session").json()
        assert current["session_id"] == started["session_id"]
        assert current["target"] == "emotional_balance"
    finally:
        assert client.post(f"{_ROOT}/sessions/stop").status_code == 200


def test_catalogue_and_steps(client: TestClient, grant_biometrics: Callable[[str], None]) -> None:
    """Every advertised target runs without a sensor and explicit readings require consent."""
    owner = "lazarus-panel"
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    targets = client.get(f"{_ROOT}/targets").json()["targets"]
    assert "stress_reduction" in targets
    step = f"{_ROOT}/sessions/update"
    for target in targets:
        started = client.post(f"{_ROOT}/sessions/start", json={"target": target}).json()
        assert started["target"] == target
        assert client.post(step, json={"biometric_coherence": 0}).status_code == 403
        sample = client.post(step, json={"dt": 0.01}).json()
        assert 0 <= sample["phi"] <= 1
        current = client.get(f"{_ROOT}/session").json()
        assert current["active"] and current["phi"] == sample["phi"]
        summary = client.post(f"{_ROOT}/sessions/stop").json()
        assert summary["session_id"] == started["session_id"]
        assert summary["final_phi"] == sample["phi"]
        assert client.get(f"{_ROOT}/session").json() == {"active": False}
    grant_biometrics(owner)
    assert client.post(f"{_ROOT}/sessions/start", json={}).json()["target"] == "stress_reduction"
    assert "phi" in client.post(step, json={"biometric_coherence": 0.4}).json()
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.get(f"{_ROOT}/session").json() == {"active": False}
