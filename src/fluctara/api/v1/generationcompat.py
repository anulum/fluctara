# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generation Compatibility
"""Legacy CCW generation aliases on top of the current FLUCTARA stack."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.audio import (
    MixRequest,
    generate_mix,
)
from fluctara.api.v1.audio import (
    generate_multichannel as generate_audio_multichannel,
)
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.protocolgen import _suite
from fluctara.protocolgen.blueprints import BlueprintGenerator

router = APIRouter(tags=["generation-compat"])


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

    model_config = ConfigDict(extra="ignore")

    carrier_hz: float = Field(..., ge=20.0, le=1000.0)
    beat_hz: float = Field(..., ge=0.01, le=100.0)
    audio_type: str = Field("binaural")
    amplitude: float = Field(1.0, ge=0.1, le=1.0)
    enabled: bool = True
    duty_cycle: float = Field(0.5, ge=0.1, le=0.9)


class MultiCarrierGenerateRequest(BaseModel):
    """Carriers, duration, format and session shaping of a legacy multi-carrier render."""

    model_config = ConfigDict(extra="ignore")

    carriers: list[CarrierSpec] = Field(default_factory=list, min_length=1, max_length=8)
    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    sample_rate: int = Field(44100, ge=22050, le=96000)
    bit_depth: int = 32
    mixing_strategy: str = "golden"
    master_amplitude: float = Field(0.85, ge=0.1, le=0.95)
    habituation_prevention: bool = True
    drift_percent: float = Field(3.0, ge=0.0, le=10.0)
    use_session_phases: bool = True
    ramp_in_seconds: float = Field(10.0, ge=0.0, le=60.0)
    ramp_out_seconds: float = Field(15.0, ge=0.0, le=60.0)


class BodyChannelSpec(BaseModel):
    """One body-region channel of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore")

    metatron_node: str
    carrier_hz: float = Field(256.0, ge=20.0, le=2000.0)
    modulation_hz: float = Field(7.83, ge=0.01, le=100.0)
    amplitude: float = Field(0.8, ge=0.1, le=1.0)
    waveform: str = "sine"
    element: str | None = None
    scpn_layer: str | None = None
    enabled: bool = True


