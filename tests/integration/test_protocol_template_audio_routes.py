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
