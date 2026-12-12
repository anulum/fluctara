# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generation Compatibility
"""Legacy CCW generation routes on top of the current FLUCTARA stack.

``/quick-generate`` and ``/generate-preset`` return protocol blueprints. The three render
routes are queued generators: they require an ``Idempotency-Key``, reserve one
``audio_generations`` unit through the durable render queue and answer like
``/api/v1/audio`` generators (200 with the file, 202 while rendering, 429 at capacity).
``/generate-multicarrier`` renders a stereo WAV
(:mod:`fluctara.generation.multi_carrier_audio`); ``/generate-multichannel`` and
``/generate-multichannel/full-body`` render a stored ZIP of per-channel WAVs and a manifest
(:mod:`fluctara.generation.multi_channel_audio`). A render whose WAV would exceed the 4 GiB
RIFF limit is refused with 422 before admission.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.protocolgen import _suite
from fluctara.audio.block_render import frame_count
from fluctara.audio.pcm_stream import fits_wav, wav_content_length
from fluctara.generation import multi_carrier_audio as carriers_audio
from fluctara.generation import multi_channel_audio as channels_audio
from fluctara.protocolgen.blueprints import BlueprintGenerator, InvalidDuration

router = APIRouter(tags=["generation-compat"])

MetatronNode = Literal[
    "core_torso",
    "head_crown",
    "upper_limb_proximal",
    "upper_limb_distal",
    "pelvis_root",
    "lower_limb_proximal",
    "lower_limb_distal",
]
Element = Literal["Wood", "Fire", "Earth", "Metal", "Water"]
ScpnLayer = Literal[
    "L1",
    "L2",
    "L3",
    "L4",
    "L5",
    "L6",
    "L7",
    "L8",
    "L9",
    "L10",
    "L11",
    "L12",
    "L13",
    "L14",
    "L15",
    "L16",
]
#: Most body or ultrasonic channels one request may list, as for audio mixes.
MAX_LEGACY_CHANNELS = 32


class QuickGenerateRequest(BaseModel):
    """Goal, duration and optional template of a legacy quick blueprint."""

    model_config = ConfigDict(extra="ignore")

    goal: str = "meditation"
    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    duration_seconds: int | None = Field(default=None, ge=1, le=7200)
    template_id: str | None = None
    preset_name: str | None = None
    metadata: dict[str, Any] | None = None
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class PresetGenerateRequest(BaseModel):
    """Preset name, goal and carrier settings of a legacy preset blueprint."""

    model_config = ConfigDict(allow_inf_nan=False)
    model_config = ConfigDict(extra="ignore")

    preset_name: str | None = None
    goal: str = "meditation"
    carrier_frequency: float = Field(400.0, ge=20.0, le=1000.0)
    carrier_frequencies: list[float] | None = None
    binaural_beat_frequency: float = Field(10.0, ge=0.01, le=100.0)
    duration_minutes: float = Field(30.0, ge=5.0, le=360.0)
    intensity: float = Field(0.7, ge=0.1, le=1.0)
    audio_type: str = "binaural"
    sample_rate: int = 44100
    chaos_enabled: bool = True
    attractor_type: str = "lorenz"
    layers: int | None = Field(default=None, ge=1, le=16)


class CarrierSpec(BaseModel):
    """One carrier of a legacy multi-carrier render."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    carrier_hz: float = Field(..., ge=20.0, le=1000.0)
    beat_hz: float = Field(..., ge=0.01, le=100.0)
    audio_type: Literal["binaural", "isochronic", "hybrid"] = "binaural"
    amplitude: float = Field(1.0, ge=0.1, le=1.0)
    enabled: bool = True
    duty_cycle: float = Field(0.5, ge=0.1, le=0.9)