class UltrasonicChannelSpec(BaseModel):
    """One ultrasonic channel of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore")

    metatron_node: str
    ultrasonic_hz: float = Field(..., ge=20000.0, le=50000.0)
    modulation_hz: float = Field(40.0, ge=0.01, le=1000.0)
    amplitude: float = Field(0.5, ge=0.1, le=1.0)
    enabled: bool = True


def _duration_seconds(duration_minutes: float) -> float:
    return max(1.0, duration_minutes * 60.0)


def _legacy_mix_request(
    carriers: list[dict[str, Any]],
    duration_minutes: float,
    sample_rate: int,
    bit_depth: int,
    master_amplitude: float,
    ramp_seconds: float,
) -> MixRequest:
    return MixRequest.model_validate(
        {
            "carriers": carriers,
            "duration_s": _duration_seconds(duration_minutes),
            "sample_rate": sample_rate,
            "bit_depth": bit_depth,
            "master_amplitude": master_amplitude,
            "ramp_seconds": ramp_seconds,
        }
    )


def _blueprint_payload(
    generator: BlueprintGenerator,
    goal: str,
    duration_seconds: int,
    user_id: str,
    template_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    blueprint = generator.generate_blueprint(goal, duration_seconds, user_id, template_id, metadata)
    if is_dataclass(blueprint):
        return asdict(blueprint)
    return dict(blueprint)


def _carrier_dict(carrier_hz: float, beat_hz: float, amplitude: float) -> dict[str, Any]:
    return {
        "carrier_hz": carrier_hz,
        "beat_hz": beat_hz,
        "amplitude": amplitude,
        "phase_offset": 0.0,
    }


def _default_full_body_channels() -> list[BodyChannelSpec]:
    return [
        BodyChannelSpec(
            metatron_node="head_crown",
            carrier_hz=936.0,
            modulation_hz=10.0,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="core_torso",
            carrier_hz=256.0,
            modulation_hz=7.83,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="pelvis_root",
            carrier_hz=432.0,
            modulation_hz=7.83,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="upper_limb_proximal",
            carrier_hz=528.0,
            modulation_hz=8.0,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="upper_limb_distal",
            carrier_hz=639.0,
            modulation_hz=8.0,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="lower_limb_proximal",
            carrier_hz=741.0,
            modulation_hz=6.0,
            amplitude=0.8,
        ),
        BodyChannelSpec(
            metatron_node="lower_limb_distal",
            carrier_hz=852.0,
            modulation_hz=4.0,
            amplitude=0.8,
        ),
    ]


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


@router.post("/generate-multicarrier")
async def generate_multicarrier(request: MultiCarrierGenerateRequest) -> Any:
    """Render the legacy multi-carrier request through the audio mix route."""
    carriers = [
        _carrier_dict(spec.carrier_hz, spec.beat_hz, spec.amplitude)
        for spec in request.carriers
        if spec.enabled
    ]
    mix_request = _legacy_mix_request(
        carriers,
        request.duration_minutes,
        request.sample_rate,
        request.bit_depth,
        request.master_amplitude,
        request.ramp_in_seconds,
    )
    return await generate_mix(mix_request)


class MultiChannelGenerateRequest(BaseModel):
    """Ear, body and ultrasonic channels, duration and format of a legacy multichannel render."""

    model_config = ConfigDict(extra="ignore")

    ear_enabled: bool = True
    ear_carrier_hz: float = Field(400.0, ge=20.0, le=1000.0)
    ear_beat_hz: float = Field(10.0, ge=0.01, le=100.0)
    body_channels: list[BodyChannelSpec] = Field(default_factory=list)
    ultrasonic_channels: list[UltrasonicChannelSpec] = Field(default_factory=list)
    duration_minutes: float = Field(30.0, ge=1.0, le=360.0)
    sample_rate: int = Field(44100, ge=22050, le=96000)
    bit_depth: Literal[16, 24, 32] = 32
    master_amplitude: float = Field(0.85, ge=0.1, le=0.95)
    acupuncture_modulation: bool = True
    element_harmonics: bool = True
    scpn_layer_targeting: str | None = None
    ramp_in_seconds: float = Field(10.0, ge=0.0, le=60.0)
    ramp_out_seconds: float = Field(15.0, ge=0.0, le=60.0)


class FullBodyGenerateRequest(MultiChannelGenerateRequest):
    """A legacy multichannel render whose body channels default to the seven-region layout."""

    body_channels: list[BodyChannelSpec] = Field(default_factory=_default_full_body_channels)


def _legacy_multichannel_carriers(request: MultiChannelGenerateRequest) -> list[dict[str, Any]]:
    carriers: list[dict[str, Any]] = []
    if request.ear_enabled:
        carriers.append(
            _carrier_dict(request.ear_carrier_hz, request.ear_beat_hz, request.master_amplitude)
        )
    for body_spec in request.body_channels:
        if body_spec.enabled:
            carriers.append(
                _carrier_dict(body_spec.carrier_hz, body_spec.modulation_hz, body_spec.amplitude)
            )
    for ultra_spec in request.ultrasonic_channels:
        if ultra_spec.enabled:
            carriers.append(
                _carrier_dict(
                    ultra_spec.ultrasonic_hz, ultra_spec.modulation_hz, ultra_spec.amplitude
                )
            )
    return carriers


@router.post("/generate-multichannel")
async def generate_multichannel(request: MultiChannelGenerateRequest) -> Any:
    """Render the legacy multichannel request through the audio multichannel route."""
    mix_request = _legacy_mix_request(
        _legacy_multichannel_carriers(request),
        request.duration_minutes,
        request.sample_rate,
        request.bit_depth,
        request.master_amplitude,
        request.ramp_in_seconds,
    )
    return await generate_audio_multichannel(mix_request)


@router.post("/generate-multichannel/full-body")
async def generate_full_body_multichannel(
    request: FullBodyGenerateRequest | None = None,
) -> Any:
    """Render the legacy full-body multichannel request through the audio multichannel route."""
    if request is None:
        request = FullBodyGenerateRequest(
            ear_enabled=True,
            ear_carrier_hz=400.0,
            ear_beat_hz=10.0,
            body_channels=_default_full_body_channels(),
            ultrasonic_channels=[],
            duration_minutes=30.0,
            sample_rate=44100,
            bit_depth=32,
            master_amplitude=0.85,
            acupuncture_modulation=True,
            element_harmonics=True,
            scpn_layer_targeting=None,
            ramp_in_seconds=10.0,
            ramp_out_seconds=15.0,
        )
    mix_request = _legacy_mix_request(
        _legacy_multichannel_carriers(request),
        request.duration_minutes,
        request.sample_rate,
        request.bit_depth,
        request.master_amplitude,
        request.ramp_in_seconds,
    )
    return await generate_audio_multichannel(mix_request)
