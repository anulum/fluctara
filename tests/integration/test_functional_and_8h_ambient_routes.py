# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Functional carrier and 8-hour ambient session integration tests
"""Verify functional carrier APIs, 8-hour soundscape builds, and 14,400-chunk metering."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from fluctara.api.v1 import ambient
from fluctara.audio.ambient_admission import AmbientAdmission
from fluctara.audio.quality import decode_wav
from fluctara.billing.listening_store import ListeningStore
from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH
from fluctara.middleware.quota_manager import (
    LISTENING_ADMISSION_HEADER,
    QuotaManagerMiddleware,
)
from fluctara.platform.membership import Tier
from tests.asgi_call_support import answer, handler_app


def test_functional_carrier_catalogue_render_and_dose_routes(client: TestClient) -> None:
    pytest.importorskip("fluctara_engine")
    cat = client.get("/api/v1/audio/functional-carriers/catalogue")
    assert cat.status_code == 200
    body = cat.json()
    assert len(body["tunings"]) == 5
    assert len(body["voicings"]) == 5

    for payload, expected_stage in (
        (
            {
                "mode": "harmonic_triad",
                "tuning": "verdi_432",
                "voicing": "major_just",
                "beat_hz": 7.83,
                "duration_s": 1.0,
                "sample_rate_hz": 48_000,
                "bit_depth": 24,
            },
            "cultural",
        ),
        (
            {
                "mode": "harmonic_triad",
                "tuning": "cosmic_octave_136_10",
                "voicing": "golden_phi",
                "beat_hz": 6.0,
                "duration_s": 1.0,
                "sample_rate_hz": 48_000,
                "bit_depth": 24,
            },
            "cultural",
        ),
        (
            {
                "mode": "harmonic_triad",
                "tuning": "schumann_harmonic_7_83",
                "voicing": "schumann_modes",
                "beat_hz": 7.83,
                "duration_s": 1.0,
                "sample_rate_hz": 48_000,
                "bit_depth": 24,
            },
            "exploratory",
        ),
        (
            {
                "mode": "velvet_pink",
                "alpha": 1.0,
                "center_hz": 220.0,
                "q_factor": 5.0,
                "beat_hz": 10.0,
                "envelope_depth": 0.65,
                "duration_s": 1.0,
                "sample_rate_hz": 48_000,
                "bit_depth": 24,
            },
            "exploratory",
        ),
    ):
        resp = client.post("/api/v1/audio/functional-carriers/render", json=payload)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/wav")
        assert resp.headers["x-fluctara-claim-stage"] == expected_stage
        lufs = float(resp.headers["x-fluctara-integrated-lufs"])
        dbtp = float(resp.headers["x-fluctara-true-peak-dbtp"])
        laeq = float(resp.headers["x-fluctara-laeq-dba"])
        assert dbtp <= -0.95
        assert -36.0 <= lufs <= -15.8
        assert 50.0 <= laeq <= 95.0
        decoded, fmt = decode_wav(resp.content)
        assert decoded.shape == (48_000, 2)
        assert fmt["sample_rate"] == 48_000

    # Invalid Nyquist / tiny frame budget returns 422.
    bad_budget = client.post(
        "/api/v1/audio/functional-carriers/render",
        json={"duration_s": 1e-9, "sample_rate_hz": 48_000},
    )
    assert bad_budget.status_code == 422

    # Sub-20 Hz lower dichotic voice returns fixed caller-safe 422 refusal sentence.
    bad_band = client.post(
        "/api/v1/audio/functional-carriers/render",
        json={"mode": "harmonic_triad", "root_hz": 55.0, "beat_hz": 100.0},
    )
    assert bad_band.status_code == 422
    assert bad_band.json()["detail"] == (
        "Requested functional carrier parameters fall outside the audible "
        "dichotic band or loudness envelope."
    )

    dose = client.post(
        "/api/v1/audio/functional-carriers/dose",
        json={"estimated_laeq_dba": 78.0, "elapsed_seconds": 28_800.0},
    )
    assert dose.status_code == 200
    dose_json = dose.json()
    assert dose_json["status"] == "caution"
    assert 60.0 < dose_json["dose_percent_80dba_8h"] < 65.0

    anonymous = TestClient(cast(FastAPI, client.app))
    assert anonymous.get("/api/v1/audio/functional-carriers/catalogue").status_code == 401


def test_extended_eight_hour_soundscape_library_and_boundary_chunks(client: TestClient) -> None:
    pytest.importorskip("fluctara_engine")
    ext = client.get(
        "/api/v1/audio/soundscape-library?include_withdrawn=true&include_extended=true"
    )
    assert ext.status_code == 200
    sources = ext.json()["sources"]
    assert len(sources) == 15
    extended_ocean = [
        s
        for s in sources
        if s["source_id"] == "procedural-gentle-ocean" and s["version"] == "1.1.0"
    ]
    assert len(extended_ocean) == 1
    assert extended_ocean[0]["approved_use_window_seconds"] == 28_800

    # Render genuine Rust procedural chunks at 0s, 4h (14,400s), and 7h59m58s..8h (28,798..28,800s).
    app = cast(FastAPI, client.app)
    app.dependency_overrides[ambient.ambient_admission] = lambda: AmbientAdmission()
    try:
        for idx, start_sec in enumerate((0, 14_400, 28_798)):
            resp = client.post(
                AMBIENT_CHUNK_PATH,
                json={
                    "schema_version": "fluctara.ambient-chunk-request.v1",
                    "source_id": "procedural-gentle-ocean",
                    "source_version": "1.1.0",
                    "sample_rate_hz": 48_000,
                    "start_frame": start_sec * 48_000,
                    "frame_count": 96_000,
                    "request_id": f"eight-hour-{idx}",
                    "playback_epoch": 1,
                    "selection_revision": 1,
                },
            )
            assert resp.status_code == 200, resp.text
            assert len(resp.content) > 96_000 * 4

        overflow = client.post(
            AMBIENT_CHUNK_PATH,
            json={
                "schema_version": "fluctara.ambient-chunk-request.v1",
                "source_id": "procedural-gentle-ocean",
                "source_version": "1.1.0",
                "sample_rate_hz": 48_000,
                "start_frame": 28_799 * 48_000,
                "frame_count": 96_000,
                "request_id": "eight-hour-overflow",
                "playback_epoch": 1,
                "selection_revision": 1,
            },
        )
        assert overflow.status_code == 422
        assert overflow.json()["detail"]["code"] == "ambient_source_window_exceeded"
    finally:
        app.dependency_overrides.pop(ambient.ambient_admission, None)


@pytest.mark.anyio
async def test_eight_hour_14400_ambient_chunks_succeed_under_admitted_session() -> None:
    """Prove 14,400 consecutive 2-second chunks (8 hours) never trip the 10,000-request cap."""
    store = ListeningStore(":memory:")
    try:
        now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
        # Single continuous 8-hour (28,800 s) admission:
        admission = store.admit(
            "listener-8h",
            "intent-sleep-8h",
            "plan:sleep-architecture-8h",
            28_800.0,
            Tier.ENTERPRISE,
            now,
        )
        assert store.start(admission.admission_id, "listener-8h") is True

        fake_app = FastAPI()
        fake_app.state.listening_store = store

        async def ok_next(_request: Request) -> Response:
            return PlainTextResponse("chunk-ok", status_code=200)

        # Configure middleware with the 10,000-request premium daily cap so an
        # unadmitted 14,400-chunk stream would fail with 429 at chunk 10,001.
        middleware = QuotaManagerMiddleware(handler_app(ok_next), default_tier="premium")

        def make_chunk_request(uid: str, admission_header: str | None) -> Request:
            raw_headers = []
            if admission_header is not None:
                raw_headers.append(
                    (
                        LISTENING_ADMISSION_HEADER.lower().encode("latin-1"),
                        admission_header.encode("latin-1"),
                    )
                )
            req = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "path": AMBIENT_CHUNK_PATH,
                    "headers": raw_headers,
                    "client": ("127.0.0.1", 50000),
                    "app": fake_app,
                }
            )
            req.state.user_id = uid
            req.state.tier = "premium"
            return req

        # Dispatch all 14,400 two-second chunks of an 8-hour session (> 10,000 daily cap!).
        for _ in range(14_400):
            res = await answer(
                middleware,
                make_chunk_request("listener-8h", admission.admission_id),
            )
            assert res.status_code == 200

        assert store.ambient_seconds_used(admission.admission_id, "listener-8h") == 28_800.0
        assert middleware._counters["listener-8h"]["_total"] == 0

        # Exhaust the 64 s prefetch slack (32 chunks) and verify chunk 14,433 falls back to _total.
        for _ in range(32):
            res = await answer(
                middleware,
                make_chunk_request("listener-8h", admission.admission_id),
            )
            assert res.status_code == 200
        assert middleware._counters["listener-8h"]["_total"] == 0

        overflow_res = await answer(
            middleware,
            make_chunk_request("listener-8h", admission.admission_id),
        )
        assert overflow_res.status_code == 200
        assert middleware._counters["listener-8h"]["_total"] == 1

        # Store fault inside _meter_admitted_ambient_chunk degrades safely to standard quota:
        fault_app = FastAPI()
        fault_app.state.listening_store = object()
        fault_mw = QuotaManagerMiddleware(handler_app(ok_next), default_tier="premium")
        fault_req = Request(
            {
                "type": "http",
                "method": "POST",
                "path": AMBIENT_CHUNK_PATH,
                "headers": [
                    (
                        LISTENING_ADMISSION_HEADER.lower().encode("latin-1"),
                        admission.admission_id.encode("latin-1"),
                    )
                ],
                "client": ("127.0.0.1", 50000),
                "app": fault_app,
            }
        )
        fault_req.state.user_id = "listener-fault"
        fault_req.state.tier = "premium"
        fault_res = await answer(fault_mw, fault_req)
        assert fault_res.status_code == 200
        assert fault_mw._counters["listener-fault"]["_total"] == 1
    finally:
        store.close()