class MultiCarrierGenerateRequest(BaseModel):
    """Carriers, duration, format and session shaping of a legacy multi-carrier render."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    carriers: list[CarrierSpec] = Field(..., min_length=1, max_length=8)
    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    sample_rate: int = Field(44100, ge=22050, le=96000)
    bit_depth: Literal[16, 24, 32] = 32
    mixing_strategy: Literal["harmonic", "golden", "fibonacci", "adaptive"] = "golden"
    master_amplitude: float = Field(0.85, ge=0.1, le=0.95)
    habituation_prevention: bool = True
    drift_percent: float = Field(3.0, ge=0.0, le=10.0)
    use_session_phases: bool = True
    ramp_in_seconds: float = Field(10.0, ge=0.0, le=60.0)
    ramp_out_seconds: float = Field(15.0, ge=0.0, le=60.0)

    @model_validator(mode="after")
    def renderable(self) -> MultiCarrierGenerateRequest:
        """Require an enabled carrier and a WAV within the 4 GiB RIFF limit."""
        if not any(carrier.enabled for carrier in self.carriers):
            raise ValueError("at least one carrier must be enabled")
        if not fits_wav(self.frames(), 2, self.bit_depth):
            raise ValueError(
                "the render exceeds the 4 GiB WAV size limit; shorten it or lower its rate"
                " or bit depth"
            )
        return self

    def frames(self) -> int:
        """Return the frames of the render."""
        return frame_count(self.duration_minutes * 60.0, self.sample_rate)

    def settings(self) -> carriers_audio.SessionSettings:
        """Return the renderer settings of this request."""
        return carriers_audio.SessionSettings(
            carriers=tuple(
                carriers_audio.SessionCarrier(
                    carrier_hz=carrier.carrier_hz,
                    beat_hz=carrier.beat_hz,
                    kind=carriers_audio.CarrierKind(carrier.audio_type),
                    amplitude=carrier.amplitude,
                    duty_cycle=carrier.duty_cycle,
                )
                for carrier in self.carriers
                if carrier.enabled
            ),
            duration_minutes=self.duration_minutes,
            sample_rate=self.sample_rate,
            bit_depth=self.bit_depth,
            strategy=carriers_audio.MixingStrategy(self.mixing_strategy),
            master_amplitude=self.master_amplitude,
            drift_percent=self.drift_percent if self.habituation_prevention else 0.0,
            use_session_phases=self.use_session_phases,
            ramp_in_seconds=self.ramp_in_seconds,
            ramp_out_seconds=self.ramp_out_seconds,
        )


class BodyChannelSpec(BaseModel):
    """One body-region channel of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    metatron_node: MetatronNode
    carrier_hz: float = Field(256.0, ge=20.0, le=2000.0)
    modulation_hz: float = Field(7.83, ge=0.01, le=100.0)
    amplitude: float = Field(0.8, ge=0.1, le=1.0)
    waveform: Literal["sine", "triangle", "square", "sawtooth", "isochronic", "am", "fm"] = "sine"
    element: Element | None = None
    scpn_layer: ScpnLayer | None = None
    enabled: bool = True


