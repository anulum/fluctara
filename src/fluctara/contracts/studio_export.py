# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frozen audio export contracts
"""Bind an audio export to an immutable Studio revision and observed output.

These contracts convey neither source rights nor account admission. The job
orchestrator derives those from the authenticated account and existing ledger.
Canonical PCM identifies the declared quantized master before compression;
encoded artifact equality and perceptual playback parity are separate evidence.
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from fluctara.contracts.programme_passport import (
    BuildOutput,
    canonical_programme_build_json,
)
from fluctara.contracts.studio_audiovisual import (
    AUDIOVISUAL_MANIFEST_SCHEMA,
    StudioAudiovisualSettings,
)
from fluctara.contracts.studio_project import (
    Digest,
    PortableStudioDocument,
    RequestKey,
    StudioProjectContent,
)

ExportFormat = Literal["wav", "flac", "mp3"]
StudioExportFormat = ExportFormat | Literal["audiovisual"]
ExportMediaType = Literal["audio/wav", "audio/flac", "audio/mpeg", "application/zip"]
ExportState = Literal["queued", "running", "failed", "succeeded", "cancelled"]
Frames = Annotated[int, Field(ge=1, le=192000 * 6 * 3600)]
ProjectId = Annotated[str, Field(pattern=r"^studio-[0-9a-f]{32}$")]
OperationId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
# Only MPEG-1 rates preserve the declared fixed 320 kbps output without resampling.
MP3_SAMPLE_RATES = frozenset({32000, 44100, 48000})
#: Minimum subcarrier frequency (Hz) requiring lossless container preservation.
HIGH_FREQUENCY_SUBCARRIER_MIN_HZ = 17_500.0
#: Lossless export formats permitted when a track declares high-frequency control subcarriers.
HIGH_FREQUENCY_SUBCARRIER_LOSSLESS_FORMATS = frozenset({"wav", "flac"})
#: Sample rates permitted for high-frequency control subcarrier exports.
HIGH_FREQUENCY_SUBCARRIER_SAMPLE_RATES = frozenset({48_000, 96_000})
#: Parameter keys that declare an ultrasonic or high-frequency control subcarrier in Hz.
_SUBCARRIER_FREQUENCY_KEYS = ("subcarrier_hz", "high_frequency_subcarrier_hz", "carrier_hz")


def declares_high_frequency_subcarrier(content: StudioProjectContent | object) -> bool:
    """Return whether frozen Studio project content declares a subcarrier at or above 17.5 kHz."""
    if not isinstance(content, StudioProjectContent):
        return False
    params = content.settings.parameters
    for key in _SUBCARRIER_FREQUENCY_KEYS:
        value = params.get(key)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and float(value) >= HIGH_FREQUENCY_SUBCARRIER_MIN_HZ
        ):
            return True
    return False


def validate_subcarrier_export_container(
    *,
    export_format: str,
    sample_rate_hz: int,
    has_high_frequency_subcarrier: bool,
) -> None:
    """Refuse lossy containers or unsupported clocks for high-frequency control subcarrier tracks.

    Parameters
    ----------
    export_format : str
        Declared output format (for example ``"wav"``, ``"flac"``, or ``"mp3"``).
    sample_rate_hz : int
        Declared output PCM sample clock in hertz.
    has_high_frequency_subcarrier : bool
        Whether the track declares a control subcarrier at or above ``17.5 kHz``.

    Raises
    ------
    ValueError
        If a high-frequency subcarrier track requests a lossy container or a sample
        rate outside ``{48000, 96000}`` Hz.
    """
    if not has_high_frequency_subcarrier:
        return
    if export_format not in HIGH_FREQUENCY_SUBCARRIER_LOSSLESS_FORMATS:
        raise ValueError(
            "High-frequency control subcarriers require a lossless WAV or FLAC container"
        )
    if sample_rate_hz not in HIGH_FREQUENCY_SUBCARRIER_SAMPLE_RATES:
        raise ValueError(
            "High-frequency control subcarriers require a 48000 or 96000 Hz sample rate"
        )


def _integer_literal(value: object) -> object:
    """Require an actual integer before Pydantic compares a numeric literal."""
    if type(value) is not int:
        raise ValueError("Export precision and channel count must be integers")
    return value


ExportDepth = Annotated[Literal[16, 24, 32], BeforeValidator(_integer_literal)]
Stereo = Annotated[Literal[2], BeforeValidator(_integer_literal)]


class ExportSettings(BaseModel):
    """Explicit bounded output quality; MP3 bit depth names its input master.

    FLAC supports integer masters only. A 32-bit WAV is IEEE float, matching
    the existing PCM writer. No sample-rate conversion is implicit in a job.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    format: Literal["wav", "flac", "mp3"] = "wav"
    bit_depth: ExportDepth = 24
    cycles: Annotated[int, Field(ge=1, le=32)] = 1

    @model_validator(mode="after")
    def supported_quality(self) -> Self:
        """Refuse a float master in FLAC instead of silently changing precision."""
        if self.format == "flac" and self.bit_depth == 32:
            raise ValueError("FLAC requires a 16-bit or 24-bit integer master")
        return self


