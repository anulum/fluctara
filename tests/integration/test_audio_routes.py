# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Audio Routes
"""Integration tests for audio API routes.

Core audio endpoints return valid WAV audio through Rust when available and
through the NumPy fallback otherwise. The environmental mix and the generative
soundscape have no NumPy substitute: their rendering tests need the compiled
engine, and without it the routes are checked to refuse with 503 and release
the reserved unit.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import wave
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NoReturn, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
from fluctara.audio.synthesizer import _HAS_RUST
from tests.fixtures.generative_onnx_models import host_lacks_onnx_instructions

needs_engine = pytest.mark.skipif(
    not _HAS_RUST, reason="the route renders only with fluctara_engine"
)
without_engine = pytest.mark.skipif(_HAS_RUST, reason="checks the refusal without fluctara_engine")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Run unchanged audio oracles with real authenticated, isolated result custody."""
    from fluctara.api.v1 import billing
    from fluctara.billing.subscriptions import SubscriptionBilling
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-audio-regression-key")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as value:
        value.headers["Authorization"] = (
            f"Bearer {create_token('audio-regression-owner', _AUTH_SECRET)}"
        )
        value.headers["Idempotency-Key"] = "regression-operation"
        yield value


def _registered_paths(app: FastAPI) -> set[str]:
    """Collect every route path, descending into nested router groups.

    Newer Starlette/FastAPI wrap included routers in container objects that
    carry their child routes in ``.routes`` instead of a flat ``.path``; walk
    recursively so the assertions hold regardless of the installed version.
    """
    paths: set[str] = set()

    def walk(routes: Iterable[Any]) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path is not None:
                paths.add(path)
            children = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            if children:
                walk(children)

    walk(app.routes)
    return paths


def test_audio_routes_registered(client: TestClient) -> None:
    """Every audio generator and package route is mounted."""
    routes = _registered_paths(cast(FastAPI, client.app))
    assert "/api/v1/audio/binaural" in routes
    assert "/api/v1/audio/monaural" in routes
    assert "/api/v1/audio/isochronic" in routes
    assert "/api/v1/audio/noise" in routes
    assert "/api/v1/audio/mix" in routes
    assert "/api/v1/audio/environmental-mix" in routes


def _assert_wav(resp: Response) -> None:
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content[:4] == b"RIFF"
    assert b"WAVE" in resp.content[:20]


def test_binaural_returns_wav_without_rust(client: TestClient) -> None:
    """A default binaural request renders a WAV on either backend."""
    resp = client.post("/api/v1/audio/binaural", json={})
    _assert_wav(resp)


def test_monaural_returns_wav(client: TestClient) -> None:
    """A monaural beat renders a WAV."""
    resp = client.post(
        "/api/v1/audio/monaural",
        json={"carrier_hz": 200.0, "beat_hz": 8.0, "duration_s": 1.0},
    )
    _assert_wav(resp)


def test_monaural_validates_beat_hz(client: TestClient) -> None:
    """A monaural beat needs a positive beat frequency."""
    resp = client.post("/api/v1/audio/monaural", json={"beat_hz": 0.0})
    assert resp.status_code == 422


def test_isochronic_returns_wav_without_rust(client: TestClient) -> None:
    """A default isochronic request renders a WAV on either backend."""
    resp = client.post("/api/v1/audio/isochronic", json={})
    _assert_wav(resp)


def test_noise_returns_wav_without_rust(client: TestClient) -> None:
    """A default noise request renders a WAV on either backend."""
    resp = client.post("/api/v1/audio/noise", json={})
    _assert_wav(resp)


def test_mix_returns_wav_without_rust(client: TestClient) -> None:
    """A mix without carriers renders a silent WAV on either backend."""
    resp = client.post("/api/v1/audio/mix", json={})
    _assert_wav(resp)