class UltrasonicChannelSpec(BaseModel):
    """One ultrasonic channel of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    metatron_node: MetatronNode
    ultrasonic_hz: float = Field(..., ge=20000.0, le=50000.0)
    modulation_hz: float = Field(40.0, ge=0.01, le=1000.0)
    amplitude: float = Field(0.5, ge=0.1, le=1.0)
    enabled: bool = True


def _require_renderable(settings: channels_audio.MultichannelSettings) -> None:
    """Require an enabled channel and every WAV of ``settings`` within the 4 GiB RIFF limit."""
    if not channels_audio.stems(settings):
        raise ValueError("at least one channel must be enabled")
    oversized = channels_audio.oversized_stems(settings)
    if oversized:
        raise ValueError(
            f"{', '.join(oversized)} would exceed the 4 GiB WAV size limit; shorten the render"
            " or lower its rate or bit depth"
        )


class MultiChannelGenerateRequest(BaseModel):
    """Ear, body and ultrasonic channels, duration and format of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    ear_enabled: bool = True
    ear_carrier_hz: float = Field(400.0, ge=20.0, le=1000.0)
    ear_beat_hz: float = Field(10.0, ge=0.01, le=100.0)
    body_channels: list[BodyChannelSpec] = Field(
        default_factory=list, max_length=MAX_LEGACY_CHANNELS
    )
    ultrasonic_channels: list[UltrasonicChannelSpec] = Field(
        default_factory=list, max_length=MAX_LEGACY_CHANNELS
    )
    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    sample_rate: int = Field(44100, ge=22050, le=96000)
    bit_depth: Literal[16, 24, 32] = 32
    master_amplitude: float = Field(0.85, ge=0.1, le=0.95)
    acupuncture_modulation: bool = True
    element_harmonics: bool = True
    scpn_layer_targeting: ScpnLayer | None = None
    ramp_in_seconds: float = Field(10.0, ge=0.0, le=60.0)
    ramp_out_seconds: float = Field(15.0, ge=0.0, le=60.0)

    @model_validator(mode="after")
    def renderable(self) -> MultiChannelGenerateRequest:
        """Require an enabled channel and every WAV within the 4 GiB RIFF limit."""
        _require_renderable(self.settings())
        return self

    def settings(self) -> channels_audio.MultichannelSettings:
        """Return the renderer settings of this request."""
        return channels_audio.MultichannelSettings(
            ear_enabled=self.ear_enabled,
            ear_carrier_hz=self.ear_carrier_hz,
            ear_beat_hz=self.ear_beat_hz,
            body=tuple(
                channels_audio.BodyChannel(
                    name=f"bc_{spec.metatron_node}_{index}",
                    carrier_hz=spec.carrier_hz,
                    modulation_hz=channels_audio.body_modulation_hz(
                        spec.modulation_hz,
                        spec.scpn_layer or self.scpn_layer_targeting,
                        spec.element,
                        self.element_harmonics,
                    ),
                    amplitude=spec.amplitude,
                    waveform=channels_audio.Waveform(spec.waveform),
                )
                for index, spec in enumerate(self.body_channels)
                if spec.enabled
            ),
            ultrasonic=tuple(
                channels_audio.UltrasonicChannel(
                    name=f"us_{spec.metatron_node}_{index}",
                    ultrasonic_hz=spec.ultrasonic_hz,
                    modulation_hz=spec.modulation_hz,
                    amplitude=spec.amplitude,
                )
                for index, spec in enumerate(self.ultrasonic_channels)
                if spec.enabled
            ),
            duration_minutes=self.duration_minutes,
            sample_rate=self.sample_rate,
            bit_depth=self.bit_depth,
            master_amplitude=self.master_amplitude,
            ramp_in_seconds=self.ramp_in_seconds,
            ramp_out_seconds=self.ramp_out_seconds,
        )


class FullBodyGenerateRequest(BaseModel):
    """Query parameters of the legacy full-body render: duration, layer and ultrasonic array."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    scpn_layer: ScpnLayer | None = None
    include_ultrasonic: bool = False

    @model_validator(mode="after")
    def renderable(self) -> FullBodyGenerateRequest:
        """Require every WAV of the layout within the 4 GiB RIFF limit."""
        _require_renderable(self.settings())
        return self

    def settings(self) -> channels_audio.MultichannelSettings:
        """Return the original full-body layout: ears, seven body regions, optional array."""
        nodes = list(channels_audio.METATRON_NODES)
        return channels_audio.MultichannelSettings(
            ear_enabled=True,
            ear_carrier_hz=400.0,
            ear_beat_hz=10.0,
            body=tuple(
                channels_audio.BodyChannel(
                    name=f"bc_{node}_0",
                    carrier_hz=carrier_hz,
                    modulation_hz=channels_audio.body_modulation_hz(
                        7.83, self.scpn_layer, element, True
                    ),
                    amplitude=0.8,
                    waveform=channels_audio.Waveform.SINE,
                )
                for node, (carrier_hz, element) in channels_audio.METATRON_NODES.items()
            ),
            ultrasonic=tuple(
                channels_audio.UltrasonicChannel(
                    name=f"us_{nodes[index % len(nodes)]}_{index}",
                    ultrasonic_hz=frequency,
                    modulation_hz=40.0,
                    amplitude=0.5,
                )
                for index, frequency in enumerate(channels_audio.FULL_BODY_ULTRASONIC_HZ)
            )
            if self.include_ultrasonic
            else (),
            duration_minutes=self.duration_minutes,
            sample_rate=44100,
            bit_depth=32,
            master_amplitude=0.85,
            ramp_in_seconds=10.0,
            ramp_out_seconds=15.0,
        )


def _duration_seconds(duration_minutes: float) -> float:
    """Return a legacy duration in seconds, at least one second."""
    return max(1.0, duration_minutes * 60.0)


def _blueprint_payload(
    generator: BlueprintGenerator,
    goal: str,
    duration_seconds: int,
    user_id: str,
    template_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return a generated session blueprint as a JSON-ready dict."""
    try:
        plan = generator.generate_blueprint(goal, duration_seconds, user_id, template_id, metadata)
    except InvalidDuration as exc:
        raise HTTPException(422, str(exc)) from exc
    return asdict(plan)


