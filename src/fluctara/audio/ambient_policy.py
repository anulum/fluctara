# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Captured-carrier ambient interval qualification
"""Qualify exact pre-output PCM intervals, never an arbitrary future session."""

from __future__ import annotations

import hashlib
import struct
from typing import Literal, Self

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from fluctara.audio.ambient_chunks import render_ambient_chunk
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    EnvironmentalMixParams,
    EnvironmentalProbeParams,
    EnvironmentalSourceParams,
)
from fluctara.canonical import document_json
from fluctara.contracts.ambient_playback import (
    AmbientChunkHeader,
    AmbientChunkRequest,
    AmbientInterval,
    Digest,
)


class AmbientQualificationRequest(AmbientInterval):
    """Bind declared probe frequencies to two seconds of captured stereo f32le.

    The digest uses channel-major bytes: all left samples, then all right samples.
    Declared frequencies are probe targets, not proof of how PCM was synthesised.
    This contract has no output-route, crossfade or whole-session authority.
    """

    model_config = ConfigDict(frozen=True)
    schema_version: Literal["fluctara.ambient-qualification-request.v1"]
    carrier_pcm_sha256: Digest
    carrier_kind: Literal["binaural", "isochronic"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    secondary_carrier_hz: float | None = Field(default=None, ge=20, le=20_000)
    modulation_hz: float | None = Field(default=None, ge=2, le=100)
    bed_gain_db: float = Field(default=-30, ge=-120, le=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_probe(self) -> Self:
        """Require a two-second interval and only the owning protocol's probe fields."""
        if self.frame_count != 2 * self.sample_rate_hz:
            raise ValueError("qualification requires exactly two seconds")
        if self.carrier_kind == "binaural":
            if self.secondary_carrier_hz is None or self.modulation_hz is not None:
                raise ValueError("binaural qualification requires only a secondary carrier")
        elif self.modulation_hz is None or self.secondary_carrier_hz is not None:
            raise ValueError("isochronic qualification requires only a modulation frequency")
        return self


class AmbientQualificationResult(BaseModel):
    """Interval evidence; native composite hashes do not describe browser output."""

    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["fluctara.ambient-qualification.v1"] = (
        "fluctara.ambient-qualification.v1"
    )
    authority: Literal["captured_pre_output_interval_only_not_runtime_permission"] = (
        "captured_pre_output_interval_only_not_runtime_permission"
    )
    request: AmbientQualificationRequest
    source: AmbientChunkHeader
    peak_sum_linear: float
    passed: bool
    reasons: list[str]
    native_receipt: dict[str, JsonValue] | None


def qualify_ambient_interval(
    carrier: npt.NDArray[np.float32], request: AmbientQualificationRequest
) -> AmbientQualificationResult:
    """Apply fixed native integrity gates to an exact captured carrier interval.

    Parameters
    ----------
    carrier : numpy.ndarray
        Float32 array of shape (2, frame_count), before output route and master.
        Samples, phases and envelopes are preserved, not regenerated or scaled.
    request : AmbientQualificationRequest
        Exact source interval, carrier byte digest and declared probe frequencies.

    Returns
    -------
    AmbientQualificationResult
        Source-bound evidence or bed refusal. No audio is returned for playback.
        A pass applies only to the native sum of these captured samples and this
        stationary bed. It cannot authorise browser ramps or later intervals.

    Raises
    ------
    ValueError
        Input PCM has wrong shape, dtype, nonfinite values or mismatching digest.
    RuntimeError
        Native receipt verification or source/mixer PCM agreement fails.
    ImportError
        The native receipt verifier is unavailable; no fallback is used.
    AmbientChunkError
        Source is unknown, inactive, outside its window or cannot be rendered.
    """
    if carrier.shape != (2, request.frame_count) or carrier.dtype != np.dtype("float32"):
        raise ValueError("carrier must be a two-channel float32 interval")
    payload = carrier.astype("<f4").tobytes()
    if hashlib.sha256(payload).hexdigest() != request.carrier_pcm_sha256:
        raise ValueError("carrier PCM digest mismatch")
    captured = np.frombuffer(payload, dtype="<f4").reshape(2, request.frame_count)
    if not np.isfinite(captured).all():
        raise ValueError("carrier samples must be finite")
    chunk_request = AmbientChunkRequest.model_validate(
        {
            **request.model_dump(include=set(AmbientInterval.model_fields)),
            "schema_version": "fluctara.ambient-chunk-request.v1",
        }
    )
    packet = render_ambient_chunk(chunk_request)
    header_size = struct.unpack_from("<I", packet)[0]
    header = AmbientChunkHeader.model_validate_json(packet[4 : 4 + header_size])
    mono = np.frombuffer(packet, dtype="<f4", offset=4 + header_size)
    scaled_bed = (mono.astype(np.float64) * 10 ** (request.bed_gain_db / 20)).astype(np.float32)
    peak_sum = float(np.max(np.abs(captured))) + float(np.max(np.abs(scaled_bed)))
    if peak_sum > 10 ** (-1 / 20):
        return AmbientQualificationResult(
            request=request,
            source=header,
            peak_sum_linear=peak_sum,
            passed=False,
            reasons=["peak_sum_exceeded"],
            native_receipt=None,
        )

    from fluctara_engine import py_verify_environmental_mix_receipt

    is_pulse = request.carrier_kind == "isochronic"
    output, bed, receipt = AudioSynthesizer(request.sample_rate_hz).environmental_mix(
        [captured[0], captured[1]],
        EnvironmentalMixParams(
            source=EnvironmentalSourceParams(
                kind=header.kind,
                source_id=header.source_id,
                source_version=header.generator_version,
                seed=int(header.seed),
            ),
            channel_map=["left_ear", "right_ear"],
            bed_routes=[
                {"source_channel": 0, "output_channel": channel, "gain_db": 0.0}
                for channel in range(2)
            ],
            probes=[
                EnvironmentalProbeParams(
                    probe_id="captured-carrier",
                    kind=request.carrier_kind,
                    channels=[0, 1],
                    carrier_hz=request.carrier_hz,
                    secondary_carrier_hz=request.secondary_carrier_hz,
                    modulation_hz=request.modulation_hz,
                    spectral_half_width_hz=1.0,
                    min_spectral_margin_db=6.0,
                    min_temporal_margin_db=6.0 if is_pulse else None,
                )
            ],
            start_frame=request.start_frame,
            carrier_gain_db=0.0,
            bed_gain_db=request.bed_gain_db,
            true_peak_ceiling_dbtp=-1.0,
        ),
    )
    if not py_verify_environmental_mix_receipt(document_json(receipt).decode("utf-8")):
        raise RuntimeError("ambient native receipt verification failed")
    # Rust soundscape.rs channels_sha256 prefixes channel count and each frame count.
    native_hash = hashlib.sha256(struct.pack("<Q", 2))
    for channel in captured:
        native_hash.update(struct.pack("<Q", channel.size))
        native_hash.update(channel.tobytes())
    if receipt.get("carrier", {}).get("sha256") != native_hash.hexdigest():
        raise RuntimeError("ambient receipt belongs to a different carrier")
    passed = receipt.get("passed") is True
    if passed:
        if (
            len(output) != 2
            or len(bed) != 2
            or any(not np.array_equal(channel, scaled_bed) for channel in bed)
        ):
            raise RuntimeError("ambient library and mixer PCM disagree")
    elif output or bed:
        raise RuntimeError("refused native mix returned audio")
    return AmbientQualificationResult(
        request=request,
        source=header,
        peak_sum_linear=peak_sum,
        passed=passed,
        reasons=[] if passed else ["native_integrity_refused"],
        native_receipt=receipt,
    )
