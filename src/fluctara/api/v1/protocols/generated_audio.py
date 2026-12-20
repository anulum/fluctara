# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol audio generator routes
"""The four queued protocol audio generators: gamma, vagus, HRV breathing and tinnitus.

Each route requires an ``Idempotency-Key``, reserves one ``audio_generations`` unit through
the durable render queue and returns a 44.1 kHz WAV rendered block by block
(:mod:`fluctara.protocols.protocol_generator_audio`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    model_validator,
)

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.protocols.routing import family_router
from fluctara.audio.block_render import frame_count
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import CARRIER_MAX_HZ, CARRIER_MIN_HZ, DEFAULT_CARRIER_HZ
from fluctara.protocols.tinnitus_modes import NEUROMODULATION_REFUSAL, WITHDRAWN_TINNITUS_MODE

router = family_router()

#: Sample rate of every generated protocol render.
GENERATOR_SAMPLE_RATE = 44_100


#: Longest admitted generated render, matching the other queued audio generators.
MAX_GENERATE_SECONDS = 3600.0


class _GenerateRequest(BaseModel):
    """Duration shared by every generated protocol render."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    duration_s: float = Field(30.0, gt=0, le=MAX_GENERATE_SECONDS)


class GammaRequest(_GenerateRequest):
    """Parameters of a 40 Hz gamma render."""

    carrier_frequency: float = Field(250.0, ge=20.0, le=16000.0)
    modulation_depth: float = Field(0.8, ge=0.0, le=1.0)
    include_binaural: StrictBool = True


class VagusRequest(_GenerateRequest):
    """Parameters of a vagal stimulation render."""

    mode: Literal["ssp_inspired", "low_frequency", "anti_stress", "anti_inflammatory"] = (
        "ssp_inspired"
    )
    intensity: float = Field(0.7, gt=0.0, le=1.0)
    carrier_hz: int = Field(
        DEFAULT_CARRIER_HZ,
        ge=CARRIER_MIN_HZ,
        le=CARRIER_MAX_HZ,
        description="Audible carrier of the rhythm in whole hertz.",
    )
    delivery: Literal["amplitude_modulation", "binaural"] = Field(
        "amplitude_modulation",
        description="Rhythm as loudness modulation (mono) or as the L/R difference (stereo).",
    )


class HRVRequest(_GenerateRequest):
    """Parameters of a breathing-pacer render."""

    breathing_rate: float = Field(6.0, ge=3.0, le=12.0)


class TinnitusRequest(_GenerateRequest):
    """Parameters of a tinnitus sound render."""

    protocol: Literal["notched_music", "residual_inhibition", "masking", "neuromodulation"] = (
        "notched_music"
    )
    tinnitus_frequency: float = Field(4000.0, ge=250.0, le=16000.0)
    notch_width: float = Field(500.0, ge=50.0, le=2000.0)

    @model_validator(mode="after")
    def _notch_above_zero(self) -> TinnitusRequest:
        """Refuse the withdrawn neuromodulation mode and a notch reaching down to 0 Hz.

        The mode is refused with its reason; only notched noise has a notch.
        """
        if self.protocol == WITHDRAWN_TINNITUS_MODE:
            raise ValueError(NEUROMODULATION_REFUSAL)
        if self.protocol == "notched_music" and self.tinnitus_frequency - self.notch_width / 2 <= 0:
            raise ValueError("the notch tinnitus_frequency ± notch_width / 2 must stay above 0 Hz")
        return self


def _generated_wav_bytes(req: _GenerateRequest) -> int:
    """Return the exact WAV size of a generated render: 44 bytes plus 4 per frame.

    Every render is written as 16-bit stereo; mono sound fills both channels.
    """
    return 44 + frame_count(req.duration_s, GENERATOR_SAMPLE_RATE) * 4


def rendered_wav_response(
    stream: PcmWavStream, name: str, duration_s: float, *, carrier_hz: float | None = None
) -> RenderedStreamResponse:
    """Return a measured protocol render that a queue worker seals block by block.

    A tonal render names its ``carrier_hz``; the response then carries the carrier and its
    measured level (:func:`fluctara.audio.carrier_level.carrier_level_dbfs`) as
    ``X-Fluctara-Carrier-Hz`` and ``X-Fluctara-Carrier-Level-dBFS``, so a player can target a
    level above the listener's hearing threshold. A silent render reports ``silent``.
    """
    headers = {"Content-Disposition": f"attachment; filename=protocol_{name}_{duration_s}s.wav"}
    if carrier_hz is not None:
        from fluctara.audio.carrier_level import carrier_level_dbfs

        level = carrier_level_dbfs(stream)
        headers["X-Fluctara-Carrier-Hz"] = f"{carrier_hz:g}"
        headers["X-Fluctara-Carrier-Level-dBFS"] = "silent" if level is None else f"{level:.2f}"
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers=headers,
    )


@estimated_output_bytes(_generated_wav_bytes)
def generate_gamma(req: GammaRequest) -> RenderedStreamResponse:
    """Generate a 40 Hz gamma-entrainment WAV."""
    from fluctara.protocols.protocol_generator_audio import render_gamma

    stream = render_gamma(
        duration_seconds=req.duration_s,
        carrier_frequency=req.carrier_frequency,
        modulation_depth=req.modulation_depth,
        include_binaural=req.include_binaural,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return rendered_wav_response(stream, "gamma", req.duration_s, carrier_hz=req.carrier_frequency)


@estimated_output_bytes(_generated_wav_bytes)
def generate_vagus(req: VagusRequest) -> RenderedStreamResponse:
    """Generate a vagal stimulation WAV."""
    from fluctara.protocols.protocol_generator_audio import render_vagus

    stream = render_vagus(
        duration_seconds=req.duration_s,
        mode=req.mode,
        intensity=req.intensity,
        carrier_hz=req.carrier_hz,
        delivery=req.delivery,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    name = f"vagus_{req.mode}_{req.carrier_hz}hz_{req.delivery}"
    return rendered_wav_response(stream, name, req.duration_s, carrier_hz=req.carrier_hz)


@estimated_output_bytes(_generated_wav_bytes)
def generate_hrv(req: HRVRequest) -> RenderedStreamResponse:
    """Generate a breathing-pacer WAV for HRV coherence training."""
    from fluctara.protocols.protocol_generator_audio import render_hrv_guide

    stream = render_hrv_guide(
        duration_seconds=req.duration_s,
        breathing_rate=req.breathing_rate,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return rendered_wav_response(stream, "hrv", req.duration_s)


@estimated_output_bytes(_generated_wav_bytes)
def generate_tinnitus(req: TinnitusRequest) -> RenderedStreamResponse:
    """Generate a tinnitus sound WAV."""
    from fluctara.protocols.protocol_generator_audio import render_tinnitus

    stream = render_tinnitus(
        duration_seconds=req.duration_s,
        protocol=req.protocol,
        tinnitus_frequency=req.tinnitus_frequency,
        notch_width=req.notch_width,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return rendered_wav_response(stream, f"tinnitus_{req.protocol}", req.duration_s)


for _path, _endpoint, _summary in (
    ("/gamma/generate", generate_gamma, "Generate a 40 Hz gamma protocol"),
    ("/vagus/generate", generate_vagus, "Generate a vagus-nerve protocol"),
    ("/hrv/generate", generate_hrv, "Generate an HRV-coherence protocol"),
    ("/tinnitus/generate", generate_tinnitus, "Generate a tinnitus protocol"),
):
    router.add_api_route(
        _path,
        _endpoint,
        methods=["POST"],
        summary=_summary,
        route_class_override=AudioResourceRoute,
    )
