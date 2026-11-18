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

from fluctara.protocols.templates import protocol_template_sha256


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
    assert deep_sleep["template_sha256"] == protocol_template_sha256("deep_sleep_induction")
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
    # A query user_id is ignored; the session belongs to the token user.
    response = client.post(
        "/api/v1/protocols/templates/deep_focus/session/start",
        params={"user_id": "u1"},
    )

    assert response.status_code == 200
    session = response.json()
    assert session["protocol_id"] == "deep_focus"
    assert session["user_id"] == "test_user"
    assert session["status"] == "active"
    assert session["current_phase_index"] == 0
    assert session["total_phases"] == 5
    assert session["current_phase"]["name"] == "Activation"


def test_protocol_template_session_lifecycle_advances_and_stops(client: TestClient) -> None:
    started = client.post(
        "/api/v1/protocols/templates/power_nap/session/start",
        params={"user_id": "u2"},
    ).json()
    session_id = started["session_id"]

    state = client.get(f"/api/v1/protocols/templates/session/{session_id}")
    assert state.status_code == 200
    assert state.json()["current_phase"]["name"] == "Quick Drop"

    next_phase = client.post(f"/api/v1/protocols/templates/session/{session_id}/next")
    assert next_phase.status_code == 200
    assert next_phase.json()["current_phase_index"] == 1
    assert next_phase.json()["current_phase"]["name"] == "Light Sleep"

    client.post(f"/api/v1/protocols/templates/session/{session_id}/next")
    completed = client.post(f"/api/v1/protocols/templates/session/{session_id}/next")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["current_phase"]["name"] == "Gentle Wake"

    stopped = client.post(f"/api/v1/protocols/templates/session/{session_id}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"


def test_protocol_template_session_lifecycle_rejects_unknown_session(client: TestClient) -> None:
    state = client.get("/api/v1/protocols/templates/session/not-a-session")
    advance = client.post("/api/v1/protocols/templates/session/not-a-session/next")
    stop = client.post("/api/v1/protocols/templates/session/not-a-session/stop")

    assert state.status_code == 404
    assert advance.status_code == 404
    assert stop.status_code == 404


def test_protocol_template_session_accepts_standalone_route_shape(client: TestClient) -> None:
    started = client.post(
        "/api/v1/protocols/session/start/deep_focus",
        params={"user_id": "u3"},
    )
    assert started.status_code == 200
    session_id = started.json()["session_id"]

    state = client.get(f"/api/v1/protocols/session/{session_id}")
    assert state.status_code == 200
    assert state.json()["protocol_id"] == "deep_focus"

    next_phase = client.post(f"/api/v1/protocols/session/{session_id}/next")
    assert next_phase.status_code == 200
    assert next_phase.json()["current_phase"]["name"] == "Focus Block 1"


def test_protocol_template_audio_is_a_queued_phase_scheduled_wav(
    render_client: TestClient,
) -> None:
    """The template render passes admission and custody and equals the direct render."""
    from fluctara.protocols.templates import render_protocol_template_wav

    response = render_client.post(
        "/api/v1/protocols/templates/deep_sleep_induction/audio",
        json={"duration_s": 0.3, "sample_rate": 8000, "bit_depth": 24},
        headers={"Idempotency-Key": "template-audio"},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    wav = response.content
    assert wav[:4] == b"RIFF"
    assert struct.unpack_from("<I", wav, 24)[0] == 8000
    assert struct.unpack_from("<H", wav, 34)[0] == 24
    assert int(response.headers["content-length"]) == len(wav)
    assert wav == render_protocol_template_wav(
        "deep_sleep_induction", duration_s=0.3, sample_rate=8000, bit_depth=24
    )


def test_protocol_template_audio_refuses_unknown_ids_and_unrenderable_requests(
    render_client: TestClient,
) -> None:
    """Unknown ids are 404 before admission; a missing key is 428; bounds and size are 422."""
    path = "/api/v1/protocols/templates/{}/audio"
    assert render_client.post(path.format("nope"), json={}).status_code == 404
    assert render_client.post(path.format("power_nap"), json={}).status_code == 428
    headers = {"Idempotency-Key": "template-invalid"}
    for body in (
        {"duration_s": 3601},
        {"duration_s": 3600, "sample_rate": 192000, "bit_depth": 32},
        {"duration_s": 0.0003, "sample_rate": 8000},
        {"sample_rate": 7999},
    ):
        response = render_client.post(path.format("deep_focus"), json=body, headers=headers)
        assert response.status_code == 422, (body, response.text)
        # Field-level errors, never Pydantic's documentation links.
        detail = response.json()["detail"]
        assert detail and all("url" not in item for item in detail)


def test_template_request_refuses_an_unknown_id_when_built_directly() -> None:
    """A stored request naming a template that no longer exists fails validation."""
    from pydantic import ValidationError

    from fluctara.api.v1.protocols import TemplateAudioRequest

    with pytest.raises(ValidationError, match="unknown protocol template"):
        TemplateAudioRequest.model_validate({"protocol_id": "retired_template"})


def test_standalone_session_start_refuses_an_unknown_template(client: TestClient) -> None:
    """Starting a session for an unknown template id is 404."""
    assert client.post("/api/v1/protocols/session/start/nope").status_code == 404