class SubmitStudioExport(BaseModel):
    """Name a saved revision and its observed digest, never a mutable draft."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    idempotency_key: RequestKey
    project_id: ProjectId
    revision: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    content_sha256: Digest
    settings: ExportSettings | StudioAudiovisualSettings = Field(default_factory=ExportSettings)


class ExportRendererIdentity(BaseModel):
    """Actual code and toolchain identity frozen before account reservation.

    The digest identifies source and native artifacts actually selected by the
    renderer. The toolchain is an explicit version allowlist, never an environment
    dump. It is not a claim that another platform reproduces encoded bytes.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    renderer: Literal[
        "fluctara.studio-audio-renderer.v1", "fluctara.studio-audiovisual-renderer.v1"
    ] = "fluctara.studio-audio-renderer.v1"
    source_sha256: Digest
    dependency_sha256: Digest
    toolchain: Annotated[dict[str, str], Field(min_length=1, max_length=16)]

    @model_validator(mode="after")
    def bounded_toolchain(self) -> Self:
        """Keep version metadata finite and printable without accepting control text."""
        for name, value in self.toolchain.items():
            if (
                not name
                or len(name) > 64
                or not value
                or len(value) > 256
                or any(ord(character) < 32 for character in name + value)
            ):
                raise ValueError("Invalid export toolchain metadata")
        return self


class StudioExportManifest(BaseModel):
    """Complete private rendering input, independent of later edits or job state."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal[
        "fluctara.studio-audio-export.v1", "fluctara.studio-audiovisual-export.v1"
    ] = "fluctara.studio-audio-export.v1"
    project_id: ProjectId
    revision: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    portable: PortableStudioDocument
    settings: ExportSettings | StudioAudiovisualSettings
    renderer: ExportRendererIdentity
    sample_rate_hz: Annotated[int, Field(ge=8000, le=192000)]
    frame_count: Frames
    channels: Stereo = 2

    @model_validator(mode="after")
    def exact_revision_shape(self) -> Self:
        """Derive frames and rate from frozen content, never a second declaration."""
        audiovisual = isinstance(self.settings, StudioAudiovisualSettings)
        if (self.schema_version == AUDIOVISUAL_MANIFEST_SCHEMA) != audiovisual:
            raise ValueError("Export schema does not match its audio or audiovisual settings")
        if (self.renderer.renderer == "fluctara.studio-audiovisual-renderer.v1") != audiovisual:
            raise ValueError("Export renderer does not match its audio or audiovisual settings")
        if len(self.portable.content_json.encode("utf-8")) > 65536:
            raise ValueError("Export content exceeds the portable UTF-8 byte bound")
        content = self.portable.content()
        if isinstance(content, StudioProjectContent):
            rate = content.settings.parameters.get("sample_rate")
            duration = content.settings.parameters.get("duration_s")
            if (
                not isinstance(rate, int)
                or not isinstance(duration, int | float)
                or duration <= 0
                or self.settings.cycles != 1
            ):
                raise ValueError("Generator export requires effective duration and rate")
            frames = max(1, int(rate * duration))
        else:
            rate = content.sample_rate_hz
            frames = sum(scene.duration_frames for scene in content.scenes) * self.settings.cycles
            if self.settings.cycles > 1 and not content.loop:
                raise ValueError("Multiple cycles require an authored looping timeline")
        if rate != self.sample_rate_hz or frames != self.frame_count:
            raise ValueError("Export frame count or sample rate differs from its revision")
        if isinstance(self.settings, StudioAudiovisualSettings):
            self.settings.video.validate_audio(self.frame_count, self.sample_rate_hz)
        if self.settings.format == "mp3" and rate not in MP3_SAMPLE_RATES:
            raise ValueError("MP3 cannot preserve 320 kbps at this revision's sample rate")
        validate_subcarrier_export_container(
            export_format=self.settings.format,
            sample_rate_hz=self.sample_rate_hz,
            has_high_frequency_subcarrier=declares_high_frequency_subcarrier(content),
        )
        return self


def studio_export_manifest_json(manifest: StudioExportManifest) -> str:
    """Return canonical passport-compatible JSON for exact frozen request custody.

    Parameters
    ----------
    manifest : StudioExportManifest
        Validated input whose portable project already verifies its own digest.

    Returns
    -------
    str
        Compact sorted UTF-8-compatible JSON with finite numbers.
    """
    return canonical_programme_build_json(manifest)


def studio_export_manifest_digest(manifest: StudioExportManifest) -> str:
    """Hash the exact canonical manifest, including quality and renderer identity."""
    return hashlib.sha256(studio_export_manifest_json(manifest).encode("utf-8")).hexdigest()


class ExportMasteringObservation(BaseModel):
    """Observed PCM treatment without inventing a commercial mastering approval.

    Sample peak and clipping count describe the rendered master before writer
    clamping. They do not measure true peak, integrated loudness or clinical dose.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    normalization: Literal["none"] = "none"
    sample_peak: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    clipped_samples: Annotated[int, Field(ge=0)]


