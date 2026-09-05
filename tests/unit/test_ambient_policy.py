# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native captured-interval policy tests
"""Exercise source custody, bed refusal and native probes on real carrier PCM."""

from __future__ import annotations

from hashlib import sha256
from importlib.util import find_spec
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import pytest
from pydantic import ValidationError

from fluctara.audio.ambient_chunks import AmbientChunkError
from fluctara.audio.ambient_policy import AmbientQualificationRequest, qualify_ambient_interval
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    BinauralParams,
    EnvironmentalMixParams,
    IsochronicParams,
)


def capture(
    rate: int = 48000,
    mode: Literal["binaural", "isochronic"] = "binaural",
    amplitude: float = 0.2,
) -> tuple[npt.NDArray[np.float32], AmbientQualificationRequest]:
    """Generate native input for policy tests, not label it a browser capture."""
    synth = AudioSynthesizer(rate)
    if mode == "binaural":
        channels = synth.binaural(BinauralParams(400, 10, amplitude, 0.7), 2)
    else:
        mono = synth.isochronic(IsochronicParams(400, 10, amplitude, 0.37, 220), 2)
        channels = (mono, mono)
    pcm = np.asarray(channels, dtype=np.float32)
    request = AmbientQualificationRequest(
        schema_version="fluctara.ambient-qualification-request.v1",
        source_id="procedural-gentle-rain",
        source_version="1.0.0",
        sample_rate_hz=rate,
        start_frame=12345,
        frame_count=rate * 2,
        request_id="policy-test",
        playback_epoch=1,
        selection_revision=1,
        carrier_pcm_sha256=sha256(pcm.astype("<f4").tobytes()).hexdigest(),
        carrier_kind=mode,
        carrier_hz=400.0,
        secondary_carrier_hz=410.0 if mode == "binaural" else None,
        modulation_hz=10.0 if mode == "isochronic" else None,
        bed_gain_db=-36.0,
    )
    return pcm, request


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("mode", ["binaural", "isochronic"])
@pytest.mark.parametrize("kind", ["rain", "forest", "stream", "ocean", "wind", "fire", "night"])
def test_native_interval_preserves_carrier_and_source(
    rate: int,
    mode: Literal["binaural", "isochronic"],
    kind: str,
) -> None:
    pytest.importorskip("fluctara_engine")
    pcm, request = capture(rate, mode)
    request = AmbientQualificationRequest.model_validate(
        {**request.model_dump(), "source_id": f"procedural-gentle-{kind}"}
    )
    before = pcm.copy()
    result = qualify_ambient_interval(pcm, request)
    assert result.passed and result.reasons == []
    assert np.array_equal(pcm, before)
    assert result.source.kind == kind
    assert result.source.source_version == "1.0.0"
    assert result.request.carrier_pcm_sha256 == sha256(pcm.tobytes()).hexdigest()
    receipt = result.native_receipt
    assert receipt is not None
    assert receipt["carrier_gain_db"] == 0
    assert receipt["bed_gain_db"] == -36
    assert receipt["passed"] is True
    assert receipt["start_frame"] == request.start_frame
    assert "not_runtime_permission" in result.authority


@pytest.mark.parametrize(
    "amplitude,reason", [(0.9, "peak_sum_exceeded"), (1e-8, "native_integrity_refused")]
)
def test_refuses_bed_without_attenuating_carrier(amplitude: float, reason: str) -> None:
    pytest.importorskip("fluctara_engine")
    pcm, request = capture(amplitude=amplitude)
    before = pcm.copy()
    result = qualify_ambient_interval(pcm, request)
    assert not result.passed and result.reasons == [reason]
    assert np.array_equal(pcm, before)
    if result.native_receipt is not None:
        assert result.native_receipt["passed"] is False


def test_carrier_digest_prevents_capture_substitution() -> None:
    pcm, request = capture()
    pcm[0, 100] += 0.01
    with pytest.raises(ValueError, match="digest mismatch"):
        qualify_ambient_interval(pcm, request)


@pytest.mark.skipif(find_spec("fluctara_engine") is not None, reason="Python-only runtime")
def test_missing_native_renderer_refuses_qualification_without_changing_carrier() -> None:
    pcm, request = capture()
    before = pcm.copy()
    with pytest.raises(AmbientChunkError, match="ambient_renderer_unavailable") as failure:
        qualify_ambient_interval(pcm, request)
    assert failure.value.status == 503
    assert np.array_equal(pcm, before)


