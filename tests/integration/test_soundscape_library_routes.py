# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Soundscape library API contract
"""Authenticated route tests for catalogue, exact version, and package export."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import zipfile
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.audio import ENGINE_UNAVAILABLE


def test_catalogue_and_exact_version_routes_are_authenticated(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/audio/soundscape-library")
    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "fluctara.soundscape-library.v1"
    assert len(body["sources"]) == 7
    assert all(source["source_class"] == "procedural_synthetic" for source in body["sources"])

    version = client.get("/api/v1/audio/soundscape-library/procedural-gentle-rain/versions/1.0.0")
    assert version.status_code == 200
    assert version.json()["lifecycle"] == "active"
    history = client.get("/api/v1/audio/soundscape-library?include_withdrawn=true")
    assert len(history.json()["sources"]) == 8

    anonymous = TestClient(cast(FastAPI, client.app))
    assert anonymous.get("/api/v1/audio/soundscape-library").status_code == 401
    assert (
        anonymous.post(
            "/api/v1/audio/soundscape-library/build",
            json={"duration_seconds": 0.1, "sample_rate_hz": 8_000},
        ).status_code
        == 401
    )


def test_build_route_exports_deterministic_hash_bound_package(render_client: TestClient) -> None:
    pytest.importorskip("fluctara_engine")
    request = {
        "source_id": "procedural-gentle-rain",
        "source_version": "1.0.0",
        "sample_rate_hz": 8_000,
        "duration_seconds": 0.1,
    }
    # Two independent renders, not a replay of one key, must export identical bytes.
    build = "/api/v1/audio/soundscape-library/build"
    first = render_client.post(build, json=request, headers={"Idempotency-Key": "build-first"})
    second = render_client.post(build, json=request, headers={"Idempotency-Key": "build-second"})
    assert first.status_code == 200
    assert first.content == second.content
    assert first.headers["content-type"] == "application/zip"
    assert (
        first.headers["x-fluctara-soundscape-package-sha256"]
        == hashlib.sha256(first.content).hexdigest()
    )
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        passport = json.loads(archive.read("soundscape_passport.json"))
        assert passport["passed"] is True
        assert passport["rust_build_manifest"]["source"]["provenance"]["field_recording"] is False
        assert passport["carrier_integrity"]["status"] == "not_assessed_standalone_asset"
        assert first.headers["x-fluctara-soundscape-passport-sha256"] == passport["passport_sha256"]


def test_environmental_receipt_qualifies_exact_library_package(
    render_client: TestClient,
) -> None:
    pytest.importorskip("fluctara_engine")
    mix = render_client.post(
        "/api/v1/audio/environmental-mix",
        json={
            "soundscape_source_id": "procedural-gentle-rain",
            "sample_rate": 8_000,
            "duration_s": 0.1,
            "bit_depth": 16,
            "carrier_hz": 400.0,
            "modulation_hz": 10.0,
            "bed_gain_db": -36.0,
        },
        headers={"Idempotency-Key": "receipt-mix"},
    )
    assert mix.status_code == 200
    with zipfile.ZipFile(io.BytesIO(mix.content)) as archive:
        receipt = json.loads(archive.read("environmental_mix_receipt.json"))
    package = render_client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "source_version": "1.0.0",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
            "purpose": "programme_mix",
            "environmental_mix_receipt": receipt,
        },
        headers={"Idempotency-Key": "receipt-package"},
    )
    assert package.status_code == 200
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        passport = json.loads(archive.read("soundscape_passport.json"))
    assert passport["carrier_integrity"]["status"] == "verified_objective_signal_preservation_only"
    assert passport["carrier_integrity"]["receipt_sha256"] == receipt["receipt_sha256"]
    assert passport["rust_build_manifest"]["source_pcm_sha256"] == receipt["current_source_sha256"]

    # The receipt is genuine, but it proves the rain mix, not a package of the ocean.
    other = render_client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-ocean",
            "source_version": "1.0.0",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
            "purpose": "programme_mix",
            "environmental_mix_receipt": receipt,
        },
        headers={"Idempotency-Key": "receipt-other-source"},
    )
    assert (other.status_code, other.json()) == (
        422,
        {"detail": "carrier integrity receipt does not bind this source build"},
    )


@pytest.mark.parametrize(
    "extremes",
    [
        {"carrier_hz": 20.0, "modulation_hz": 100.0, "phase_offset": -6.283185307179586},
        {"carrier_amplitude": 1e-300, "seed": 18_446_744_073_709_551_615, "bed_gain_db": 0.0},
        {"true_peak_ceiling_dbtp": -60.0, "min_spectral_margin_db": 120.0},
        {"true_peak_ceiling_dbtp": 0.0, "min_spectral_margin_db": -60.0, "bed_gain_db": -120.0},
        {"protocol_type": "isochronic", "duty_cycle": 1e-300, "edge_samples": 4_410},
        {"protocol_type": "isochronic", "duty_cycle": 1.0, "min_temporal_margin_db": 120.0},
        {"spectral_half_width_hz": 0.0, "sample_rate": 192_000, "carrier_hz": 20_000.0},
        {"spectral_half_width_hz": 100.0, "min_temporal_margin_db": -60.0, "seed": 0},
    ],
)
def test_the_mixer_accepts_the_limits_of_every_mix_parameter(
    render_client: TestClient, extremes: dict[str, Any]
) -> None:
    """The request limits lie inside the mixer's, so none of them ends as a general refusal.

    The mix is rendered, or its receipt states which margin was missed.
    """
    pytest.importorskip("fluctara_engine")
    response = render_client.post(
        "/api/v1/audio/environmental-mix",
        json={"duration_s": 0.1, "sample_rate": 8_000, **extremes},
        headers={"Idempotency-Key": "mix-limits"},
    )
    if response.status_code != 200:
        assert response.status_code == 422
        assert response.json()["detail"]["environmental_mix_receipt"]["passed"] is False


def test_routes_fail_closed_for_unknown_withdrawn_and_malformed_requests(
    render_client: TestClient,
) -> None:
    client = render_client
    unknown = client.get(
        "/api/v1/audio/soundscape-library/procedural-gentle-thunder/versions/1.0.0"
    )
    assert (unknown.status_code, unknown.json()) == (
        404,
        {"detail": "soundscape source version not found"},
    )
    assert client.get("/api/v1/audio/soundscape-library/bad!/versions/1.0.0").status_code == 422
    unknown_build = client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-thunder",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
        },
        headers={"Idempotency-Key": "unknown-build"},
    )
    assert (unknown_build.status_code, unknown_build.json()) == (
        404,
        {"detail": "soundscape source version not found"},
    )
    withdrawn = client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "source_version": "0.9.0",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
        },
        headers={"Idempotency-Key": "withdrawn-build"},
    )
    assert withdrawn.status_code == 422
    assert "withdrawn" in withdrawn.json()["detail"]
    assert (
        client.post(
            "/api/v1/audio/soundscape-library/build",
            json={
                "source_id": "procedural-gentle-rain",
                "duration_seconds": 30.0,
                "sample_rate_hz": 192_000,
            },
            headers={"Idempotency-Key": "oversized-build"},
        ).status_code
        == 422
    )


def test_build_route_maps_native_unavailability_to_503(
    render_client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = render_client
    import fluctara.audio.soundscape_library as library

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("native unavailable")

    monkeypatch.setattr(library, "build_soundscape_package", unavailable)
    response = client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
        },
        headers={"Idempotency-Key": "unavailable-build"},
    )
    assert response.status_code == 503
    assert response.json() == {"detail": ENGINE_UNAVAILABLE}
    assert "audio engine unavailable: native unavailable" in caplog.text
    assert (
        client.post(
            "/api/v1/audio/soundscape-library/build",
            json={
                "source_id": "procedural-gentle-rain",
                "duration_seconds": 0.1,
                "sample_rate_hz": 8_000,
                "asset_path": "/tmp/untrusted.wav",
            },
            headers={"Idempotency-Key": "untrusted-asset-build"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/audio/soundscape-library/build",
            json={
                "source_id": "procedural-gentle-rain",
                "duration_seconds": 0.1,
                "sample_rate_hz": 8_000,
                "purpose": "programme_mix",
            },
            headers={"Idempotency-Key": "receiptless-mix-build"},
        ).status_code
        == 422
    )


def test_build_route_refuses_oversized_and_standalone_receipts(
    render_client: TestClient,
) -> None:
    """Reject receipts exceeding 65,536 bytes and receipts attached to standalone assets."""
    oversized = render_client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "duration_seconds": 0.1,
            "sample_rate_hz": 8_000,
            "purpose": "programme_mix",
            "environmental_mix_receipt": {"padding": "x" * 66_000},
        },
        headers={"Idempotency-Key": "oversized-receipt-build"},
    )
    assert oversized.status_code == 422
    assert "65,536" in str(oversized.json())

    standalone = render_client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "duration_seconds": 0.1,
            "sample_rate_hz": 8_000,
            "purpose": "standalone_asset",
            "environmental_mix_receipt": {"passed": True},
        },
        headers={"Idempotency-Key": "standalone-receipt-build"},
    )
    assert standalone.status_code == 422
    assert "standalone_asset" in str(standalone.json())


def test_audio_window_fills_then_the_next_test_starts_empty(render_client: TestClient) -> None:
    """The session app's audio limiter must not keep its budget after this test returns."""
    statuses = [render_client.get("/api/v1/audio/rate-limit-probe").status_code for _ in range(31)]
    assert 429 not in statuses[:-1]
    assert statuses[-1] == 429


