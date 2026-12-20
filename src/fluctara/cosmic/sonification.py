# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provenance-Preserving Sonification Compiler
"""Compile bounded provenance records into quality-gated sinusoidal auditions.

Sonification is a representation of selected data, not evidence that the
source affects people, sound, biology, or any physical system. The compiler is
pure: it stores nothing, drives no device, and returns a deterministic archive
for the exact declared renderer backend and version.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import zipfile
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.audio.quality import QualityConfig, analyze_pcm, require_quality
from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.cosmic.provenance import CosmicRecord
from fluctara.refusals import RequestRefusal
from fluctara.utc_instants import utc_instant

SONIFICATION_REQUEST_SCHEMA: Literal["fluctara.cosmic-sonification-request.v1"] = (
    "fluctara.cosmic-sonification-request.v1"
)
SONIFICATION_IR_SCHEMA: Literal["fluctara.cosmic-sonification-ir.v1"] = (
    "fluctara.cosmic-sonification-ir.v1"
)
SONIFICATION_PASSPORT_SCHEMA = "fluctara.cosmic-sonification-passport.v1"
SONIFICATION_RECEIPT_SCHEMA = "fluctara.cosmic-sonification-receipt.v1"
SONIFICATION_RENDER_SCHEMA = "fluctara.sonification-render.v1"
SONIFICATION_COMPILER_VERSION: Literal["fluctara-cosmic-sonification-v1"] = (
    "fluctara-cosmic-sonification-v1"
)
SONIFICATION_RENDERER_VERSION: Literal["fluctara-sinusoidal-linear-v1"] = (
    "fluctara-sinusoidal-linear-v1"
)
MAX_RENDER_FRAMES = 1_500_000

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]
FloatArray = npt.NDArray[np.float64]


class SonificationRenderError(RuntimeError):
    """The native renderer could not render a validated audition.

    Its text is an operator diagnostic (native refusal text, PCM shape, manifest
    binding); routes log it and answer callers with a fixed sentence.
    """


class FrozenModel(BaseModel):
    """Closed immutable base for sonification wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AudibleParameter(StrEnum):
    """Audible control that one data dimension may drive."""

    FREQUENCY_HZ = "frequency_hz"
    AMPLITUDE = "amplitude"
    STEREO_PAN = "stereo_pan"


class Scaling(StrEnum):
    """Versioned transformation applied inside the declared input range."""

    LINEAR = "linear"
    LOG10 = "log10"


class OutlierPolicy(StrEnum):
    """Treatment of finite values outside the declared input range."""

    CLIP = "clip"
    REJECT = "reject"


class MissingPolicy(StrEnum):
    """Audible treatment of an explicitly missing dimension value."""

    SILENCE = "silence"
    HOLD_PREVIOUS = "hold_previous"


class UncertaintyPolicy(StrEnum):
    """Treatment of declared numeric uncertainty."""

    LABEL_ONLY = "label_only"
    ATTENUATE_AMPLITUDE = "attenuate_amplitude"


class StalePolicy(StrEnum):
    """Treatment of source records stale at the request compilation instant."""

    REJECT = "reject"
    LABEL_AND_COMPILE = "label_and_compile"


class SonificationPoint(FrozenModel):
    """One ordered data point with explicit values and uncertainties."""

    time_offset_ns: Annotated[int, Field(ge=0, le=9_007_199_254_740_991)]
    source_record_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=64)
    values: dict[Identifier, FiniteNumber | None] = Field(min_length=1, max_length=32)
    uncertainties: dict[Identifier, Annotated[float, Field(ge=0.0, allow_inf_nan=False)]] = Field(
        default_factory=dict,
        max_length=32,
    )

    @model_validator(mode="after")
    def uncertainty_keys_are_values(self) -> Self:
        """Reject ambiguous record references and unbound uncertainty entries."""
        if tuple(sorted(set(self.source_record_ids))) != self.source_record_ids:
            raise ValueError("source_record_ids must be unique and ascending")
        if not set(self.uncertainties) <= set(self.values):
            raise ValueError("uncertainty keys must name dimensions present in values")
        return self


