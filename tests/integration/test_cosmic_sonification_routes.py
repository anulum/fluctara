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
import zipfile
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.cosmic.provenance import get_cosmic_record_store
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


def test_route_maps_compiler_rejection_and_unavailability(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import fluctara.api.v1.cosmic as cosmic_api

    rejected = _request()
    rejected["dataset"]["points"][0]["values"]["brightness"] = 2.0
    rejected["config"]["mappings"][0]["outlier_policy"] = "reject"
    response = client.post("/api/v1/cosmic/sonification/compile", json=rejected)
    assert response.status_code == 422
    assert "outlier rejected" in response.json()["detail"]

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("native renderer unavailable")

    monkeypatch.setattr(cosmic_api, "compile_sonification", unavailable)
    response = client.post("/api/v1/cosmic/sonification/compile", json=_request())
    assert response.status_code == 503
    assert response.json()["detail"] == "native renderer unavailable"