@router.post("/quick-generate")
def quick_generate(
    request: QuickGenerateRequest,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> dict[str, Any]:
    """Return a protocol blueprint for a goal in the legacy quick-generate shape."""
    duration_seconds = request.duration_seconds or int(
        round(_duration_seconds(request.duration_minutes))
    )
    blueprint = _blueprint_payload(
        suite,
        goal=request.goal,
        duration_seconds=duration_seconds,
        user_id=user_id,
        template_id=request.template_id or request.preset_name,
        metadata=request.metadata,
    )
    return {
        "generation_id": blueprint["blueprint_id"],
        "status": "generated",
        "blueprint": blueprint,
        "compatibility_mode": "protocolgen",
    }


@router.post("/generate-preset")
def generate_from_preset(
    request: PresetGenerateRequest,
    suite: BlueprintGenerator = Depends(_suite),
) -> dict[str, Any]:
    """Return a protocol blueprint for a preset in the legacy preset shape."""
    goal = request.goal or request.preset_name or "meditation"
    duration_seconds = int(round(_duration_seconds(request.duration_minutes)))
    blueprint = _blueprint_payload(
        suite,
        goal=goal,
        duration_seconds=duration_seconds,
        user_id=request.preset_name or "preset",
        template_id=request.preset_name,
        metadata={
            "carrier_frequency": request.carrier_frequency,
            "carrier_frequencies": request.carrier_frequencies,
            "binaural_beat_frequency": request.binaural_beat_frequency,
            "intensity": request.intensity,
            "audio_type": request.audio_type,
            "chaos_enabled": request.chaos_enabled,
            "attractor_type": request.attractor_type,
            "layers": request.layers,
        },
    )
    return {
        "generation_id": blueprint["blueprint_id"],
        "status": "generated",
        "blueprint": blueprint,
        "compatibility_mode": "protocolgen",
    }


def _queued(path: str, endpoint: Callable[..., RenderedStreamResponse]) -> None:
    """Register ``endpoint`` as a queued, accounted POST generator at ``path``."""
    router.add_api_route(path, endpoint, methods=["POST"], route_class_override=AudioResourceRoute)


def _multicarrier_bytes(req: MultiCarrierGenerateRequest) -> int:
    """Return the exact WAV size of a multi-carrier render."""
    return wav_content_length(req.frames(), 2, req.bit_depth)


@estimated_output_bytes(_multicarrier_bytes)
def generate_multicarrier(
    req: MultiCarrierGenerateRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream the stereo multi-carrier session WAV."""
    settings = req.settings()
    stream = carriers_audio.render_multi_carrier(settings)
    filename = f"multicarrier_{len(settings.carriers)}_carriers_{req.duration_minutes}min.wav"
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


_queued("/generate-multicarrier", generate_multicarrier)


LegacyMultichannelRequest = MultiChannelGenerateRequest | FullBodyGenerateRequest


def _archive_bytes(req: LegacyMultichannelRequest) -> int:
    """Return the exact ZIP size of a multichannel render."""
    return channels_audio.archive_length(req.settings())


def _archive_response(req: LegacyMultichannelRequest, filename: str) -> RenderedStreamResponse:
    """Return the render's ZIP, sealed block by block by a render worker."""
    archive = channels_audio.render_multichannel(req.settings())
    return RenderedStreamResponse(
        archive.iter_bytes(),
        media_type="application/zip",
        content_length=archive.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@estimated_output_bytes(_archive_bytes)
def generate_multichannel(
    req: MultiChannelGenerateRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream the multichannel ZIP of ear, body and ultrasonic WAVs."""
    return _archive_response(req, f"multichannel_{req.duration_minutes}min.zip")


_queued("/generate-multichannel", generate_multichannel)


@estimated_output_bytes(_archive_bytes)
def generate_full_body_multichannel(
    req: FullBodyGenerateRequest = Query(), user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream the full-body multichannel ZIP of the original layout."""
    return _archive_response(req, f"full_body_{req.duration_minutes}min.zip")


_queued("/generate-multichannel/full-body", generate_full_body_multichannel)