class SonificationDataset(FrozenModel):
    """Bounded dataset plus full embedded COSMIC provenance snapshots."""

    dataset_id: Identifier
    dataset_version: Identifier
    source_records: tuple[CosmicRecord, ...] = Field(min_length=1, max_length=64)
    points: tuple[SonificationPoint, ...] = Field(min_length=2, max_length=256)

    @model_validator(mode="after")
    def validate_dataset(self) -> Self:
        """Require unique sources, strict time order, and stable dimension keys."""
        record_ids = tuple(record.record_id for record in self.source_records)
        if len(set(record_ids)) != len(record_ids):
            raise ValueError("source record identifiers must be unique")
        offsets = tuple(point.time_offset_ns for point in self.points)
        if tuple(sorted(set(offsets))) != offsets:
            raise ValueError("point time offsets must be unique and strictly ascending")
        dimensions = set(self.points[0].values)
        if any(set(point.values) != dimensions for point in self.points[1:]):
            raise ValueError("every point must carry the same explicit dimension keys")
        unknown_refs = {
            source_record_id
            for point in self.points
            for source_record_id in point.source_record_ids
            if source_record_id not in record_ids
        }
        if unknown_refs:
            raise ValueError(
                "points reference unknown source records: " + ", ".join(sorted(unknown_refs))
            )
        return self