def test_environmental_mix_isochronic_and_nyquist_probe_band_refusal(
    render_client: TestClient,
) -> None:
    """Render an isochronic environmental mix and map engine ValueError refusals to 422."""
    pytest.importorskip("fluctara_engine")
    isochronic = render_client.post(
        "/api/v1/audio/environmental-mix",
        json={
            "protocol_type": "isochronic",
            "soundscape_source_id": "procedural-gentle-rain",
            "sample_rate": 8_000,
            "duration_s": 0.1,
            "bit_depth": 16,
            "carrier_hz": 400.0,
            "modulation_hz": 10.0,
            "bed_gain_db": -36.0,
        },
        headers={"Idempotency-Key": "isochronic-env-mix"},
    )
    assert isochronic.status_code == 200
    assert isochronic.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(isochronic.content)) as archive:
        receipt = json.loads(archive.read("environmental_mix_receipt.json"))
    assert receipt["passed"] is True
    assert any(p["probe_id"] == "api-isochronic-carrier" for p in receipt["probes"])

    nyquist_probe = render_client.post(
        "/api/v1/audio/environmental-mix",
        json={
            "protocol_type": "binaural",
            "soundscape_source_id": "procedural-gentle-rain",
            "sample_rate": 8_000,
            "duration_s": 0.1,
            "bit_depth": 16,
            "carrier_hz": 3950.0,
            "modulation_hz": 10.0,
            "spectral_half_width_hz": 50.0,
            "bed_gain_db": -36.0,
        },
        headers={"Idempotency-Key": "nyquist-probe-band-mix"},
    )
    assert nyquist_probe.status_code == 422
    assert "probe_band_exceeds_nyquist" in str(nyquist_probe.json()["detail"])

    # The left ear's band ends below 4 kHz, the right ear's, 40 Hz higher, does not.
    second_ear = render_client.post(
        "/api/v1/audio/environmental-mix",
        json={
            "protocol_type": "binaural",
            "soundscape_source_id": "procedural-gentle-rain",
            "sample_rate": 8_000,
            "duration_s": 0.1,
            "bit_depth": 16,
            "carrier_hz": 3930.0,
            "modulation_hz": 40.0,
            "spectral_half_width_hz": 50.0,
            "bed_gain_db": -36.0,
        },
        headers={"Idempotency-Key": "nyquist-second-ear-mix"},
    )
    assert (second_ear.status_code, second_ear.json()) == (
        422,
        {"detail": "secondary_probe_band_exceeds_nyquist:api-binaural-carrier"},
    )


def test_malformed_mix_receipt_keeps_native_decoder_details_private(
    render_client: TestClient,
) -> None:
    """A real incomplete receipt reaches the Rust decoder and receives a stable refusal."""
    response = render_client.post(
        "/api/v1/audio/soundscape-library/build",
        json={
            "source_id": "procedural-gentle-rain",
            "sample_rate_hz": 8_000,
            "duration_seconds": 0.1,
            "purpose": "programme_mix",
            "environmental_mix_receipt": {"passed": True},
        },
        headers={"Idempotency-Key": "incomplete-mix-receipt"},
    )
    if importlib.util.find_spec("fluctara_engine") is None:
        assert (response.status_code, response.json()) == (503, {"detail": ENGINE_UNAVAILABLE})
        return
    assert (response.status_code, response.json()) == (
        422,
        {"detail": "Invalid soundscape request"},
    )
