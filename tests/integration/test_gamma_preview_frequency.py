# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Gamma Preview Frequency
"""The gamma session preview is synthesised at the session's frequency.

A custom ``frequency_hz`` used to start the session while the preview stayed the 40 Hz
reference; a non-positive one is now a 400 at the safety check and at session start, and
so is a JSON boolean on any numeric field (``float(True)`` used to make it 1.0).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

START = "/api/v2/gamma/session/start"
SAFETY = "/api/v2/gamma/safety-check"


def test_custom_frequency_reaches_the_preview(client: TestClient) -> None:
    """A custom 42.5 Hz session previews, configures and plays at 42.5 Hz."""
    start = client.post(START, json={"custom_config": {"frequency_hz": 42.5}})
    assert start.status_code == 200
    body = start.json()
    assert body["config"]["frequency_hz"] == 42.5
    assert body["preview"]["frequency_hz"] == 42.5
    audio = client.get("/api/v2/gamma/session/audio-params").json()
    assert audio["params"]["beat_frequency_hz"] == 42.5
    # Non-finite visual-frame timestamps are refused with HTTP 400 rather than crashing 500.
    for bad_ts in ("inf", "-inf", "nan"):
        bad = client.get(f"/api/v2/gamma/session/visual-frame?timestamp={bad_ts}")
        assert bad.status_code == 400
        assert bad.json()["detail"] == "timestamp must be finite"
    valid_frame = client.get("/api/v2/gamma/session/visual-frame?timestamp=1.0")
    assert valid_frame.status_code == 200
    assert valid_frame.json()["active"] is True
    assert client.post("/api/v2/gamma/session/stop").status_code == 200


def test_preset_preview_is_the_40_hz_reference(client: TestClient) -> None:
    """The GENUS preset previews at its 40 Hz."""
    start = client.post(START, json={"preset_id": "genus_40hz"})
    assert start.status_code == 200
    assert start.json()["preview"]["frequency_hz"] == 40.0
    assert client.post("/api/v2/gamma/session/stop").status_code == 200


@pytest.mark.parametrize("frequency", [0, -5.0, "0"])
@pytest.mark.parametrize("path", [START, SAFETY])
def test_non_positive_frequency_is_400(
    client: TestClient, path: str, frequency: float | str
) -> None:
    """A zero or negative custom frequency, numeric string included, is refused."""
    resp = client.post(path, json={"custom_config": {"frequency_hz": frequency}})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "custom_config['frequency_hz'] must be positive"


@pytest.mark.parametrize(
    "key", ["frequency_hz", "carrier_frequency", "modulation_depth", "duration_min"]
)
@pytest.mark.parametrize("value", [True, False])
@pytest.mark.parametrize("path", [START, SAFETY])
def test_boolean_numeric_field_is_400(client: TestClient, path: str, key: str, value: bool) -> None:
    """A JSON boolean on a numeric field is refused as not numeric."""
    resp = client.post(path, json={"custom_config": {key: value}})
    assert resp.status_code == 400
    assert resp.json()["detail"] == f"custom_config[{key!r}] must be numeric"