@needs_engine
def test_environmental_mix_returns_separable_package(client: TestClient) -> None:
    """Retain an actual native environmental package and its computed quality receipt."""
    import io
    import json
    import zipfile

    from fluctara.audio.quality import decode_wav

    request = {"duration_s": 1.0, "sample_rate": 48000, "bit_depth": 24}
    first = client.post("/api/v1/audio/environmental-mix", json=request)
    assert first.status_code == 200, first.text
    assert first.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        assert set(archive.namelist()) == {
            "carrier.wav",
            "environmental.wav",
            "composite.wav",
            "environmental_mix_receipt.json",
        }
        for name in ["carrier.wav", "environmental.wav", "composite.wav"]:
            samples, fmt = decode_wav(archive.read(name))
            assert fmt["channels"] == 2 and samples.shape[0] == 48000
            assert float(abs(samples).max()) > 0
        receipt = json.loads(archive.read("environmental_mix_receipt.json"))
        assert receipt["passed"] is True
        assert first.headers["x-fluctara-environmental-receipt-sha256"] == receipt["receipt_sha256"]
        assert len(receipt["receipt_sha256"]) == 64


@needs_engine
def test_environmental_mix_gate_failure_returns_receipt_without_audio(client: TestClient) -> None:
    """An actual impossible margin requirement refuses delivery and releases capacity."""
    response = client.post(
        "/api/v1/audio/environmental-mix",
        json={
            "duration_s": 1.0,
            "sample_rate": 48000,
            "min_spectral_margin_db": 120.0,
            "min_temporal_margin_db": 120.0,
        },
    )
    assert response.status_code == 422, response.text
    receipt = response.json()["detail"]["environmental_mix_receipt"]
    assert receipt["passed"] is False and receipt["violations"]
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_environmental_mix_rejects_unapproved_or_unknown_fields() -> None:
    """The environmental mix model refuses unknown fields and unapproved values."""
    from pydantic import ValidationError

    from fluctara.api.v1.audio import EnvironmentalMixRequest

    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"soundscape_kind": "thunder"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"asset_path": "/tmp/untrusted.wav"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"source_id": "client-chosen-provenance"})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate({"duration_s": 30.0, "sample_rate": 192000})
    with pytest.raises(ValidationError):
        EnvironmentalMixRequest.model_validate(
            {"carrier_hz": 7_999.0, "modulation_hz": 10.0, "sample_rate": 8_000}
        )


def test_binaural_validates_carrier_hz(client: TestClient) -> None:
    """A carrier below 20 Hz is refused."""
    resp = client.post("/api/v1/audio/binaural", json={"carrier_hz": 5.0})
    assert resp.status_code == 422  # below ge=20.0


def test_noise_validates_color(client: TestClient) -> None:
    """An unknown noise colour is refused."""
    resp = client.post("/api/v1/audio/noise", json={"color": "infrared"})
    assert resp.status_code == 422  # not in Literal enum


def test_binaural_accepts_192khz(client: TestClient) -> None:
    """192 kHz is an accepted sample rate."""
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 192000})
    # 503 if no Rust, but NOT 422 — the validator must accept 192kHz
    assert resp.status_code != 422


def test_binaural_rejects_above_192khz(client: TestClient) -> None:
    """Sample rates above 192 kHz are refused."""
    resp = client.post("/api/v1/audio/binaural", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_binaural_accepts_32bit(client: TestClient) -> None:
    """32-bit output is an accepted bit depth."""
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 32})
    assert resp.status_code != 422


def test_binaural_rejects_invalid_bit_depth(client: TestClient) -> None:
    """Bit depths other than 16, 24 and 32 are refused."""
    resp = client.post("/api/v1/audio/binaural", json={"bit_depth": 8})
    assert resp.status_code == 422