@pytest.mark.parametrize("shape", [(2, 95999), (1, 96000), (2, 1, 96000)])
def test_rejects_wrong_capture_shape(shape: tuple[int, ...]) -> None:
    _, request = capture()
    with pytest.raises(ValueError, match="two-channel float32"):
        qualify_ambient_interval(np.zeros(shape, dtype=np.float32), request)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_rejects_nonfinite_capture_even_with_matching_digest(value: float) -> None:
    pcm, request = capture()
    pcm[0, 10] = value
    request = AmbientQualificationRequest.model_validate(
        {**request.model_dump(), "carrier_pcm_sha256": sha256(pcm.tobytes()).hexdigest()}
    )
    with pytest.raises(ValueError, match="finite"):
        qualify_ambient_interval(pcm, request)


@pytest.mark.parametrize(
    "changes",
    [
        {"frame_count": 2048},
        {"carrier_kind": "noise"},
        {"secondary_carrier_hz": None},
        {"modulation_hz": 10.0},
        {"carrier_kind": "isochronic"},
        {"carrier_kind": "isochronic", "secondary_carrier_hz": None},
        {"carrier_hz": float("nan")},
        {"bed_gain_db": 1.0},
        {"carrier_gain_db": -1.0},
        {"schema_version": "fluctara.ambient-qualification-request.v3"},
    ],
)
def test_contract_refuses_unsupported_or_ambiguous_probe(changes: dict[str, object]) -> None:
    _, request = capture()
    with pytest.raises(ValidationError):
        AmbientQualificationRequest.model_validate({**request.model_dump(), **changes})


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"source_id": "unknown"}, 404),
        ({"source_version": "0.9.0"}, 410),
        ({"start_frame": 1800 * 48000 - 96000 + 1}, 422),
    ],
)
def test_source_custody_is_enforced(changes: dict[str, object], status: int) -> None:
    pcm, request = capture()
    request = AmbientQualificationRequest.model_validate({**request.model_dump(), **changes})
    with pytest.raises(AmbientChunkError) as failure:
        qualify_ambient_interval(pcm, request)
    assert failure.value.status == status


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("mode", ["binaural", "isochronic"])
def test_slow_cycles_use_native_forty_second_windows(
    rate: int, mode: Literal["binaural", "isochronic"]
) -> None:
    pytest.importorskip("fluctara_engine")
    synth = AudioSynthesizer(rate)
    if mode == "binaural":
        channels = synth.binaural(BinauralParams(400, 0.1, 0.2, 0.7), 40)
    else:
        mono = synth.isochronic(IsochronicParams(400, 0.1, 0.2, 0.37, 220), 40)
        channels = (mono, mono)
    pcm = np.asarray(channels, dtype=np.float32)
    _, template = capture(rate, mode)
    request = AmbientQualificationRequest.model_validate(
        {
            **template.model_dump(),
            "schema_version": "fluctara.ambient-qualification-request.v2",
            "frame_count": 40 * rate,
            "carrier_pcm_sha256": sha256(pcm.tobytes()).hexdigest(),
            "secondary_carrier_hz": 400.1 if mode == "binaural" else None,
            "modulation_hz": 0.1 if mode == "isochronic" else None,
        }
    )
    result = qualify_ambient_interval(pcm, request)
    assert result.passed, result.reasons
    assert result.schema_version == "fluctara.ambient-qualification.v2"
    assert len(result.source_intervals) == 20
    assert result.source == result.source_intervals[0]
    assert [header.start_frame for header in result.source_intervals] == [
        request.start_frame + 2 * rate * index for index in range(20)
    ]
    assert all(header.frame_count == 2 * rate for header in result.source_intervals)
    assert result.native_receipt is not None
    assert result.native_receipt["frame_count"] == 40 * rate
    assert result.native_receipt["carrier_gain_db"] == 0
    assert sha256(pcm.tobytes()).hexdigest() == request.carrier_pcm_sha256
    assert "not_runtime_permission" in result.authority