class DimensionMapping(FrozenModel):
    """Explicit mapping from one dimension into one audible parameter."""

    mapping_id: Identifier
    dimension_id: Identifier
    parameter: AudibleParameter
    scaling: Scaling = Scaling.LINEAR
    input_minimum: FiniteNumber
    input_maximum: FiniteNumber
    output_minimum: FiniteNumber
    output_maximum: FiniteNumber
    outlier_policy: OutlierPolicy = OutlierPolicy.CLIP
    missing_policy: MissingPolicy = MissingPolicy.SILENCE
    uncertainty_policy: UncertaintyPolicy = UncertaintyPolicy.LABEL_ONLY
    uncertainty_maximum: Annotated[float, Field(gt=0.0, allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        """Require ordered domains and conservative audible output bounds."""
        if self.input_maximum <= self.input_minimum:
            raise ValueError("mapping input maximum must exceed minimum")
        if self.output_maximum < self.output_minimum:
            raise ValueError("mapping output maximum cannot precede minimum")
        if self.scaling is Scaling.LOG10 and self.input_minimum <= 0.0:
            raise ValueError("log10 scaling requires a positive input range")
        bounds = {
            AudibleParameter.FREQUENCY_HZ: (80.0, 1_000.0),
            AudibleParameter.AMPLITUDE: (0.0, 0.25),
            AudibleParameter.STEREO_PAN: (-1.0, 1.0),
        }[self.parameter]
        if self.output_minimum < bounds[0] or self.output_maximum > bounds[1]:
            raise ValueError(f"{self.parameter} output must stay in {bounds[0]}..={bounds[1]}")
        if (self.uncertainty_policy is UncertaintyPolicy.ATTENUATE_AMPLITUDE) != (
            self.uncertainty_maximum is not None
        ):
            raise ValueError(
                "uncertainty_maximum is required exactly for attenuate_amplitude policy"
            )
        return self


class SonificationConfig(FrozenModel):
    """Versioned mapping and bounded audition render configuration."""

    compiler_version: Literal["fluctara-cosmic-sonification-v1"] = SONIFICATION_COMPILER_VERSION
    renderer_version: Literal["fluctara-sinusoidal-linear-v1"] = SONIFICATION_RENDERER_VERSION
    sample_rate_hz: Annotated[int, Field(ge=8_000, le=48_000)] = 48_000
    frames_per_point: Annotated[int, Field(ge=80, le=96_000)] = 4_800
    mappings: tuple[DimensionMapping, ...] = Field(min_length=1, max_length=3)
    stale_policy: StalePolicy = StalePolicy.REJECT
    default_amplitude: Annotated[float, Field(ge=0.0, le=0.25, allow_inf_nan=False)] = 0.12
    default_pan: Annotated[float, Field(ge=-1.0, le=1.0, allow_inf_nan=False)] = 0.0

    @model_validator(mode="after")
    def validate_mapping_set(self) -> Self:
        """Require one pitch mapping and at most one mapping per audible control."""
        parameters = tuple(mapping.parameter for mapping in self.mappings)
        if len(set(parameters)) != len(parameters):
            raise ValueError("audible parameters may be mapped only once")
        if AudibleParameter.FREQUENCY_HZ not in parameters:
            raise ValueError("a frequency_hz mapping is required")
        mapping_ids = tuple(mapping.mapping_id for mapping in self.mappings)
        if len(set(mapping_ids)) != len(mapping_ids):
            raise ValueError("mapping identifiers must be unique")
        return self


class SonificationCompileRequest(FrozenModel):
    """Complete deterministic compiler input."""

    schema_version: Literal["fluctara.cosmic-sonification-request.v1"] = SONIFICATION_REQUEST_SCHEMA
    compiled_at: datetime
    dataset: SonificationDataset
    config: SonificationConfig

    @field_validator("compiled_at")
    @classmethod
    def normalise_compiled_at(cls, value: datetime) -> datetime:
        """Normalise an explicitly offset compilation instant to UTC."""
        return utc_instant(value, "compiled_at must carry an explicit UTC offset")

    @model_validator(mode="after")
    def mapped_dimensions_exist_and_fit(self) -> Self:
        """Bind every mapping to the dataset and enforce the frame budget."""
        dimensions = set(self.dataset.points[0].values)
        missing = {mapping.dimension_id for mapping in self.config.mappings} - dimensions
        if missing:
            raise ValueError(
                "mapped dimensions are absent from dataset: " + ", ".join(sorted(missing))
            )
        frames = len(self.dataset.points) * self.config.frames_per_point
        if frames > MAX_RENDER_FRAMES:
            raise ValueError(f"render exceeds {MAX_RENDER_FRAMES} frames")
        return self


class SonificationIREvent(FrozenModel):
    """One fully resolved audible control in compiler IR."""

    point_index: Annotated[int, Field(ge=0)]
    time_offset_ns: Annotated[int, Field(ge=0)]
    frequency_hz: Annotated[float, Field(ge=80.0, le=1_000.0, allow_inf_nan=False)]
    amplitude: Annotated[float, Field(ge=0.0, le=0.25, allow_inf_nan=False)]
    stereo_pan: Annotated[float, Field(ge=-1.0, le=1.0, allow_inf_nan=False)]
    missing_dimensions: tuple[Identifier, ...] = ()
    clipped_dimensions: tuple[Identifier, ...] = ()
    uncertainty_attenuation: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0


class SonificationIR(FrozenModel):
    """Deterministic, non-actuating sinusoidal audition IR."""

    schema_version: Literal["fluctara.cosmic-sonification-ir.v1"] = SONIFICATION_IR_SCHEMA
    compiler_version: Literal["fluctara-cosmic-sonification-v1"] = SONIFICATION_COMPILER_VERSION
    renderer_version: Literal["fluctara-sinusoidal-linear-v1"] = SONIFICATION_RENDERER_VERSION
    dataset_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    mapping_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    sample_rate_hz: Annotated[int, Field(ge=8_000, le=48_000)]
    frames_per_point: Annotated[int, Field(ge=80, le=96_000)]
    events: tuple[SonificationIREvent, ...] = Field(min_length=2, max_length=256)
    authority: Literal[
        (
            "sonification representation only; not evidence of causal, physical, "
            "biological, or therapeutic influence"
        )
    ] = (
        "sonification representation only; not evidence of causal, physical, "
        "biological, or therapeutic influence"
    )


@dataclass(frozen=True)
class SonificationPackage:
    """Audition archive and parsed evidence returned by the compiler."""

    archive: bytes
    archive_sha256: str
    wav_bytes: bytes
    ir: SonificationIR
    passport: dict[str, Any]
    receipt: dict[str, Any]


@dataclass(frozen=True)
class _MappedValue:
    value: float
    missing: bool
    clipped: bool
    attenuation: float


def _canonical_bytes(value: Any) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _scale(mapping: DimensionMapping, value: float) -> tuple[float, bool]:
    clipped = value < mapping.input_minimum or value > mapping.input_maximum
    if clipped and mapping.outlier_policy is OutlierPolicy.REJECT:
        raise RequestRefusal(f"outlier rejected for dimension {mapping.dimension_id}")
    bounded = min(max(value, mapping.input_minimum), mapping.input_maximum)
    if mapping.scaling is Scaling.LOG10:
        bounded = math.log10(bounded)
        input_minimum = math.log10(mapping.input_minimum)
        input_maximum = math.log10(mapping.input_maximum)
    else:
        input_minimum = mapping.input_minimum
        input_maximum = mapping.input_maximum
    normalised = (bounded - input_minimum) / (input_maximum - input_minimum)
    output = mapping.output_minimum + normalised * (mapping.output_maximum - mapping.output_minimum)
    return output, clipped


def _map_value(
    mapping: DimensionMapping,
    point: SonificationPoint,
    previous: float | None,
) -> _MappedValue:
    raw = point.values[mapping.dimension_id]
    if raw is None:
        if mapping.missing_policy is MissingPolicy.HOLD_PREVIOUS:
            if previous is None:
                raise RequestRefusal(
                    f"first value for {mapping.dimension_id} cannot hold a previous value"
                )
            return _MappedValue(previous, True, False, 1.0)
        midpoint = (mapping.output_minimum + mapping.output_maximum) / 2.0
        return _MappedValue(midpoint, True, False, 1.0)
    value, clipped = _scale(mapping, raw)
    attenuation = 1.0
    uncertainty = point.uncertainties.get(mapping.dimension_id)
    if (
        uncertainty is not None
        and mapping.uncertainty_policy is UncertaintyPolicy.ATTENUATE_AMPLITUDE
    ):
        assert mapping.uncertainty_maximum is not None
        attenuation = 1.0 - min(uncertainty / mapping.uncertainty_maximum, 1.0)
    return _MappedValue(value, False, clipped, attenuation)


def _compile_ir(request: SonificationCompileRequest) -> SonificationIR:
    dataset_sha256 = _digest(request.dataset)
    mapping_sha256 = _digest(request.config)
    previous: dict[AudibleParameter, float] = {}
    events: list[SonificationIREvent] = []
    for index, point in enumerate(request.dataset.points):
        controls = {
            AudibleParameter.AMPLITUDE: request.config.default_amplitude,
            AudibleParameter.STEREO_PAN: request.config.default_pan,
        }
        missing: list[str] = []
        clipped: list[str] = []
        attenuation = 1.0
        silence = False
        for mapping in request.config.mappings:
            mapped = _map_value(mapping, point, previous.get(mapping.parameter))
            controls[mapping.parameter] = mapped.value
            previous[mapping.parameter] = mapped.value
            if mapped.missing:
                missing.append(mapping.dimension_id)
                if mapping.missing_policy is MissingPolicy.SILENCE:
                    silence = True
            if mapped.clipped:
                clipped.append(mapping.dimension_id)
            attenuation = min(attenuation, mapped.attenuation)
        amplitude = 0.0 if silence else controls[AudibleParameter.AMPLITUDE] * attenuation
        events.append(
            SonificationIREvent(
                point_index=index,
                time_offset_ns=point.time_offset_ns,
                frequency_hz=controls[AudibleParameter.FREQUENCY_HZ],
                amplitude=amplitude,
                stereo_pan=controls[AudibleParameter.STEREO_PAN],
                missing_dimensions=tuple(sorted(missing)),
                clipped_dimensions=tuple(sorted(clipped)),
                uncertainty_attenuation=attenuation,
            )
        )
    if all(event.amplitude == 0.0 for event in events):
        raise RequestRefusal("mapping produced an entirely silent audition")
    return SonificationIR(
        dataset_sha256=dataset_sha256,
        mapping_sha256=mapping_sha256,
        sample_rate_hz=request.config.sample_rate_hz,
        frames_per_point=request.config.frames_per_point,
        events=tuple(events),
    )


def _python_render(ir: SonificationIR) -> tuple[FloatArray, dict[str, Any]]:
    frames = len(ir.events) * ir.frames_per_point
    channels = np.empty((frames, 2), dtype=np.float64)
    phase = 0.0
    ramp_frames = min(ir.sample_rate_hz // 100, frames // 2)
    for frame in range(frames):
        event_index, local_frame = divmod(frame, ir.frames_per_point)
        current = ir.events[event_index]
        next_event = ir.events[min(event_index + 1, len(ir.events) - 1)]
        alpha = local_frame / ir.frames_per_point
        frequency_hz = (
            current.frequency_hz + (next_event.frequency_hz - current.frequency_hz) * alpha
        )
        amplitude = current.amplitude + (next_event.amplitude - current.amplitude) * alpha
        pan = current.stereo_pan + (next_event.stereo_pan - current.stereo_pan) * alpha
        if frame < ramp_frames:
            envelope = 0.5 - 0.5 * math.cos(math.pi * frame / (ramp_frames - 1))
        elif frame >= frames - ramp_frames:
            mirrored = frames - 1 - frame
            envelope = 0.5 - 0.5 * math.cos(math.pi * mirrored / (ramp_frames - 1))
        else:
            envelope = 1.0
        sample = math.sin(phase) * amplitude * envelope
        channels[frame, 0] = sample * (1.0 - max(pan, 0.0))
        channels[frame, 1] = sample * (1.0 + min(pan, 0.0))
        phase = math.fmod(phase + math.tau * frequency_hz / ir.sample_rate_hz, math.tau)
    pcm = np.asarray(channels, dtype="<f4", order="C")
    manifest = {
        "schema_version": SONIFICATION_RENDER_SCHEMA,
        "renderer_version": SONIFICATION_RENDERER_VERSION,
        "renderer_backend": "python-f64-f32-v1",
        "sample_rate_hz": ir.sample_rate_hz,
        "channels": 2,
        "frames": frames,
        "pcm_sha256": hashlib.sha256(pcm.tobytes(order="C")).hexdigest(),
    }
    return channels, manifest


def _render(ir: SonificationIR) -> tuple[FloatArray, dict[str, Any]]:
    request = {
        "schema_version": SONIFICATION_RENDER_SCHEMA,
        "sample_rate_hz": ir.sample_rate_hz,
        "frames_per_event": ir.frames_per_point,
        "events": [
            {
                "frequency_hz": event.frequency_hz,
                "amplitude": event.amplitude,
                "pan": event.stereo_pan,
            }
            for event in ir.events
        ],
    }
    try:
        from fluctara_engine import py_render_sonification
    except ImportError:
        return _python_render(ir)
    try:
        raw_channels, raw_manifest = py_render_sonification(_canonical_bytes(request).decode())
        manifest = json.loads(raw_manifest)
    except ValueError as exc:
        # The request was validated here first, so a native refusal (serde or renderer
        # text) or an unreadable manifest is a renderer fault, not a caller error.
        raise SonificationRenderError(f"Rust renderer refused a validated request: {exc}") from exc
    channels = np.asarray(raw_channels, dtype=np.float64).T
    if channels.shape != (len(ir.events) * ir.frames_per_point, 2):
        raise SonificationRenderError("Rust renderer returned an unexpected PCM shape")
    pcm_sha256 = hashlib.sha256(
        np.asarray(channels, dtype="<f4", order="C").tobytes(order="C")
    ).hexdigest()
    expected = {
        "schema_version": SONIFICATION_RENDER_SCHEMA,
        "renderer_version": SONIFICATION_RENDERER_VERSION,
        "sample_rate_hz": ir.sample_rate_hz,
        "channels": 2,
        "frames": channels.shape[0],
        "pcm_sha256": pcm_sha256,
    }
    if manifest != expected:
        raise SonificationRenderError("Rust sonification manifest does not bind returned PCM")
    return channels, expected | {"renderer_backend": "rust-f32-v1"}


def _stale_record_ids(request: SonificationCompileRequest) -> tuple[str, ...]:
    return tuple(
        sorted(
            record.record_id
            for record in request.dataset.source_records
            if record.freshness.is_stale_at(request.compiled_at)
        )
    )


def _source_receipts(request: SonificationCompileRequest) -> list[dict[str, str]]:
    return [
        {
            "record_id": record.record_id,
            "source_id": record.source_id,
            "layer": record.layer.value,
            "record_sha256": _digest(record),
        }
        for record in sorted(request.dataset.source_records, key=lambda item: item.record_id)
    ]


def _transcript(ir: SonificationIR) -> tuple[str, ...]:
    lines = [
        "Audition only. Sonification represents supplied data and does not demonstrate influence.",
        (
            f"{len(ir.events)} points; {ir.sample_rate_hz} Hz; "
            f"{ir.frames_per_point / ir.sample_rate_hz:.6f} seconds per point."
        ),
    ]
    for event in ir.events:
        flags = []
        if event.missing_dimensions:
            flags.append("missing=" + ",".join(event.missing_dimensions))
        if event.clipped_dimensions:
            flags.append("clipped=" + ",".join(event.clipped_dimensions))
        if event.uncertainty_attenuation < 1.0:
            flags.append(f"uncertainty_gain={event.uncertainty_attenuation:.6f}")
        suffix = "; " + "; ".join(flags) if flags else ""
        lines.append(
            f"Point {event.point_index + 1}: {event.frequency_hz:.6f} Hz, "
            f"amplitude {event.amplitude:.6f}, pan {event.stereo_pan:.6f}{suffix}."
        )
    return tuple(lines)


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def compile_sonification(request: SonificationCompileRequest) -> SonificationPackage:
    """Compile, render, quality-gate, and package one bounded audition.

    The exact request, embedded provenance, mapping, IR, renderer backend, PCM,
    WAVE bytes, quality receipt, accessibility transcript, and package entries
    are content-addressed. The result authorises neither physical output nor a
    causal or therapeutic interpretation.
    """
    stale_record_ids = _stale_record_ids(request)
    if stale_record_ids and request.config.stale_policy is StalePolicy.REJECT:
        raise RequestRefusal(f"stale source records rejected: {list(stale_record_ids)}")
    ir = _compile_ir(request)
    channels, render_manifest = _render(ir)
    pcm_sha256 = hashlib.sha256(
        np.asarray(channels, dtype="<f4", order="C").tobytes(order="C")
    ).hexdigest()
    quality_config = QualityConfig(
        sample_rate_hz=ir.sample_rate_hz,
        high_band_hz=min(3_000.0, ir.sample_rate_hz * 0.45),
        max_sample_peak_linear=0.26,
        max_true_peak_dbtp=-6.0,
        max_abs_dc_linear=0.02,
        max_silence_fraction=1.0,
        max_seam_jump_linear=0.05,
        max_seam_jump_over_derivative_rms=8.0,
        reject_polarity_warning=False,
        expected_audio_sha256=pcm_sha256,
    )
    quality_report = analyze_pcm(
        channels,
        quality_config,
        boundaries=tuple(index * ir.frames_per_point for index in range(1, len(ir.events))),
    )
    require_quality(quality_report)
    wav_bytes = stereo_to_wav_bytes(
        channels[:, 0].astype(np.float32),
        channels[:, 1].astype(np.float32),
        ir.sample_rate_hz,
        bit_depth=24,
    )
    transcript = _transcript(ir)
    inputs_sha256 = _digest(request)
    ir_sha256 = _digest(ir)
    passport_core: dict[str, Any] = {
        "schema_version": SONIFICATION_PASSPORT_SCHEMA,
        "compiler_version": SONIFICATION_COMPILER_VERSION,
        "renderer": render_manifest,
        "dataset_id": request.dataset.dataset_id,
        "dataset_version": request.dataset.dataset_version,
        "dataset_sha256": ir.dataset_sha256,
        "mapping_sha256": ir.mapping_sha256,
        "inputs_sha256": inputs_sha256,
        "ir_sha256": ir_sha256,
        "source_records": _source_receipts(request),
        "compiled_at": request.compiled_at.isoformat().replace("+00:00", "Z"),
        "stale_policy": request.config.stale_policy.value,
        "stale_record_ids": list(stale_record_ids),
        "time_compression": {
            "source_span_ns": (
                request.dataset.points[-1].time_offset_ns - request.dataset.points[0].time_offset_ns
            ),
            "audition_duration_seconds": channels.shape[0] / ir.sample_rate_hz,
            "seconds_per_point": ir.frames_per_point / ir.sample_rate_hz,
        },
        "mapping_explanation": [
            {
                "mapping_id": mapping.mapping_id,
                "dimension_id": mapping.dimension_id,
                "parameter": mapping.parameter.value,
                "scaling": mapping.scaling.value,
                "input_range": [mapping.input_minimum, mapping.input_maximum],
                "output_range": [mapping.output_minimum, mapping.output_maximum],
                "outlier_policy": mapping.outlier_policy.value,
                "missing_policy": mapping.missing_policy.value,
                "uncertainty_policy": mapping.uncertainty_policy.value,
                "uncertainty_maximum": mapping.uncertainty_maximum,
            }
            for mapping in request.config.mappings
        ],
        "accessibility": {
            "autoplay": False,
            "transcript_included": True,
            "audition_label": "Data sonification audition",
            "pause_seek_controls_required_by_consumer": True,
        },
        "authority": (
            "sonification representation only; not evidence of causal, physical, "
            "astronomical, biological, or therapeutic influence"
        ),
    }
    passport = passport_core | {"passport_sha256": _digest(passport_core)}
    receipt_core: dict[str, Any] = {
        "schema_version": SONIFICATION_RECEIPT_SCHEMA,
        "passport_sha256": passport["passport_sha256"],
        "inputs_sha256": inputs_sha256,
        "ir_sha256": ir_sha256,
        "pcm_sha256": pcm_sha256,
        "wav_sha256": hashlib.sha256(wav_bytes).hexdigest(),
        "quality_receipt_sha256": quality_report["receipt_sha256"],
        "quality_passed": quality_report["passed"],
        "renderer_backend": render_manifest["renderer_backend"],
        "authority": "build evidence only; not publication, release, sale, safety, or efficacy",
    }
    receipt = receipt_core | {"receipt_sha256": _digest(receipt_core)}
    entries = {
        "audition.wav": wav_bytes,
        "audition_transcript.txt": ("\n".join(transcript) + "\n").encode(),
        "build_receipt.json": _canonical_bytes(receipt),
        "mapping_passport.json": _canonical_bytes(passport),
        "quality_receipt.json": _canonical_bytes(quality_report),
        "sonification_ir.json": _canonical_bytes(ir),
    }
    archive = _zip(entries)
    return SonificationPackage(
        archive=archive,
        archive_sha256=hashlib.sha256(archive).hexdigest(),
        wav_bytes=wav_bytes,
        ir=ir,
        passport=passport,
        receipt=receipt,
    )


def sonification_schema_bundle() -> dict[str, Any]:
    """Return discoverable request and IR JSON Schemas."""
    return {
        "schema_version": 1,
        "request_schema_id": SONIFICATION_REQUEST_SCHEMA,
        "ir_schema_id": SONIFICATION_IR_SCHEMA,
        "request": SonificationCompileRequest.model_json_schema(),
        "ir": SonificationIR.model_json_schema(),
    }


__all__ = [
    "AudibleParameter",
    "DimensionMapping",
    "MissingPolicy",
    "OutlierPolicy",
    "Scaling",
    "SonificationCompileRequest",
    "SonificationConfig",
    "SonificationDataset",
    "SonificationIR",
    "SonificationIREvent",
    "SonificationPackage",
    "SonificationPoint",
    "StalePolicy",
    "UncertaintyPolicy",
    "compile_sonification",
    "sonification_schema_bundle",
]
