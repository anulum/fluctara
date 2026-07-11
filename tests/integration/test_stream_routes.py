# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream routes tests
"""Integration tests for signed-URL audio streaming endpoints."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.platform.stream_tokens import create_stream_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app():  # noqa: ANN201 - FastAPI app, mirrors existing suite style
    return create_app()


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(tmp_path))


@pytest.fixture
def authed(app) -> Iterator[TestClient]:  # noqa: ANN001 — fixture param, mirrors suite style
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    yield client


@pytest.fixture
def anon(app) -> Iterator[TestClient]:  # noqa: ANN001 — fixture param, mirrors suite style
    yield TestClient(app)


def _token_for(authed: TestClient, protocol_id: str = "power_nap", duration_s: float = 1.0) -> str:
    resp = authed.post(
        "/api/v1/stream/tokens",
        json={"protocol_id": protocol_id, "duration_s": duration_s},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


class TestIssueToken:
    def test_returns_token_and_signed_url(self, authed: TestClient) -> None:
        resp = authed.post(
            "/api/v1/stream/tokens",
            json={"protocol_id": "deep_sleep_induction", "duration_s": 300},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["token"]
        assert body["url"] == f"/api/v1/stream/audio?token={body['token']}"
        assert body["expires_in"] > 60
        assert body["content_type"] == "audio/wav"

    def test_unknown_protocol_is_404(self, authed: TestClient) -> None:
        resp = authed.post("/api/v1/stream/tokens", json={"protocol_id": "nope"})
        assert resp.status_code == 404

    def test_requires_bearer_auth(self, anon: TestClient) -> None:
        resp = anon.post("/api/v1/stream/tokens", json={"protocol_id": "power_nap"})
        assert resp.status_code == 401


class TestStreamAudio:
    def test_valid_token_streams_wav(self, authed: TestClient) -> None:
        token = _token_for(authed)
        resp = authed.get(f"/api/v1/stream/audio?token={token}")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/wav"
        assert resp.content[:4] == b"RIFF"

    def test_stream_needs_no_bearer_header(self, authed: TestClient, anon: TestClient) -> None:
        token = _token_for(authed)
        resp = anon.get(f"/api/v1/stream/audio?token={token}")
        assert resp.status_code == 200
        assert resp.content[:4] == b"RIFF"

    def test_range_request_returns_partial_content(self, authed: TestClient) -> None:
        token = _token_for(authed)
        resp = authed.get(
            f"/api/v1/stream/audio?token={token}",
            headers={"Range": "bytes=0-99"},
        )
        assert resp.status_code == 206
        assert resp.headers["content-range"].startswith("bytes 0-99/")
        assert len(resp.content) == 100

    def test_invalid_token_is_401(self, authed: TestClient) -> None:
        resp = authed.get("/api/v1/stream/audio?token=bogus.signature")
        assert resp.status_code == 401

    def test_token_for_unknown_protocol_is_404(self, authed: TestClient) -> None:
        token = create_stream_token(
            _AUTH_SECRET,
            protocol_id="does_not_exist",
            duration_s=1.0,
            sample_rate=44100,
            bit_depth=16,
            amplitude_scale=1.0,
            ttl_s=3600,
        )
        resp = authed.get(f"/api/v1/stream/audio?token={token}")
        assert resp.status_code == 404

    def test_missing_token_is_422(self, authed: TestClient) -> None:
        resp = authed.get("/api/v1/stream/audio")
        assert resp.status_code == 422
