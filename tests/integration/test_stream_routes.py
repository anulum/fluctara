# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream routes tests
"""Integration tests for signed-URL audio streaming endpoints."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.platform.stream_tokens import (
    INVALID_STREAM_TOKEN_MESSAGE,
    RETIRED_STREAM_TOKEN_MESSAGE,
    create_stream_token,
)
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    application = create_app()
    with TestClient(application):
        yield application


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_STREAM_CACHE_DIR", str(tmp_path))


@pytest.fixture
def authed(app: FastAPI) -> Iterator[TestClient]:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    yield client


@pytest.fixture
def anon(app: FastAPI) -> Iterator[TestClient]:
    yield TestClient(app)


def _token_for(authed: TestClient, protocol_id: str = "power_nap", duration_s: float = 1.0) -> str:
    resp = authed.post(
        "/api/v1/stream/tokens",
        json={"protocol_id": protocol_id, "duration_s": duration_s},
    )
    assert resp.status_code == 200, resp.text
    activated = authed.post(
        "/api/v1/stream/activate",
        json={
            "token": resp.json()["token"],
            "intent_id": "stream-test",
        },
    )
    assert activated.status_code == 200, activated.text
    return cast("str", activated.json()["token"])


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

    def test_a_render_beyond_the_wav_size_limit_is_422(self, authed: TestClient) -> None:
        """A prepared stream must be encodable as one WAV file."""
        resp = authed.post(
            "/api/v1/stream/tokens",
            json={"protocol_id": "deep_focus", "sample_rate": 192000, "bit_depth": 32},
        )
        assert (resp.status_code, resp.json()) == (
            422,
            {"detail": "the render would exceed the 4 GiB WAV size limit"},
        )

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

    @pytest.mark.parametrize("token", ["abc.é", "abc.abcd", "abc." + ("A" * 64)])
    def test_a_malformed_signature_is_401(self, authed: TestClient, token: str) -> None:
        """Non-ASCII, short, and uppercase signatures are 401, not a comparison error."""
        response = authed.get("/api/v1/stream/audio", params={"token": token})
        assert response.status_code == 401
        assert response.json()["detail"] == INVALID_STREAM_TOKEN_MESSAGE

    def test_invalid_token_is_401(self, authed: TestClient) -> None:
        resp = authed.get("/api/v1/stream/audio?token=bogus.signature")
        assert resp.status_code == 401

    def test_raw_secret_token_is_refused(self, authed: TestClient) -> None:
        """A token signed with the raw secret, the previous derivation, is refused."""
        payload = {
            "pid": "power_nap",
            "dur": 1.0,
            "sr": 44100,
            "bd": 16,
            "amp": 1.0,
            "exp": int(time.time()) + 3600,
            "uid": "test_user",
            "admission": "adm-old",
        }
        payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        signature = hmac.new(
            _AUTH_SECRET.encode(), payload_b64.encode(), hashlib.sha256
        ).hexdigest()
        response = authed.get(f"/api/v1/stream/audio?token={payload_b64}.{signature}")
        assert response.status_code == 401
        assert response.json()["detail"] == RETIRED_STREAM_TOKEN_MESSAGE

    def test_legacy_token_without_admission_is_refused(self, authed: TestClient) -> None:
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
        assert resp.status_code == 403

    def test_missing_token_is_422(self, authed: TestClient) -> None:
        resp = authed.get("/api/v1/stream/audio")
        assert resp.status_code == 422


def test_preparation_activation_playback_and_cancel(authed: TestClient) -> None:
    base = "/api/v1/membership/listening"
    prepared = authed.post(
        "/api/v1/stream/tokens",
        json={
            "protocol_id": "power_nap",
            "duration_s": 1,
        },
    ).json()
    assert authed.get(prepared["url"]).status_code == 403
    assert authed.get(base).json()["usage"]["used"] == 0
    body = {"token": prepared["token"], "intent_id": "one"}
    activated = authed.post("/api/v1/stream/activate", json=body).json()
    repeated = authed.post("/api/v1/stream/activate", json=body).json()
    assert repeated["admission_id"] == activated["admission_id"]
    assert authed.get(base).json()["usage"]["used"] == 1
    for _ in range(2):
        response = authed.get(activated["url"], headers={"Range": "bytes=0-99"})
        assert response.status_code == 206
        assert response.content[:4] == b"RIFF"
    admission = activated["admission_id"]
    assert authed.post(f"{base}/admissions/{admission}/cancel").json() == {"cancelled": True}
    assert authed.get(activated["url"]).status_code == 403
    assert authed.get(base).json()["usage"]["used"] == 0


def test_activation_is_owner_bound_and_duration_limited(authed: TestClient) -> None:
    prepared = authed.post(
        "/api/v1/stream/tokens",
        json={
            "protocol_id": "power_nap",
            "duration_s": 1201,
        },
    ).json()
    body = {"token": prepared["token"], "intent_id": "one"}
    refused = authed.post("/api/v1/stream/activate", json=body)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "Session duration exceeds the plan limit"},
    )
    authed.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
    assert authed.post("/api/v1/stream/activate", json=body).status_code == 403


def test_render_failures_after_admission_are_answered_without_serving(
    app: FastAPI, authed: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A template the cache cannot find is 404; an admission cancelled mid-render is 403."""
    from fluctara.api.v1 import stream as stream_module

    prepared = authed.post(
        "/api/v1/stream/tokens", json={"protocol_id": "power_nap", "duration_s": 1}
    ).json()
    activated = authed.post(
        "/api/v1/stream/activate", json={"token": prepared["token"], "intent_id": "render"}
    ).json()
    real_render = vars(stream_module)["render_to_cache"]

    def missing(*_args: object, **_kwargs: object) -> Path:
        """Fail as the cache does for an unknown template."""
        raise KeyError("power_nap")

    monkeypatch.setattr(stream_module, "render_to_cache", missing)
    assert authed.get(activated["url"]).status_code == 404

    def cancelled_while_rendering(*args: object, **kwargs: object) -> Path:
        """Cancel the admission, then finish the render."""
        app.state.listening_store.cancel(activated["admission_id"], "test_user")
        return cast("Path", real_render(*args, **kwargs))

    monkeypatch.setattr(stream_module, "render_to_cache", cancelled_while_rendering)
    response = authed.get(activated["url"])
    assert response.status_code == 403
    assert "cancelled" in response.text


def test_a_full_stream_cache_asks_to_come_back(authed: TestClient) -> None:
    """Without room for the file the answer is 503 with the time to wait."""
    prepared = authed.post(
        "/api/v1/stream/tokens", json={"protocol_id": "power_nap", "duration_s": 1}
    ).json()
    activated = authed.post(
        "/api/v1/stream/activate", json={"token": prepared["token"], "intent_id": "full"}
    ).json()
    os.environ["FLUCTARA_STREAM_CACHE_MAX_BYTES"] = "1"
    try:
        refused = authed.get(activated["url"])
    finally:
        del os.environ["FLUCTARA_STREAM_CACHE_MAX_BYTES"]
    assert (refused.status_code, refused.headers["retry-after"]) == (503, "60")
    assert refused.json()["detail"].startswith("Too many streams are being prepared")
    assert authed.get(activated["url"]).status_code == 200
