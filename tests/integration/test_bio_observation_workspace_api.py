# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Private observation workspace real-route regression
"""Exercise authenticated synthetic EDF replay through the public API."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.biometrics import observation_replay
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_observation_replay_uses_bounded_real_adapter_and_never_claims_live_capture() -> None:
    """Known EDF samples traverse the adapter, monitor and authenticated HTTP route."""
    app = create_app()
    path = "/api/v1/biometrics/observation/replay"
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
        token = create_token("observation-owner", _AUTH_SECRET)
        response = client.get(path, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    body = response.json()
    assert body["schema"] == "fluctara.observation-replay.v1"
    assert body["source_kind"] == "synthetic_edf"
    assert body["sample_rate_hz"] == 8
    assert body["acquisition_time_status"] == "unavailable"
    assert body["retention"] == "none"
    assert [item["state"] for item in body["frames"]] == ["contiguous", "contiguous"]
    assert [item["source_ticks_ns"] for item in body["frames"]] == [0, 500_000_000]
    assert [item["sequence"] for item in body["frames"]] == [1, 2]
    assert [item["unit_ucum"] for item in body["channels"]] == ["uV", "uV"]
    assert len(body["frames"]) == 2
    assert all(len(frame["values"]) == 2 for frame in body["frames"])
    assert all(len(channel) == 4 for frame in body["frames"] for channel in frame["values"])
    assert body["frames"][0]["values"][0][0] == -100.0
    assert body["frames"][0]["values"][1][0] == 100.0
    assert body["frames"][1]["values"][0][-1] == 100.0
    assert body["source_digest"].startswith("sha256:")
    asset = (
        Path(__file__).resolve().parents[2]
        / "src/fluctara/biometrics/data/synthetic_observation_v1.edf"
    )
    assert body["source_digest"] == f"sha256:{hashlib.sha256(asset.read_bytes()).hexdigest()}"
    assert "patient" not in response.text.lower()
    assert "clinical" not in response.text.lower()


def test_replay_refuses_changed_asset_without_disclosing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An altered packaged sample cannot be silently displayed as the known fixture."""
    monkeypatch.setattr(observation_replay, "SOURCE_SHA256", "0" * 64)
    token = create_token("observation-owner", _AUTH_SECRET)
    with TestClient(create_app()) as client:
        response = client.get(
            "/api/v1/biometrics/observation/replay",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 503
    assert response.json() == {"detail": "Observation replay unavailable"}
    assert "synthetic_observation_v1.edf" not in response.text