def test_extended_window_preserves_partial_final_native_chunk() -> None:
    pytest.importorskip("fluctara_engine")
    _, template = capture()
    pcm = np.asarray(AudioSynthesizer(48000).binaural(BinauralParams(400, 10, 0.2), 2.5))
    request = AmbientQualificationRequest.model_validate(
        {
            **template.model_dump(),
            "schema_version": "fluctara.ambient-qualification-request.v2",
            "frame_count": 120000,
            "carrier_pcm_sha256": sha256(pcm.astype("<f4").tobytes()).hexdigest(),
        }
    )
    result = qualify_ambient_interval(pcm.astype(np.float32), request)
    assert result.passed
    assert [header.frame_count for header in result.source_intervals] == [96000, 24000]
    assert result.source_intervals[-1].start_frame == request.start_frame + 96000


@pytest.mark.parametrize(
    "changes",
    [
        {"sample_rate_hz": 32000},
        {"sample_rate_hz": 44100, "frame_count": 1764001},
        {"start_frame": 2**53 - 96000},
        {"secondary_carrier_hz": 400.0},
        {"secondary_carrier_hz": 500.1},
        {"secondary_carrier_hz": 400.1},
    ],
)
def test_extended_window_rejects_invalid_or_insufficient_capture(
    changes: dict[str, object],
) -> None:
    _, request = capture()
    with pytest.raises(ValidationError):
        AmbientQualificationRequest.model_validate(
            {
                **request.model_dump(),
                "schema_version": "fluctara.ambient-qualification-request.v2",
                **changes,
            }
        )


@pytest.mark.parametrize(
    "mode,changes",
    [
        ("isochronic", {"modulation_hz": 0.1}),
        ("binaural", {"secondary_carrier_hz": 20100.0}),
        ("binaural", {"frame_count": 96001}),
    ],
)
def test_v1_does_not_silently_gain_extended_window_authority(
    mode: Literal["binaural", "isochronic"], changes: dict[str, object]
) -> None:
    _, request = capture(mode=mode)
    with pytest.raises(ValidationError):
        AmbientQualificationRequest.model_validate({**request.model_dump(), **changes})


def test_extended_window_refuses_source_end_before_rendering_remaining_chunks() -> None:
    pytest.importorskip("fluctara_engine")
    _, request = capture()
    request = AmbientQualificationRequest.model_validate(
        {
            **request.model_dump(),
            "schema_version": "fluctara.ambient-qualification-request.v2",
            "start_frame": 1797 * 48000,
            "frame_count": 4 * 48000,
        }
    )
    pcm = np.full((2, request.frame_count), 0.1, dtype=np.float32)
    request = AmbientQualificationRequest.model_validate(
        {
            **request.model_dump(),
            "carrier_pcm_sha256": sha256(pcm.tobytes()).hexdigest(),
        }
    )
    with pytest.raises(AmbientChunkError) as failure:
        qualify_ambient_interval(pcm, request)
    assert failure.value.status == 422


@pytest.mark.parametrize("fault", ["receipt", "carrier", "bed", "refused_audio"])
def test_native_boundary_corruption_fails_closed(
    fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Corrupt a real native result, never replace positive-path DSP with a mock."""
    pytest.importorskip("fluctara_engine")
    pcm, request = capture(amplitude=1e-8 if fault == "refused_audio" else 0.2)
    original = AudioSynthesizer.environmental_mix
    calls = []

    def corrupt(
        self: AudioSynthesizer,
        channels: list[npt.NDArray[np.floating[Any]]],
        params: EnvironmentalMixParams,
        *,
        sample_budget: int = 2_000_000,
    ) -> tuple[list[npt.NDArray[np.float32]], list[npt.NDArray[np.float32]], dict[str, Any]]:
        calls.append(params)
        if fault == "carrier":
            channels = [-channel for channel in channels]
        output, bed, receipt = original(self, channels, params, sample_budget=sample_budget)
        if fault == "receipt":
            receipt["passed"] = not receipt["passed"]
        elif fault == "bed":
            bed[0][100] += 0.01
        elif fault == "refused_audio":
            output = [np.zeros(request.frame_count, dtype=np.float32)]
        return output, bed, receipt

    monkeypatch.setattr(AudioSynthesizer, "environmental_mix", corrupt)
    with pytest.raises(
        RuntimeError,
        match={
            "receipt": "receipt verification failed",
            "carrier": "different carrier",
            "bed": "PCM disagree",
            "refused_audio": "refused native mix returned audio",
        }[fault],
    ):
        qualify_ambient_interval(pcm, request)
    assert len(calls) == 1