def test_generative_refuses_missing_model_without_audio(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing configuration cannot fabricate a successful paid resource result."""
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    assert resp.status_code == 503
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_generative_refuses_blank_model_configuration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blank server model path is refused with 503 and no audio."""
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "   ")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    assert resp.status_code == 503
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_generative_rejects_client_supplied_model_path(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A client cannot choose the model file the server loads."""
    # A client must not be able to choose the file the server loads.
    monkeypatch.delenv("FLUCTARA_GENERATIVE_MODEL_PATH", raising=False)
    resp = client.post(
        "/api/v1/audio/generative",
        json={"model_path": "/etc/passwd", "duration_s": 0.1},
    )
    assert resp.status_code == 422  # extra="forbid" rejects the unknown field


def test_generative_rejects_out_of_range_latent_dim(client: TestClient) -> None:
    """A latent dimension below one is refused."""
    resp = client.post("/api/v1/audio/generative", json={"latent_dim": 0})
    assert resp.status_code == 422


def test_generative_rejects_above_192khz(client: TestClient) -> None:
    """Generative sample rates above 192 kHz are refused."""
    resp = client.post("/api/v1/audio/generative", json={"sample_rate": 200000})
    assert resp.status_code == 422


def test_generative_reports_503_when_engine_cannot_load_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An engine that cannot load the configured model answers 503."""
    # With a server-configured model but no usable engine, the route surfaces the
    # RuntimeError as 503 (not an unhandled 500). Forcing the failure keeps the
    # test deterministic whether or not the Rust extension is built.
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine not available")

    monkeypatch.setattr(AudioSynthesizer, "ai_soundscape", _boom)
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    resp = client.post("/api/v1/audio/generative", json={"duration_s": 0.1})
    assert resp.status_code == 503


def test_generative_missing_model_artifact_never_returns_audio(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A configured but absent real model cannot become a silent successful render."""
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", str(tmp_path / "missing.onnx"))
    response = client.post(
        "/api/v1/audio/generative", json={"duration_s": 0.128, "sample_rate": 8000}
    )
    assert response.status_code == 503
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


@contextmanager
def _env_vars(**values: str | None) -> Iterator[None]:
    """Set and restore process environment variables for generative route tests."""
    previous = {key: os.environ.get(key) for key in values}
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, old in previous.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


@needs_engine
def test_generative_valid_model_renders_through_the_queue_as_exact_wav(
    client: TestClient,
) -> None:
    """A server-configured valid ONNX graph renders a charged WAV of the requested length.

    The contract fixture is not a trained model; this proves admission, native
    inference, the duration check and WAV delivery, not soundscape quality.
    """
    from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY

    fixture_path = FIXTURE_DIRECTORY / "tile_tanh.onnx"
    digest = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
    with _env_vars(
        FLUCTARA_GENERATIVE_MODEL_PATH=str(fixture_path),
        FLUCTARA_GENERATIVE_MODEL_SHA256=digest,
    ):
        response = client.post(
            "/api/v1/audio/generative",
            json={"latent_dim": 16, "duration_s": 0.1, "sample_rate": 8000},
        )
    if host_lacks_onnx_instructions():
        assert response.status_code == 503
        assert response.json() == {"detail": "Generative model is unavailable"}
        assert response.headers["x-fluctara-operation-state"] == "released"
        usage = client.get("/api/v1/audio/usage")
        assert usage.status_code == 200
        assert usage.json()["remaining"] == 100
        assert usage.json()["completed"] == 0
        return
    assert response.status_code == 200, response.text
    with wave.open(io.BytesIO(response.content)) as rendered:
        assert (rendered.getframerate(), rendered.getnframes()) == (8000, 800)
    assert client.get("/api/v1/audio/usage").json()["completed"] == 1


@needs_engine
@pytest.mark.parametrize("digest", [None, "0" * 64])
def test_generative_refuses_missing_or_mismatched_model_sha256(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    digest: str | None,
) -> None:
    """A valid ONNX model without a matching server SHA-256 digest logs an error and returns 503."""
    from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY

    fixture_path = FIXTURE_DIRECTORY / "tile_tanh.onnx"
    with (
        caplog.at_level(logging.ERROR, logger="fluctara.api.v1.audio"),
        _env_vars(
            FLUCTARA_GENERATIVE_MODEL_PATH=str(fixture_path),
            FLUCTARA_GENERATIVE_MODEL_SHA256=digest,
        ),
    ):
        response = client.post(
            "/api/v1/audio/generative",
            json={"latent_dim": 16, "duration_s": 0.1, "sample_rate": 8000},
        )
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Generative model is unavailable"}
    assert response.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100
    assert any(
        record.levelno == logging.ERROR and "FLUCTARA_GENERATIVE_MODEL_SHA256" in record.message
        for record in caplog.records
    )


@needs_engine
@pytest.mark.parametrize(
    ("fixture", "duration_s", "detail"),
    [
        ("tile_tanh.onnx", 0.2, "Generative model output does not match the requested duration"),
        ("log_zero.onnx", 0.1, "Generative output contains no valid audio"),
    ],
)
def test_generative_unusable_model_output_is_refused_and_released(
    client: TestClient,
    fixture: str,
    duration_s: float,
    detail: str,
) -> None:
    """Model output of the wrong length or without finite audio is a released 503, never audio."""
    from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY

    fixture_path = FIXTURE_DIRECTORY / fixture
    digest = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
    with _env_vars(
        FLUCTARA_GENERATIVE_MODEL_PATH=str(fixture_path),
        FLUCTARA_GENERATIVE_MODEL_SHA256=digest,
    ):
        response = client.post(
            "/api/v1/audio/generative",
            json={"latent_dim": 16, "duration_s": duration_s, "sample_rate": 8000},
        )
    assert response.status_code == 503, response.text
    if host_lacks_onnx_instructions():
        detail = "Generative model is unavailable"
    assert response.json() == {"detail": detail}
    assert response.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_generative_writes_model_output_as_a_stereo_wav(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Model output of the requested length is written to both channels of a 16-bit WAV."""
    import numpy as np

    from fluctara.audio.synthesizer import AudioSynthesizer

    def _rendered(self: AudioSynthesizer, *args: object) -> Any:
        return np.linspace(-0.5, 0.5, 800, dtype=np.float32)

    monkeypatch.setattr(AudioSynthesizer, "ai_soundscape", _rendered)
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/soundscape.onnx")
    response = client.post(
        "/api/v1/audio/generative", json={"duration_s": 0.1, "sample_rate": 8000}
    )
    assert response.status_code == 200, response.text
    with wave.open(io.BytesIO(response.content)) as rendered:
        assert (rendered.getnchannels(), rendered.getnframes()) == (2, 800)


@without_engine
def test_engine_only_routes_refuse_and_release_without_the_engine(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Without the compiled engine no substitute audio is produced and no unit is consumed."""
    from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY

    environmental = client.post(
        "/api/v1/audio/environmental-mix", json={"duration_s": 1.0, "sample_rate": 48000}
    )
    assert environmental.status_code == 503, environmental.text
    assert environmental.json() == {"detail": ENGINE_UNAVAILABLE}
    assert "rebuild fluctara_engine" in caplog.text
    assert environmental.headers["x-fluctara-operation-state"] == "released"
    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", str(FIXTURE_DIRECTORY / "tile_tanh.onnx"))
    client.headers["Idempotency-Key"] = "regression-generative-without-engine"
    generative = client.post(
        "/api/v1/audio/generative", json={"latent_dim": 16, "duration_s": 0.1, "sample_rate": 8000}
    )
    assert generative.status_code == 503, generative.text
    assert generative.json() == {"detail": ENGINE_UNAVAILABLE}
    assert "audio engine unavailable: fluctara_engine not available" in caplog.text
    assert generative.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_generative_runtime_text_never_reaches_the_caller(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A model runtime failure answers the fixed sentence; its native text is logged only."""
    import fluctara.api.v1.audio as audio_api

    native_text = (
        "[ONNXRuntimeError] : 2 : INVALID_ARGUMENT : Got invalid dimensions for input: "
        "index: 1 Got: 16 Expected: 32 (/srv/models/private-generator.onnx)"
    )

    class _FailingEngine:
        def ai_soundscape(self, *args: Any) -> NoReturn:
            raise RuntimeError(native_text)

    monkeypatch.setenv("FLUCTARA_GENERATIVE_MODEL_PATH", "/srv/models/private-generator.onnx")
    monkeypatch.setattr(audio_api, "_lazy_engine", lambda sample_rate: _FailingEngine())
    client.headers["Idempotency-Key"] = "generative-native-failure"
    response = client.post(
        "/api/v1/audio/generative", json={"latent_dim": 16, "duration_s": 0.1, "sample_rate": 8000}
    )
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": ENGINE_UNAVAILABLE}
    assert "ONNX" not in response.text and "/srv/models" not in response.text
    assert native_text in caplog.text
    assert response.headers["x-fluctara-operation-state"] == "released"


def test_chaos_returns_wav(client: TestClient) -> None:
    """Chaos modulation renders a WAV on either backend."""
    # The Lorenz attractor has a NumPy floor, so this renders a real WAV with or
    # without the Rust extension.
    resp = client.post("/api/v1/audio/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_binaural_chaos_returns_wav(client: TestClient) -> None:
    """A chaos-modulated binaural beat renders a WAV on either backend."""
    resp = client.post("/api/v1/audio/binaural/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


def test_isochronic_chaos_returns_wav(client: TestClient) -> None:
    """A chaos-modulated isochronic tone renders a WAV on either backend."""
    resp = client.post("/api/v1/audio/isochronic/chaos", json={"duration_s": 0.1})
    _assert_wav(resp)


_BINAURAL = {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
_ISOCHRONIC = {"type": "isochronic", "carrier_hz": 300.0, "beat_hz": 12.0, "amplitude": 0.4}


@pytest.mark.parametrize(
    ("carriers", "sample_rate", "message"),
    [
        ([{**_BINAURAL, "type": "chaos"}], 44_100, "does not match any of the expected tags"),
        ([{k: v for k, v in _BINAURAL.items() if k != "amplitude"}], 44_100, "Field required"),
        ([{k: v for k, v in _BINAURAL.items() if k != "type"}], 44_100, "Unable to extract tag"),
        ([{**_BINAURAL, "gain": 0.5}], 44_100, "Extra inputs are not permitted"),
        ([{**_ISOCHRONIC, "phase_offset": 1.0}], 44_100, "Extra inputs are not permitted"),
        ([{**_BINAURAL, "carrier_hz": float("nan")}], 44_100, "finite number"),
        ([{**_BINAURAL, "amplitude": 1.5}], 44_100, "less than or equal to 1"),
        ([{**_ISOCHRONIC, "beat_hz": 0.0}], 44_100, "greater than or equal to 0.1"),
        ([{**_ISOCHRONIC, "edge_samples": 4411}], 44_100, "less than or equal to 4410"),
        ([_BINAURAL] * 33, 44_100, "at most 32 items"),
        (
            [{**_BINAURAL, "carrier_hz": 3_995.0, "beat_hz": 5.0}],
            8_000,
            "carrier 0 reaches 4000 Hz",
        ),
        (
            [_BINAURAL, {**_ISOCHRONIC, "carrier_hz": 11_025.0}],
            22_050,
            "carrier 1 reaches 11025 Hz",
        ),
    ],
)
def test_mix_request_refuses_carriers_the_mixer_cannot_render(
    carriers: list[dict[str, Any]], sample_rate: int, message: str
) -> None:
    """Carriers the mixer cannot render are refused before any render.

    That covers unknown types, missing or extra fields, non-finite or out-of-range values,
    more than 32 carriers and tones at or above Nyquist.
    """
    from pydantic import ValidationError

    from fluctara.api.v1.audio import MixRequest

    with pytest.raises(ValidationError, match=message):
        MixRequest.model_validate({"carriers": carriers, "sample_rate": sample_rate})


def test_mix_request_passes_typed_carriers_with_their_defaults() -> None:
    """Binaural carriers keep an unused phase offset; isochronic carriers default their pulse."""
    from fluctara.api.v1.audio import MixRequest

    request = MixRequest.model_validate(
        {"carriers": [{**_BINAURAL, "phase_offset": -3.1}, _ISOCHRONIC] * 16}
    )
    assert len(request.carriers) == 32
    assert request.carrier_dicts()[:2] == [
        {**_BINAURAL, "phase_offset": -3.1},
        {**_ISOCHRONIC, "duty_cycle": 0.5, "edge_samples": 220},
    ]


def test_mix_routes_refuse_invalid_carriers_before_admission(client: TestClient) -> None:
    """A carrier the mixer cannot render is 422 on both routes and consumes no unit."""
    for route in ("mix", "multichannel"):
        response = client.post(
            f"/api/v1/audio/{route}", json={"duration_s": 0.1, "carriers": [{"type": "noise"}]}
        )
        assert response.status_code == 422, response.text
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_multichannel_returns_zip(client: TestClient) -> None:
    """A typed carrier renders a ZIP of per-channel WAV stems."""
    # A fully specified carrier yields a non-empty channel map, so the route zips
    # one WAV stem per channel. Real engine (Rust or the NumPy floor) — no mock.
    resp = client.post(
        "/api/v1/audio/multichannel",
        json={
            "duration_s": 0.1,
            "carriers": [
                {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
            ],
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert resp.content[:2] == b"PK"  # zip local-file-header / EOCD signature


def test_multichannel_isochronic_returns_one_wav_stem(client: TestClient) -> None:
    """The queued route budgets and renders a single isochronic carrier stem."""
    from fluctara.api.v1.audio import MixRequest
    from fluctara.api.v1.audio_render_queue import minimum_pcm_bytes

    body = {"duration_s": 0.1, "sample_rate": 8000, "carriers": [_ISOCHRONIC]}
    request = MixRequest.model_validate(body)
    assert minimum_pcm_bytes("/api/v1/audio/multichannel", request) == 1600
    resp = client.post(
        "/api/v1/audio/multichannel",
        json=body,
    )
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        names = archive.namelist()
        assert len(names) == 1
        assert archive.read(names[0])[:4] == b"RIFF"


def test_lazy_engine_reports_503_when_engine_construction_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed engine construction surfaces as 503, not an unhandled 500.

    ``AudioSynthesizer.__init__`` normally never raises (it falls back to NumPy when the
    Rust extension is absent), so ``_lazy_engine``'s ``except RuntimeError`` guard is
    a defence against a catastrophic native-init failure. Force that real failure by
    patching the real constructor to raise and confirm the environmental mix, which
    still builds its synthesizer, answers 503.
    """
    from fluctara.audio.synthesizer import AudioSynthesizer

    def _boom(self: object, *args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("fluctara_engine failed to initialise")

    monkeypatch.setattr(AudioSynthesizer, "__init__", _boom)
    resp = client.post(
        "/api/v1/audio/environmental-mix", json={"duration_s": 0.1, "sample_rate": 8000}
    )
    assert resp.status_code == 503


@pytest.mark.parametrize(
    ("route", "field", "name"),
    [
        ("chaos", "attractor_type", "duffing"),
        ("binaural/chaos", "chaos_type", "duffing"),
        ("isochronic/chaos", "chaos_type", "Lorenz"),
    ],
)
def test_chaos_routes_refuse_an_attractor_both_backends_do_not_name_before_admission(
    client: TestClient, route: str, field: str, name: str
) -> None:
    """Only the eight exact attractor names are accepted; anything else is 422 before admission.

    The compiled engine matches names exactly and the NumPy floor ignored case, so ``Lorenz``
    rendered on one backend and failed on the other; an unknown name was an unhandled 500.
    """
    response = client.post(f"/api/v1/audio/{route}", json={field: name, "duration_s": 0.1})
    assert response.status_code == 422, response.text
    assert "x-fluctara-operation-state" not in response.headers
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_a_diverging_attractor_is_a_released_422(client: TestClient) -> None:
    """A step at which the attractor leaves the finite numbers is refused and releases the unit.

    Before this refusal the route wrote a WAV of undefined samples.
    """
    response = client.post(
        "/api/v1/audio/chaos", json={"attractor_type": "chen", "dt": 0.1, "duration_s": 0.1}
    )
    assert response.status_code == 422, response.text
    assert "the chen attractor diverges at dt=0.1" in response.json()["detail"]
    assert response.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_over_ceiling_attractor_is_a_released_422(client: TestClient) -> None:
    """Over-ceiling dt is refused with 422 and releases the quota unit."""
    over = client.post(
        "/api/v1/audio/chaos", json={"attractor_type": "lorenz", "dt": 0.1, "duration_s": 0.1}
    )
    assert over.status_code == 422, over.text
    assert "the lorenz attractor diverges at dt=0.1" in over.json()["detail"]
    assert over.headers["x-fluctara-operation-state"] == "released"
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


@pytest.mark.parametrize("attractor", ["halvorsen", "thomas", "chua"])
def test_symmetry_breaking_basin_defaults_render_non_silent_wav(
    client: TestClient, attractor: str
) -> None:
    """Symmetry-breaking defaults render valid non-silent WAV output."""
    ok = client.post(
        "/api/v1/audio/chaos",
        json={"attractor_type": attractor, "dt": 0.01, "duration_s": 0.25},
    )
    assert ok.status_code == 200, (attractor, ok.text)
    assert ok.content[:4] == b"RIFF"
    assert any(b != 0 for b in ok.content[44:]), attractor


def test_noise_seeds_are_limited_to_64_bits(client: TestClient) -> None:
    """The largest 64-bit seed renders; a larger one is 422 before admission.

    The compiled generator keeps its seed in 64 bits, so a larger seed was a 500 with the
    engine and rendered without it.
    """
    from fluctara.api.v1.audio import MAX_NOISE_SEED

    too_large = client.post(
        "/api/v1/audio/noise", json={"seed": MAX_NOISE_SEED + 1, "duration_s": 0.1}
    )
    assert too_large.status_code == 422, too_large.text
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100
    largest = client.post(
        "/api/v1/audio/noise",
        json={"seed": MAX_NOISE_SEED, "duration_s": 0.1, "sample_rate": 8000},
    )
    _assert_wav(largest)


@pytest.mark.parametrize(
    "route", ["binaural", "monaural", "isochronic", "noise", "chaos", "mix", "multichannel"]
)
def test_generators_refuse_a_wav_larger_than_4_gib_before_admission(
    client: TestClient, route: str
) -> None:
    """An hour at 192 kHz in 32 bits (5.5 GB) cannot be a WAV, so it is refused before rendering."""
    response = client.post(
        f"/api/v1/audio/{route}",
        json={"duration_s": 3600.0, "sample_rate": 192000, "bit_depth": 32},
    )
    assert response.status_code == 422, response.text
    assert "exceeds the 4 GiB size limit of a WAV file" in response.text
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_generators_admit_the_longest_render_a_wav_holds() -> None:
    """The size check refuses only what a WAV cannot hold: 2 796 s at 192 kHz in 32 bits fits."""
    from pydantic import ValidationError

    from fluctara.api.v1.audio import BinauralRequest, GenerativeRequest

    format_ = {"sample_rate": 192000, "bit_depth": 32}
    assert BinauralRequest.model_validate({**format_, "duration_s": 2796.0}).duration_s == 2796.0
    for model in (BinauralRequest, GenerativeRequest):
        with pytest.raises(ValidationError, match="4 GiB"):
            model.model_validate({**format_, "duration_s": 2797.0})


def test_generator_streams_declare_their_exact_size(client: TestClient) -> None:
    """Each streamed body is exactly its Content-Length, and the stem archive is reproducible."""
    body = {"duration_s": 0.1, "carriers": [_BINAURAL, _ISOCHRONIC]}
    archives = []
    for key in ("regression-archive-first", "regression-archive-second"):
        client.headers["Idempotency-Key"] = key
        response = client.post("/api/v1/audio/multichannel", json=body)
        assert response.status_code == 200, response.text
        assert int(response.headers["content-length"]) == len(response.content)
        archives.append(response.content)
    assert archives[0] == archives[1]
    with zipfile.ZipFile(io.BytesIO(archives[0])) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == ["ch_0_L.wav", "ch_0_R.wav", "ch_1.wav"]
    client.headers["Idempotency-Key"] = "regression-wav-size"
    wav = client.post("/api/v1/audio/binaural", json={"duration_s": 0.1, "sample_rate": 8000})
    assert int(wav.headers["content-length"]) == len(wav.content) == 44 + 800 * 4


_TONE_MODELS = (
    "BinauralRequest",
    "MonauralRequest",
    "BinauralChaosRequest",
    "GenerativeRequest",
)


@pytest.mark.parametrize("model", _TONE_MODELS)
@pytest.mark.parametrize(
    ("carrier_hz", "beat_hz", "sample_rate", "message"),
    [
        (20_000.0, 100.0, 192_000, "reaches 20100 Hz, above the 20000 Hz upper edge of hearing"),
        (19_800.0, 100.0, 44_100, "reaches 19900 Hz, not below 19845 Hz, which is 0.45 times"),
        (19_745.0, 100.0, 44_100, "reaches 19845 Hz, not below 19845 Hz, which is 0.45 times"),
        (3_590.0, 10.0, 8_000, "reaches 3600 Hz, not below 3600 Hz, which is 0.45 times"),
    ],
)
def test_a_two_tone_render_refuses_its_upper_tone_above_hearing_or_045_fs(
    model: str, carrier_hz: float, beat_hz: float, sample_rate: int, message: str
) -> None:
    """The right-ear (upper) tone is ``carrier_hz + beat_hz``: at most 20 kHz and 0.45 fs."""
    from pydantic import ValidationError

    import fluctara.api.v1.audio as audio

    cls = getattr(audio, model)
    body = {"carrier_hz": carrier_hz, "beat_hz": beat_hz, "sample_rate": sample_rate}
    with pytest.raises(ValidationError, match=message):
        cls.model_validate(body)


@pytest.mark.parametrize("model", _TONE_MODELS)
def test_a_two_tone_render_takes_20_khz_and_just_below_045_fs(model: str) -> None:
    """20 kHz is inclusive at 48 kHz; just below 0.45 fs is accepted at 44.1 kHz."""
    import fluctara.api.v1.audio as audio

    cls = getattr(audio, model)
    cls.model_validate({"carrier_hz": 19_900.0, "beat_hz": 100.0, "sample_rate": 48_000})
    cls.model_validate({"carrier_hz": 19_744.9, "beat_hz": 100.0, "sample_rate": 44_100})


@pytest.mark.parametrize("model", ["IsochronicRequest", "IsochronicChaosRequest"])
def test_an_isochronic_carrier_stays_strictly_below_045_fs(model: str) -> None:
    """3,599 Hz is accepted at 8 kHz; 3,600 Hz, exactly 0.45 fs, is refused."""
    from pydantic import ValidationError

    import fluctara.api.v1.audio as audio

    cls = getattr(audio, model)
    cls.model_validate({"carrier_hz": 3_599.0, "sample_rate": 8_000})
    with pytest.raises(ValidationError, match="the carrier reaches 3600 Hz, not below 3600 Hz"):
        cls.model_validate({"carrier_hz": 3_600.0, "sample_rate": 8_000})


def test_a_mix_carrier_is_held_to_hearing_as_well_as_to_045_fs() -> None:
    """A mix refused only tones at or above Nyquist; 20.1 kHz at 192 kHz is refused now."""
    from pydantic import ValidationError

    from fluctara.api.v1.audio import MixRequest

    carriers = [{**_BINAURAL, "carrier_hz": 20_000.0, "beat_hz": 100.0}]
    with pytest.raises(ValidationError, match="carrier 0 reaches 20100 Hz, above the 20000 Hz"):
        MixRequest.model_validate({"carriers": carriers, "sample_rate": 192_000})


@pytest.mark.parametrize(("carrier_hz", "status"), [(3_590.0, 422), (3_589.0, 200)])
def test_the_045_fs_boundary_is_held_at_mounted_admission(
    client: TestClient, carrier_hz: float, status: int
) -> None:
    """At 8 kHz a 10 Hz beat puts the upper tone at 3,600 Hz (refused) or 3,599 Hz (rendered)."""
    response = client.post(
        "/api/v1/audio/binaural",
        json={"carrier_hz": carrier_hz, "beat_hz": 10.0, "duration_s": 0.1, "sample_rate": 8_000},
    )
    if status == 200:
        _assert_wav(response)
    else:
        assert response.status_code == 422, response.text
        assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


def test_an_ultrasonic_binaural_request_is_422_and_consumes_no_unit(client: TestClient) -> None:
    """The route refuses a 20.1 kHz right-ear tone before admission."""
    response = client.post(
        "/api/v1/audio/binaural",
        json={"carrier_hz": 20_000.0, "beat_hz": 100.0, "duration_s": 0.1, "sample_rate": 192_000},
    )
    assert response.status_code == 422, response.text
    assert client.get("/api/v1/audio/usage").json()["remaining"] == 100


@pytest.mark.parametrize(
    ("initial_state", "message"),
    [
        ((100.5, 0.0, 0.0), "less than or equal to 100"),
        ((0.0, -101.0, 0.0), "greater than or equal to -100"),
        ((0.0, 0.0, float("nan")), "finite number"),
        ((float("inf"), 0.0, 0.0), "finite number"),
    ],
)
def test_a_chaos_start_is_finite_and_within_100(
    initial_state: tuple[float, float, float], message: str
) -> None:
    """Each start coordinate is a finite number of magnitude at most 100."""
    from pydantic import ValidationError

    from fluctara.api.v1.audio import ChaosRequest

    with pytest.raises(ValidationError, match=message):
        ChaosRequest.model_validate({"initial_state": initial_state})
    assert ChaosRequest.model_validate({"initial_state": (100.0, -100.0, 0.0)}).initial_state == (
        100.0,
        -100.0,
        0.0,
    )
