# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sonification Routes
"""Real-application tests for authenticated COSMIC audition packages."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import zipfile
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
from fluctara.cosmic.provenance import get_cosmic_record_store
from fluctara.cosmic.sonification import SonificationRenderError
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    authenticated = TestClient(create_app())
    authenticated.headers["Authorization"] = (
        f"Bearer {create_token('sonification_user', _AUTH_SECRET)}"
    )
    return authenticated


def _request() -> dict[str, Any]:
    record = get_cosmic_record_store().get_record("catalogue:sirius:j2000")
    assert record is not None
    return {
        "schema_version": "fluctara.cosmic-sonification-request.v1",
        "compiled_at": "2026-08-26T12:00:00Z",
        "dataset": {
            "dataset_id": "sirius-demo",
            "dataset_version": "1",
            "source_records": [record.model_dump(mode="json")],
            "points": [
                {
                    "time_offset_ns": 0,
                    "source_record_ids": ["catalogue:sirius:j2000"],
                    "values": {"brightness": 0.0},
                },
                {
                    "time_offset_ns": 1_000_000_000,
                    "source_record_ids": ["catalogue:sirius:j2000"],
                    "values": {"brightness": 1.0},
                },
            ],
        },
        "config": {
            "sample_rate_hz": 8_000,
            "frames_per_point": 800,
            "mappings": [
                {
                    "mapping_id": "pitch",
                    "dimension_id": "brightness",
                    "parameter": "frequency_hz",
                    "input_minimum": 0.0,
                    "input_maximum": 1.0,
                    "output_minimum": 220.0,
                    "output_maximum": 440.0,
                }
            ],
        },
    }


def test_schema_is_discoverable_and_compile_requires_authentication(client: TestClient) -> None:
    schema = client.get("/api/v1/cosmic/sonification/schema")
    assert schema.status_code == 200
    assert schema.json()["request_schema_id"] == "fluctara.cosmic-sonification-request.v1"
    anonymous = TestClient(cast(FastAPI, client.app))
    assert anonymous.post("/api/v1/cosmic/sonification/compile", json=_request()).status_code == 401


def test_compile_route_returns_deterministic_audition_package(client: TestClient) -> None:
    first = client.post("/api/v1/cosmic/sonification/compile", json=_request())
    second = client.post("/api/v1/cosmic/sonification/compile", json=_request())
    assert first.status_code == 200
    assert first.content == second.content
    assert first.headers["content-type"] == "application/zip"
    assert first.headers["x-fluctara-sonification-authority"] == "representation-only"
    assert (
        first.headers["x-fluctara-sonification-package-sha256"]
        == hashlib.sha256(first.content).hexdigest()
    )
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        passport = json.loads(archive.read("mapping_passport.json"))
        receipt = json.loads(archive.read("build_receipt.json"))
        quality = json.loads(archive.read("quality_receipt.json"))
        assert passport["authority"].startswith("sonification representation only")
        assert passport["source_records"][0]["record_id"] == "catalogue:sirius:j2000"
        assert receipt["quality_passed"] is True
        assert quality["passed"] is True
        assert (
            first.headers["x-fluctara-sonification-passport-sha256"] == passport["passport_sha256"]
        )
        assert archive.read("audition.wav").startswith(b"RIFF")
        assert b"does not demonstrate influence" in archive.read("audition_transcript.txt")


def test_route_refuses_an_audition_that_fails_the_quality_gate(client: TestClient) -> None:
    """A valid but tiny low-pitch audition keeps a DC offset, so the gate refuses it with 422."""
    request = _request()
    # Two 80-frame points at 48 kHz hold an 80 Hz tone for about a quarter cycle.
    request["config"].update(sample_rate_hz=48_000, frames_per_point=80, default_amplitude=0.25)
    request["config"]["mappings"][0].update(output_minimum=80.0, output_maximum=80.0)
    response = client.post("/api/v1/cosmic/sonification/compile", json=request)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail.startswith("audio quality gate failed: ")
    assert "abs_dc_linear" in detail


def test_route_maps_compiler_rejection_and_unavailability(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import fluctara.api.v1.cosmic as cosmic_api

    rejected = _request()
    rejected["dataset"]["points"][0]["values"]["brightness"] = 2.0
    rejected["config"]["mappings"][0]["outlier_policy"] = "reject"
    response = client.post("/api/v1/cosmic/sonification/compile", json=rejected)
    assert (response.status_code, response.json()) == (
        422,
        {"detail": "outlier rejected for dimension brightness"},
    )

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise SonificationRenderError("Rust renderer returned an unexpected PCM shape")

    monkeypatch.setattr(cosmic_api, "compile_sonification", unavailable)
    with caplog.at_level(logging.WARNING, logger="fluctara.api.v1.cosmic"):
        response = client.post("/api/v1/cosmic/sonification/compile", json=_request())
    # The renderer diagnostic reaches the log only; the caller reads the engine sentence.
    assert (response.status_code, response.json()) == (
        503,
        {"detail": ENGINE_UNAVAILABLE},
    )
    assert ENGINE_UNAVAILABLE == (
        "The audio engine cannot render this request right now. Please try again later."
    )
    assert "unexpected PCM shape" in caplog.text
    assert "Rust" not in response.text

    def unrelated_fault(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("internal-fault-marker")

    monkeypatch.setattr(cosmic_api, "compile_sonification", unrelated_fault)
    faulting = TestClient(client.app, headers=dict(client.headers), raise_server_exceptions=False)
    try:
        response = faulting.post("/api/v1/cosmic/sonification/compile", json=_request())
    finally:
        faulting.close()
    # Only the renderer's own error class is a 503; any other fault stays a server error.
    assert response.status_code == 500
    assert "internal-fault-marker" not in response.text
