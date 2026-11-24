# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual Module Tests
"""Integration tests for the visual compatibility router."""

from typing import Any, get_args

from fluctara.api.v1.visual import VisualPatternName
from fluctara.visualization.entrainment import VisualPattern


def test_visual_configure_route(client: Any) -> None:
    resp = client.post(
        "/api/v1/visual/configure",
        json={
            "frequency_hz": 20.0,
            "pattern": "gamma_flicker",
            "brightness": 0.9,
            "band": "gamma",
            "has_epilepsy": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["frequency_hz"] <= 30.0
    assert body["pattern"] == "gamma_flicker"
    assert "is_safe" in body

    # Unknown pattern or out-of-range frequency is rejected with 422 (never HTTP 500).
    assert client.post("/api/v1/visual/configure", json={"pattern": "bogus"}).status_code == 422
    assert (
        client.post("/api/v1/visual/configure", json={"frequency_hz": 10000.0}).status_code == 422
    )


def test_visual_sync_route(client: Any) -> None:
    resp = client.post(
        "/api/v1/visual/sync",
        json={
            "audio_beat_hz": 7.5,
            "band": "alpha",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # Unqualified flicker stays below 3 Hz: a 7.5 Hz beat is followed at its fourth subharmonic.
    assert body["frequency_hz"] == 1.875
    assert body["color_hex"]
    assert client.post("/api/v1/visual/sync", json={"audio_beat_hz": 10000.0}).status_code == 422


def test_visual_patterns_route(client: Any) -> None:
    resp = client.get("/api/v1/visual/patterns")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["patterns"]) >= 5
    assert len(body["colour_modes"]) >= 4
    assert set(get_args(VisualPatternName)) == {pattern.value for pattern in VisualPattern}