class StudioExportReceipt(BaseModel):
    """Measured output bound to its frozen input and independently verifiable bytes."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal[
        "fluctara.studio-audio-export-receipt.v1",
        "fluctara.studio-audiovisual-export-receipt.v1",
    ] = "fluctara.studio-audio-export-receipt.v1"
    manifest_sha256: Digest
    canonical_pcm_sha256: Digest
    artifact: BuildOutput
    media_type: ExportMediaType
    sample_rate_hz: Annotated[int, Field(ge=8000, le=192000)]
    frame_count: Frames
    channels: Stereo = 2
    master_bit_depth: ExportDepth
    codec: Annotated[str, Field(min_length=1, max_length=256)]
    mastering: ExportMasteringObservation


class StudioExportJob(BaseModel):
    """Owner-scoped state projected from ledger settlement and orchestration custody."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    operation_id: OperationId
    state: ExportState
    cancellation_requested: bool
    manifest: StudioExportManifest
    manifest_sha256: Digest
    receipt: StudioExportReceipt | None = None
    failure: Annotated[str | None, Field(min_length=1, max_length=256)] = None

    @model_validator(mode="after")
    def bound_state(self) -> Self:
        """Refuse altered manifests, contradictory terminal state or foreign output."""
        if self.manifest_sha256 != studio_export_manifest_digest(self.manifest):
            raise ValueError("Export manifest digest mismatch")
        if (self.state == "succeeded") != (self.receipt is not None):
            raise ValueError("Only succeeded exports hold a completed receipt")
        if (self.state == "failed") != (self.failure is not None):
            raise ValueError("Only failed exports hold a failure reason")
        if self.receipt is not None and (
            self.receipt.manifest_sha256 != self.manifest_sha256
            or self.receipt.artifact.asset_id != self.operation_id
            or self.receipt.frame_count != self.manifest.frame_count
            or self.receipt.sample_rate_hz != self.manifest.sample_rate_hz
            or self.receipt.master_bit_depth != self.manifest.settings.bit_depth
            or self.receipt.media_type
            != {
                "wav": "audio/wav",
                "flac": "audio/flac",
                "mp3": "audio/mpeg",
                "audiovisual": "application/zip",
            }[self.manifest.settings.format]
            or (self.receipt.schema_version == "fluctara.studio-audiovisual-export-receipt.v1")
            != isinstance(self.manifest.settings, StudioAudiovisualSettings)
        ):
            raise ValueError("Export receipt does not match the frozen job")
        return self


class StudioExportPage(BaseModel):
    """A bounded cursor page without a claim that the whole library was returned."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    jobs: Annotated[list[StudioExportJob], Field(max_length=100)]
    next_cursor: OperationId | None


class StudioExportDownloadAccess(BaseModel):
    """Short-lived authorization requiring current account authentication at download."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticket: Annotated[str, Field(min_length=1, max_length=2048)]
    expires_at: Annotated[int, Field(ge=1)]
