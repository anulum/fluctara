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
import math
import struct
from decimal import Decimal
from typing import Literal, Self

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from fluctara.audio.ambient_chunks import AmbientChunkError, render_ambient_chunk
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
from fluctara.contracts.ambient_qualification import AmbientWindowProbe, AmbientWindowRequest


class AmbientQualificationRequest(AmbientInterval):
    """Bind probe frequencies to bounded captured stereo f32le.

    The digest uses channel-major bytes: all left samples, then all right samples.
    Declared frequencies are probe targets, not proof of how PCM was synthesised.
    This contract has no output-route, crossfade or whole-session authority.
    """

    model_config = ConfigDict(
        frozen=True,
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "properties": {
                            "schema_version": {
                                "const": f"fluctara.ambient-qualification-request.v{version}"
                            },
                            "sample_rate_hz": {"const": rate},
                        }
                    },
                    "then": {
                        "properties": {
                            "frame_count": {
                                "minimum": 2 * rate,
                                "maximum": seconds * rate,
                            }
                        }
                    },
                }
                for version, seconds in ((1, 2), (2, 40))
                for rate in (44_100, 48_000)
            ]
        },
    )
    schema_version: Literal[
        "fluctara.ambient-qualification-request.v1",
        "fluctara.ambient-qualification-request.v2",
    ]
    frame_count: int = Field(ge=1, le=1_920_000)
    carrier_pcm_sha256: Digest
    carrier_kind: Literal["binaural", "isochronic"]
    carrier_hz: float = Field(ge=20, le=20_000, allow_inf_nan=False)
    secondary_carrier_hz: float | None = Field(default=None, ge=20, le=20_100)
    modulation_hz: float | None = Field(default=None, ge=0.1, le=100)
    bed_gain_db: float = Field(default=-30, ge=-120, le=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        """Keep wire chunks at two seconds; allow v2 measurement up to forty."""
        if self.sample_rate_hz not in (44_100, 48_000):
            raise ValueError("unsupported ambient sample rate")
        maximum_seconds = 2 if self.schema_version.endswith(".v1") else 40
        if self.frame_count > maximum_seconds * self.sample_rate_hz:
            raise ValueError("qualification window exceeds versioned duration limit")
        if self.start_frame + self.frame_count > 2**53 - 1:
            raise ValueError("qualification window exceeds safe frame range")
        return self

    @model_validator(mode="after")
    def validate_probe(self) -> Self:
        """Retain v1; require at least four slow cycles in v2 measurement windows."""
        if self.carrier_kind == "binaural":
            if self.secondary_carrier_hz is None or self.modulation_hz is not None:
                raise ValueError("binaural qualification requires only a secondary carrier")
        elif self.modulation_hz is None or self.secondary_carrier_hz is not None:
            raise ValueError("isochronic qualification requires only a modulation frequency")
        if self.schema_version.endswith(".v1"):
            if self.frame_count != 2 * self.sample_rate_hz:
                raise ValueError("qualification requires exactly two seconds")
            if self.modulation_hz is not None and self.modulation_hz < 2:
                raise ValueError("v1 modulation requires at least two hertz")
            if self.secondary_carrier_hz is not None and self.secondary_carrier_hz > 20_000:
                raise ValueError("v1 secondary carrier exceeds twenty kilohertz")
        else:
            frequency = (
                abs(Decimal(str(self.secondary_carrier_hz)) - Decimal(str(self.carrier_hz)))
                if self.carrier_kind == "binaural"
                else Decimal(str(self.modulation_hz))
            )
            if not Decimal("0.1") <= frequency <= Decimal(100):
                raise ValueError("qualification cycle frequency must be 0.1 to 100 hertz")
            minimum = max(2 * self.sample_rate_hz, math.ceil(4 * self.sample_rate_hz / frequency))
            if self.frame_count < minimum:
                raise ValueError("qualification requires at least two seconds and four cycles")
        return self


class AmbientQualificationResult(BaseModel):
    """Interval evidence; native composite hashes do not describe browser output."""

    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[
        "fluctara.ambient-qualification.v1",
        "fluctara.ambient-qualification.v2",
        "fluctara.ambient-window-observation.v1",
    ] = "fluctara.ambient-qualification.v1"
    authority: Literal[
        "captured_pre_output_interval_only_not_runtime_permission",
        "aggregate_window_observations_not_scene_or_runtime_permission",
    ] = "captured_pre_output_interval_only_not_runtime_permission"
    request: AmbientQualificationRequest | AmbientWindowRequest
    source: AmbientChunkHeader
    source_intervals: list[AmbientChunkHeader] = Field(default_factory=list)
    peak_sum_linear: float
    passed: bool
    reasons: list[str]
    native_receipt: dict[str, JsonValue] | None


def qualify_ambient_interval(
    carrier: npt.NDArray[np.float32],
    request: AmbientQualificationRequest | AmbientWindowRequest,
    *,
    capture_metadata: bytes | None = None,
) -> AmbientQualificationResult:
    """Apply fixed native integrity gates to an exact captured carrier interval.

    Parameters
    ----------
    carrier : npt.NDArray[np.float32]
        Float32 array of shape (2, frame_count). Legacy captures precede output;
        window captures include fixed output routing and master attenuation.
        Samples, phases and envelopes are preserved, not regenerated or scaled.
    request : AmbientQualificationRequest | AmbientWindowRequest
        Exact source interval, carrier byte digest and declared probe frequencies.
    capture_metadata : bytes | None
        Exact metadata bytes, required for window observations and bounded to
        65,536 bytes. Their digest binds provenance, not semantic plan approval.

    Returns
    -------
    AmbientQualificationResult
        Source-bound evidence or bed refusal. No audio is returned for playback.
        A pass applies only to the native sum of these captured samples and this
        stationary bed. It cannot authorise browser ramps or later intervals.

    Raises
    ------
    AmbientChunkError
        Source is unknown, inactive, outside its window or cannot be rendered.
    RuntimeError
        Native receipt verification or source/mixer PCM agreement fails.
    ValueError
        Input PCM has wrong shape, dtype, nonfinite values or mismatching digest.

    Notes
    -----
    ``ImportError`` — The native receipt verifier is unavailable; no fallback is
    used.
    """
    window = isinstance(request, AmbientWindowRequest)
    if isinstance(request, AmbientWindowRequest):
        if not capture_metadata or len(capture_metadata) > 65_536:
            raise ValueError("window metadata is required and bounded to 65536 bytes")
        if hashlib.sha256(capture_metadata).hexdigest() != request.capture_metadata_sha256:
            raise ValueError("capture metadata digest mismatch")
    elif capture_metadata is not None:
        raise ValueError("legacy qualification does not accept window metadata")
    if carrier.shape != (2, request.frame_count) or carrier.dtype != np.dtype("float32"):
        raise ValueError("carrier must be a two-channel float32 interval")
    payload = carrier.astype("<f4").tobytes()
    if hashlib.sha256(payload).hexdigest() != request.carrier_pcm_sha256:
        raise ValueError("carrier PCM digest mismatch")
    captured = np.frombuffer(payload, dtype="<f4").reshape(2, request.frame_count)
    if not np.isfinite(captured).all():
        raise ValueError("carrier samples must be finite")
    mono = np.empty(request.frame_count, dtype=np.float32)
    headers: list[AmbientChunkHeader] = []
    for offset in range(0, request.frame_count, 2 * request.sample_rate_hz):
        count = min(2 * request.sample_rate_hz, request.frame_count - offset)
        chunk_request = AmbientChunkRequest.model_validate(
            {
                **request.model_dump(include=set(AmbientInterval.model_fields)),
                "schema_version": "fluctara.ambient-chunk-request.v1",
                "start_frame": request.start_frame + offset,
                "frame_count": count,
            }
        )
        packet = render_ambient_chunk(chunk_request)
        header_size = struct.unpack_from("<I", packet)[0]
        header = AmbientChunkHeader.model_validate_json(packet[4 : 4 + header_size])
        if request.start_frame + request.frame_count > (
            header.approved_use_window_seconds * request.sample_rate_hz
        ):
            raise AmbientChunkError(422, "ambient_source_window_exceeded")
        headers.append(header)
        mono[offset : offset + count] = np.frombuffer(packet, dtype="<f4", offset=4 + header_size)
    header = headers[0]
    version: Literal[
        "fluctara.ambient-qualification.v1",
        "fluctara.ambient-qualification.v2",
        "fluctara.ambient-window-observation.v1",
    ] = (
        "fluctara.ambient-window-observation.v1"
        if window
        else "fluctara.ambient-qualification.v2"
        if request.schema_version.endswith(".v2")
        else "fluctara.ambient-qualification.v1"
    )
    route_gains = (
        request.bed_route_gain_db if isinstance(request, AmbientWindowRequest) else (0.0, 0.0)
    )
    scaled_beds = [
        (mono.astype(np.float64) * 10 ** (request.bed_gain_db / 20) * 10 ** (gain / 20)).astype(
            np.float32
        )
        for gain in route_gains
    ]
    scaled_bed = np.asarray(scaled_beds)
    authority: Literal[
        "captured_pre_output_interval_only_not_runtime_permission",
        "aggregate_window_observations_not_scene_or_runtime_permission",
    ] = (
        "aggregate_window_observations_not_scene_or_runtime_permission"
        if window
        else "captured_pre_output_interval_only_not_runtime_permission"
    )
    peak_sum = float(np.max(np.abs(captured))) + float(np.max(np.abs(scaled_bed)))
    if peak_sum > 10 ** (-1 / 20):
        return AmbientQualificationResult(
            schema_version=version,
            authority=authority,
            request=request,
            source=header,
            source_intervals=headers,
            peak_sum_linear=peak_sum,
            passed=False,
            reasons=["peak_sum_exceeded"],
            native_receipt=None,
        )

    from fluctara_engine import py_verify_environmental_mix_receipt

    probes = (
        request.probes
        if isinstance(request, AmbientWindowRequest)
        else (
            AmbientWindowProbe(
                probe_id="captured-carrier",
                kind=request.carrier_kind,
                carrier_hz=request.carrier_hz,
                secondary_carrier_hz=request.secondary_carrier_hz,
                modulation_hz=request.modulation_hz,
            ),
        )
    )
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
                {"source_channel": 0, "output_channel": channel, "gain_db": route_gains[channel]}
                for channel in range(2)
            ],
            probes=[
                EnvironmentalProbeParams(
                    probe_id=probe.probe_id,
                    kind=probe.kind,
                    channels=[0, 1],
                    carrier_hz=probe.carrier_hz,
                    secondary_carrier_hz=probe.secondary_carrier_hz,
                    modulation_hz=probe.modulation_hz,
                    spectral_half_width_hz=1.0,
                    min_spectral_margin_db=6.0,
                    min_temporal_margin_db=6.0 if probe.kind == "isochronic" else None,
                )
                for probe in probes
            ],
            start_frame=request.start_frame,
            carrier_gain_db=0.0,
            bed_gain_db=request.bed_gain_db,
            true_peak_ceiling_dbtp=-1.0,
        ),
        sample_budget=max(2_000_000, 2 * request.frame_count),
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
            or any(
                not np.array_equal(channel, expected)
                for channel, expected in zip(bed, scaled_beds, strict=True)
            )
        ):
            raise RuntimeError("ambient library and mixer PCM disagree")
    elif output or bed:
        raise RuntimeError("refused native mix returned audio")
    return AmbientQualificationResult(
        schema_version=version,
        authority=authority,
        request=request,
        source=header,
        source_intervals=headers,
        peak_sum_linear=peak_sum,
        passed=passed,
        reasons=[] if passed else ["native_integrity_refused"],
        native_receipt=receipt,
    )
