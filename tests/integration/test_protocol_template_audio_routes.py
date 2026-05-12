# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocol Template Audio Routes

from __future__ import annotations

import struct

import pytest
from fastapi.testclient import TestClient


def test_protocol_templates_expose_standalone_library(client: TestClient) -> None:
    response = client.get("/api/v1/protocols/templates")

    assert response.status_code == 200
    body = response.json()
    ids = {protocol["id"] for protocol in body["protocols"]}
    assert body["total"] == 15
    assert {
        "deep_sleep_induction",
        "deep_focus",
        "instant_calm",
        "sacred_connection",
    }.issubset(ids)
    deep_sleep = next(p for p in body["protocols"] if p["id"] == "deep_sleep_induction")
    assert [phase["frequencies"]["beat_hz"] for phase in deep_sleep["phases"]] == [10.0, 6.0, 2.5]


def test_protocol_templates_support_browsing_controls(client: TestClient) -> None:
    categories = client.get("/api/v1/protocols/templates/categories")
    assert categories.status_code == 200
    body = categories.json()
    sleep = next(category for category in body["categories"] if category["id"] == "sleep")
    assert sleep["count"] == 2

    focus = client.get("/api/v1/protocols/templates/category/focus")
    assert focus.status_code == 200
    assert {protocol["id"] for protocol in focus.json()["protocols"]} == {
        "deep_focus",
        "study_session",
    }

    popular = client.get("/api/v1/protocols/templates/popular?limit=3")
    assert popular.status_code == 200
    assert [protocol["id"] for protocol in popular.json()["protocols"]] == [
        "deep_sleep_induction",
        "instant_calm",
        "deep_focus",
    ]

    search = client.get("/api/v1/protocols/templates/search?q=calm")
    assert search.status_code == 200
    assert "instant_calm" in {protocol["id"] for protocol in search.json()["results"]}


def test_protocol_template_session_start_returns_current_phase(client: TestClient) -> None:
    response = client.post(
        "/api/v1/protocols/templates/deep_focus/session/start",
        params={"user_id": "u1"},
    )

    assert response.status_code == 200
    session = response.json()
    assert session["protocol_id"] == "deep_focus"
    assert session["user_id"] == "u1"
    assert session["status"] == "active"
    assert session["current_phase_index"] == 0
    assert session["total_phases"] == 5
    assert session["current_phase"]["name"] == "Activation"


def test_protocol_template_audio_generates_phase_scheduled_wav(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fluctara.audio import engine as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    response = client.post(
        "/api/v1/protocols/templates/deep_sleep_induction/audio",
        json={"duration_s": 0.3, "sample_rate": 8000, "bit_depth": 24},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    wav = response.content
    assert wav[:4] == b"RIFF"
    assert struct.unpack_from("<I", wav, 24)[0] == 8000
    assert struct.unpack_from("<H", wav, 34)[0] == 24
    assert struct.unpack_from("<I", wav, 40)[0] == int(0.3 * 8000) * 2 * 3
