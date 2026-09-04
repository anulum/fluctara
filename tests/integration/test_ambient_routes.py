# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient HTTP acceptance
"""Mounted application auth, binary source delivery and limiter separation."""

from __future__ import annotations

import json
import struct
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import Message

from fluctara.api.v1.ambient import ambient_admission, ambient_chunk
from fluctara.audio.ambient_admission import AmbientAdmission
from fluctara.contracts.ambient_playback import (
    AMBIENT_CHUNK_PATH,
    AmbientChunkHeader,
    AmbientChunkRequest,
)
from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, create_token, get_auth_secret

FIXTURE = Path(__file__).parents[1] / "fixtures" / "ambient_chunks_v1.json"


@pytest.fixture
def audio_client(client: TestClient) -> Iterator[TestClient]:
    app = cast(FastAPI, client.app)
    admission = AmbientAdmission()
    app.dependency_overrides[ambient_admission] = lambda: admission
    try:
        yield client
    finally:
        del app.dependency_overrides[ambient_admission]


def body(**updates: object) -> dict[str, object]:
    return {**json.loads(FIXTURE.read_text())["valid"], **updates}


def test_mounted_route_uses_process_wide_admission(client: TestClient) -> None:
    pytest.importorskip("fluctara_engine")
    admission = ambient_admission()
    before = admission.observations().get("completed", 0)
    assert client.post(AMBIENT_CHUNK_PATH, json=body(frame_count=1)).status_code == 200
    assert ambient_admission() is admission
    assert admission.observations()["completed"] == before + 1


async def test_pre_render_disconnect_does_not_admit_work() -> None:
    async def disconnected() -> Message:
        return {"type": "http.disconnect"}

    request = Request(
        {"type": "http", "method": "POST", "path": AMBIENT_CHUNK_PATH}, receive=disconnected
    )
    admission = AmbientAdmission()
    response = await ambient_chunk(
        AmbientChunkRequest.model_validate(body()), request, "disconnected", admission
    )
    assert response.status_code == 499
    assert admission.observations()["window_admissions"] == 0


@pytest.mark.parametrize("kind", ["rain", "forest", "stream", "ocean", "wind", "fire", "night"])
@pytest.mark.parametrize("rate", [44100, 48000])
def test_real_app_delivers_native_binary_intervals(
    audio_client: TestClient, kind: str, rate: int
) -> None:
    pytest.importorskip("fluctara_engine")
    response = audio_client.post(
        AMBIENT_CHUNK_PATH,
        json=body(source_id=f"procedural-gentle-{kind}", sample_rate_hz=rate, frame_count=rate * 2),
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    size = struct.unpack_from("<I", response.content)[0]
    header = AmbientChunkHeader.model_validate_json(response.content[4 : 4 + size])
    payload = response.content[4 + size :]
    assert len(payload) == rate * 2 * 4
    assert header.pcm_sha256 == sha256(payload).hexdigest()
    assert header.kind == kind


def test_cookie_csrf_and_anonymous_requests_are_enforced(audio_client: TestClient) -> None:
    pytest.importorskip("fluctara_engine")
    with TestClient(audio_client.app) as anonymous:
        assert anonymous.post(AMBIENT_CHUNK_PATH, json=body(frame_count=64)).status_code == 401
        anonymous.cookies.set(ACCESS_COOKIE, create_token("ambient-cookie", get_auth_secret()))
        anonymous.cookies.set(CSRF_COOKIE, "test-csrf")
        assert anonymous.post(AMBIENT_CHUNK_PATH, json=body(frame_count=64)).status_code == 403
        response = anonymous.post(
            AMBIENT_CHUNK_PATH, json=body(frame_count=64), headers={"X-CSRF-Token": "test-csrf"}
        )
        assert response.status_code == 200


@pytest.mark.parametrize(
    ("updates", "status", "code"),
    [
        ({"source_id": "unknown"}, 404, "ambient_source_unknown"),
        ({"source_version": "0.9.0"}, 410, "ambient_source_inactive"),
        ({"start_frame": 1800 * 48000}, 422, "ambient_source_window_exceeded"),
    ],
)
def test_http_errors_are_stable_and_private(
    audio_client: TestClient,
    updates: dict[str, object],
    status: int,
    code: str,
) -> None:
    response = audio_client.post(AMBIENT_CHUNK_PATH, json=body(**updates))
    assert response.status_code == status
    assert response.json()["detail"] == {"code": code, "request_id": "source-preview-1"}
    assert response.headers["cache-control"] == "private, no-store"


def test_invalid_allocations_are_422(audio_client: TestClient) -> None:
    response = audio_client.post(
        AMBIENT_CHUNK_PATH, json=json.loads(FIXTURE.read_text())["invalid"]
    )
    assert response.status_code == 422


def test_native_missing_returns_503(
    audio_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    native = pytest.importorskip("fluctara_engine")
    monkeypatch.delattr(native, "py_build_procedural_soundscape_asset")
    response = audio_client.post(AMBIENT_CHUNK_PATH, json=body(frame_count=1))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "ambient_renderer_unavailable"


def test_audio_limit_does_not_double_charge_chunks_and_new_limit_still_applies(
    audio_client: TestClient,
) -> None:
    pytest.importorskip("fluctara_engine")
    for _ in range(120):
        assert audio_client.post(AMBIENT_CHUNK_PATH, json=body(frame_count=1)).status_code == 200
    rejected = audio_client.post(AMBIENT_CHUNK_PATH, json=body(frame_count=1))
    assert rejected.status_code == 429
    assert rejected.headers["retry-after"] == "60"
    assert rejected.json()["detail"]["code"] == "ambient_rate_limited"
