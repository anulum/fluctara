# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio
"""FastAPI routes for audio generation and governed asset packages.

Direct generators return WAV, and the multichannel generator a stored ZIP of WAV stems;
all of them except the generative model are rendered block by block in bounded memory.
Environmental and library builds return deterministic ZIP archives with hash-bound evidence.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.audio_resources import router as resource_router
from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.block_render import frame_count
from fluctara.audio.pcm_stream import PcmWavStream, fits_wav, wav_content_length
from fluctara.refusals import refusal_detail

logger = logging.getLogger(__name__)

#: Caller text when the audio engine cannot serve a request; the engine's own message,
#: which can carry native runtime text, goes to the server log only.
ENGINE_UNAVAILABLE = (
    "The audio engine cannot render this request right now. Please try again later."
)

router = APIRouter(prefix="/api/v1/audio", tags=["audio"], route_class=AudioResourceRoute)
router.include_router(resource_router)
UserId = Annotated[str, Depends(get_current_user_id)]
#: The attractors both the compiled engine and the NumPy floor integrate, by their exact names.
AttractorName = Literal[
    "lorenz", "rossler", "chen", "sprott", "chua", "halvorsen", "thomas", "aizawa"
]
#: Largest seed of the noise generators, whose compiled form keeps it in 64 bits.
MAX_NOISE_SEED = 18446744073709551615


#: The highest oscillator tone a request may ask for: the upper edge of human hearing, inclusive
#: (since 2026-12-01).
MAX_AUDIBLE_HZ = 20000.0
#: The oscillator tone must stay strictly below this fraction of the sample rate: below Nyquist,
#: with room left for the reconstruction filter (since 2026-12-01; it was Nyquist for a mix only).
MAX_TONE_FRACTION_OF_RATE = 0.45
#: The largest magnitude of a chaos start coordinate. Every attractor offered here stays well
#: inside it; a larger start only spends the render escaping toward the attractor or diverging.
MAX_CHAOS_START = 100.0


def _refuse_inaudible_or_aliased(highest_hz: float, sample_rate: int, what: str) -> None:
    """Refuse an oscillator tone above 20 kHz, or at or above 0.45 times the sample rate.

    A binaural or monaural render's right-ear tone is ``carrier_hz + beat_hz``, so a 20 kHz
    carrier with a 100 Hz beat reached 20.1 kHz; and at 8 kHz a 20 kHz carrier aliased.

    This bounds the oscillator tones a request asks for, not every component of the rendered
    output: an isochronic pulse adds sidebands around its carrier (at ``carrier_hz`` plus or
    minus multiples of the pulse rate), and a generative render's model output is not shaped
    by ``carrier_hz`` or ``beat_hz``.
    """
    if highest_hz > MAX_AUDIBLE_HZ:
        raise ValueError(
            f"{what} reaches {highest_hz:g} Hz, above the {MAX_AUDIBLE_HZ:g} Hz upper edge "
            "of hearing"
        )
    limit = MAX_TONE_FRACTION_OF_RATE * sample_rate
    if highest_hz >= limit:
        raise ValueError(
            f"{what} reaches {highest_hz:g} Hz, not below {limit:g} Hz, which is 0.45 times "
            f"the {sample_rate} Hz sample rate"
        )


def _refuse_oversized_wav(duration_s: float, sample_rate: int, bit_depth: int) -> None:
    """Refuse a stereo render whose data the 4 GiB RIFF size field cannot describe."""
    if not fits_wav(frame_count(duration_s, sample_rate), 2, bit_depth):
        raise ValueError(
            f"{duration_s:g} s at {sample_rate} Hz and {bit_depth} bits exceeds the 4 GiB "
            "size limit of a WAV file"
        )


class BinauralRequest(BaseModel):
    """Carrier, beat, level, phase offset and output format of a binaural beat."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> BinauralRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(
            self.carrier_hz + self.beat_hz, self.sample_rate, "the right-ear tone"
        )
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class MonauralRequest(BaseModel):
    """Carrier, beat, level, phase offset and output format of a monaural beat."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(200.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> MonauralRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(
            self.carrier_hz + self.beat_hz, self.sample_rate, "the upper tone"
        )
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class IsochronicRequest(BaseModel):
    """Carrier, pulse rate, level, duty cycle, edge length and format of an isochronic tone."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    edge_ms: float | None = Field(
        None,
        ge=0.0,
        le=100.0,
        description=(
            "Optional raised-cosine edge duration in milliseconds (0–100 ms), scaled by "
            "sample_rate. Overrides edge_samples when supplied."
        ),
    )
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> IsochronicRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(self.carrier_hz, self.sample_rate, "the carrier")
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class NoiseRequest(BaseModel):
    """Colour, level, seed and output format of a noise bed."""

    color: Literal["white", "pink", "brown", "blue", "violet"] = "pink"
    amplitude: float = Field(0.3, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    seed: int = Field(42, ge=0, le=MAX_NOISE_SEED)

    @model_validator(mode="after")
    def wav_fits(self) -> NoiseRequest:
        """Refuse a render longer than a WAV file can hold."""
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class ChaosRequest(BaseModel):
    """Attractor, integration step, optional start state and output format of a chaos modulation.

    Since 2026-12-01 a non-finite value is refused, and each start coordinate is at most
    :data:`MAX_CHAOS_START` in magnitude.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    attractor_type: AttractorName = "lorenz"
    dt: float = Field(0.01, ge=0.0001, le=1.0)
    initial_state: (
        tuple[
            Annotated[float, Field(ge=-MAX_CHAOS_START, le=MAX_CHAOS_START)],
            Annotated[float, Field(ge=-MAX_CHAOS_START, le=MAX_CHAOS_START)],
            Annotated[float, Field(ge=-MAX_CHAOS_START, le=MAX_CHAOS_START)],
        ]
        | None
    ) = None
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> ChaosRequest:
        """Refuse a render longer than a WAV file can hold."""
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class BinauralChaosRequest(BaseModel):
    """A binaural beat with the attractor and depth of its chaotic level modulation."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    chaos_type: AttractorName = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> BinauralChaosRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(
            self.carrier_hz + self.beat_hz, self.sample_rate, "the right-ear tone"
        )
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class GenerativeRequest(BaseModel):
    """Conditioning inputs and output format of a render by the server-configured model."""

    # The ONNX model is resolved server-side from FLUCTARA_GENERATIVE_MODEL_PATH —
    # never taken from the request — so a client cannot make the server load an
    # arbitrary file. Extra fields (e.g. a client-supplied model_path) are rejected.
    model_config = ConfigDict(extra="forbid")
    latent_dim: int = Field(128, ge=1, le=4096)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> GenerativeRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(
            self.carrier_hz + self.beat_hz, self.sample_rate, "the upper tone"
        )
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


class IsochronicChaosRequest(BaseModel):
    """An isochronic tone with the attractor and depth of its chaotic level modulation."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    edge_ms: float | None = Field(
        None,
        ge=0.0,
        le=100.0,
        description=(
            "Optional raised-cosine edge duration in milliseconds (0–100 ms), scaled by "
            "sample_rate. Overrides edge_samples when supplied."
        ),
    )
    chaos_type: AttractorName = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def wav_fits(self) -> IsochronicChaosRequest:
        """Refuse an inaudible or aliasing tone, and a render longer than a WAV file can hold."""
        _refuse_inaudible_or_aliased(self.carrier_hz, self.sample_rate, "the carrier")
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self


#: Most carriers one mix or multichannel render may combine (owner decision 2026-09-14).
MAX_MIX_CARRIERS = 32


class BinauralMixCarrier(BaseModel):
    """A binaural carrier of a mix: left ear at ``carrier_hz``, right ear ``beat_hz`` higher."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    type: Literal["binaural"]
    carrier_hz: float = Field(ge=20.0, le=20000.0)
    beat_hz: float = Field(ge=0.0, le=100.0)
    amplitude: float = Field(ge=0.0, le=1.0)
    phase_offset: float = Field(
        0.0,
        ge=-6.283185307179586,
        le=6.283185307179586,
        description=(
            "Accepted for compatibility and not used: the mixer starts each carrier at its "
            "golden-angle phase."
        ),
    )


class IsochronicMixCarrier(BaseModel):
    """An isochronic carrier of a mix: ``carrier_hz`` pulsed at ``beat_hz``."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    type: Literal["isochronic"]
    carrier_hz: float = Field(ge=20.0, le=20000.0)
    beat_hz: float = Field(ge=0.1, le=100.0, description="Pulse rate in Hz.")
    amplitude: float = Field(ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    edge_ms: float | None = Field(
        None,
        ge=0.0,
        le=100.0,
        description=(
            "Optional raised-cosine edge duration in milliseconds (0–100 ms), scaled by "
            "sample_rate. Overrides edge_samples when supplied."
        ),
    )


MixCarrier = Annotated[BinauralMixCarrier | IsochronicMixCarrier, Field(discriminator="type")]


class MixRequest(BaseModel):
    """Carriers and output format of a stereo mix or a multichannel stem archive."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    carriers: list[MixCarrier] = Field(default_factory=list, max_length=MAX_MIX_CARRIERS)
    master_amplitude: float = Field(0.85, ge=0.0, le=1.0)
    ramp_seconds: float = Field(2.0, ge=0.0, le=30.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    normalisation_mode: Literal["rms", "peak_safe"] = Field(
        "rms",
        description=(
            "Carrier gain normalisation mode: 'rms' (legacy 1/sqrt(N) default; can exceed "
            "full scale for coherent multi-carrier sums) or 'peak_safe' (worst-case L1 scaling "
            "guaranteeing |sample| <= master_amplitude)."
        ),
    )

    @model_validator(mode="after")
    def carriers_below_nyquist(self) -> MixRequest:
        """Refuse an inaudible or aliasing carrier, and a render longer than a WAV stem can hold."""
        for index, carrier in enumerate(self.carriers):
            highest = carrier.carrier_hz + (
                carrier.beat_hz if isinstance(carrier, BinauralMixCarrier) else 0.0
            )
            _refuse_inaudible_or_aliased(highest, self.sample_rate, f"carrier {index}")
        _refuse_oversized_wav(self.duration_s, self.sample_rate, self.bit_depth)
        return self

    def carrier_dicts(self) -> list[dict[str, Any]]:
        """Return the carriers as the dicts the synthesizer's mixer reads."""
        from fluctara.audio.carrier_mix import edge_samples_from_ms

        result: list[dict[str, Any]] = []
        for carrier in self.carriers:
            d = carrier.model_dump()
            if isinstance(carrier, IsochronicMixCarrier):
                if carrier.edge_ms is not None:
                    d["edge_samples"] = edge_samples_from_ms(carrier.edge_ms, self.sample_rate)
                d.pop("edge_ms", None)
            result.append(d)
        return result


SoundscapeLibrarySourceId = Literal[
    "procedural-gentle-rain",
    "procedural-gentle-forest",
    "procedural-gentle-stream",
    "procedural-gentle-ocean",
    "procedural-gentle-wind",
    "procedural-gentle-fire",
    "procedural-gentle-night",
]


class EnvironmentalMixRequest(BaseModel):
    """Bounded production request for a separable stereo environmental mix."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    protocol_type: Literal["binaural", "isochronic"] = "binaural"
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    modulation_hz: float = Field(10.0, ge=0.1, le=100.0)
    carrier_amplitude: float = Field(0.25, gt=0.0, le=0.8)
    phase_offset: float = Field(0.0, ge=-6.283185307179586, le=6.283185307179586)
    duty_cycle: float = Field(0.5, gt=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    soundscape_kind: Literal["rain", "forest", "stream", "ocean", "wind", "fire", "night"] = "rain"
    soundscape_source_id: SoundscapeLibrarySourceId | None = None
    seed: int = Field(42, ge=0, le=18446744073709551615)
    bed_gain_db: float = Field(-30.0, ge=-120.0, le=0.0)
    true_peak_ceiling_dbtp: float = Field(-1.0, ge=-60.0, le=0.0)
    min_spectral_margin_db: float = Field(6.0, ge=-60.0, le=120.0)
    min_temporal_margin_db: float = Field(6.0, ge=-60.0, le=120.0)
    spectral_half_width_hz: float = Field(1.0, ge=0.0, le=100.0)
    duration_s: float = Field(5.0, ge=0.1, le=30.0)
    sample_rate: int = Field(48000, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 24

    @model_validator(mode="after")
    def validate_render_budget(self) -> EnvironmentalMixRequest:
        """Validate that a requested render stays within duration and sample-count budgets."""
        frames = int(self.duration_s * self.sample_rate)
        if frames * 2 > 2_000_000:
            raise ValueError("stereo render exceeds the 2,000,000-sample request budget")
        if self.carrier_hz + self.modulation_hz >= self.sample_rate / 2:
            raise ValueError("carrier plus modulation must remain below Nyquist")
        return self


class SoundscapeLibraryBuildRequest(BaseModel):
    """Bounded export request for one exact procedural source version."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    source_id: str = Field(
        "procedural-gentle-rain",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    source_version: str = Field(
        "1.0.0",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    sample_rate_hz: int = Field(48_000, ge=8_000, le=192_000)
    start_frame: int = Field(0, ge=0)
    duration_seconds: float = Field(1.0, gt=0.0, le=30.0)
    purpose: Literal["standalone_asset", "programme_mix"] = "standalone_asset"
    environmental_mix_receipt: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_package_budget(self) -> SoundscapeLibraryBuildRequest:
        """Reject allocation and receipt-parser abuse before native execution."""
        frame_count = int(self.duration_seconds * self.sample_rate_hz)
        if frame_count <= 0 or frame_count > 2_000_000:
            raise ValueError("soundscape package exceeds the 2,000,000-sample budget")
        if (
            self.environmental_mix_receipt is not None
            and len(
                json.dumps(
                    self.environmental_mix_receipt,
                    allow_nan=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ).encode("utf-8")
            )
            > 65_536
        ):
            raise ValueError("environmental mix receipt exceeds 65,536 bytes")
        if self.purpose == "programme_mix" and self.environmental_mix_receipt is None:
            raise ValueError("programme_mix requires an environmental mix receipt")
        if self.purpose == "standalone_asset" and self.environmental_mix_receipt is not None:
            raise ValueError("standalone_asset must not attach an environmental mix receipt")
        return self


def _lazy_engine(sample_rate: int) -> Any:
    """Lazy import to avoid startup crash when Rust module is not built."""
    try:
        from fluctara.audio.synthesizer import AudioSynthesizer

        return AudioSynthesizer(sample_rate)
    except RuntimeError as e:
        raise _rust_unavailable(e) from e


#: Engine refusals authored in the engine itself, which a caller may read as written.
_AUTHORED_ENGINE_REFUSALS = frozenset(
    {
        "Generative model is unavailable",
        "Generative input values must be finite",
        "Generative output is missing",
        "Generative output contains no valid audio",
        "Generative model output does not match the requested duration",
    }
)


def _rust_unavailable(exc: RuntimeError) -> HTTPException:
    """Report an engine that cannot serve the request as a caller-safe 503.

    An authored engine refusal in :data:`_AUTHORED_ENGINE_REFUSALS` is returned as
    written. Any other engine message can carry native runtime text (model runtime
    errors, tensor shapes, file names) or operator diagnostics; it is logged and the
    caller gets :data:`ENGINE_UNAVAILABLE`.

    Parameters
    ----------
    exc : RuntimeError
        The engine failure.

    Returns
    -------
    HTTPException
        A 503 with the authored refusal or :data:`ENGINE_UNAVAILABLE`.
    """
    for refusal in _AUTHORED_ENGINE_REFUSALS:
        if exc.args == (refusal,):
            return HTTPException(status_code=503, detail=refusal)
    logger.warning("audio engine unavailable: %s", exc)
    return HTTPException(status_code=503, detail=ENGINE_UNAVAILABLE)


WavRequest = (
    BinauralRequest
    | MonauralRequest
    | IsochronicRequest
    | NoiseRequest
    | ChaosRequest
    | BinauralChaosRequest
    | IsochronicChaosRequest
    | MixRequest
)


def _wav_bytes(req: WavRequest) -> int:
    """Return the exact size of a generator's stereo WAV."""
    return wav_content_length(frame_count(req.duration_s, req.sample_rate), 2, req.bit_depth)


def _multichannel_bytes(req: MixRequest) -> int:
    """Return the exact size of the multichannel stem archive."""
    from fluctara.audio.generator_streams import multichannel_archive_bytes
    from fluctara.audio.lut_mixer import mixer_carriers

    return multichannel_archive_bytes(
        mixer_carriers(req.carrier_dicts()),
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )


def _wav_stream(stream: PcmWavStream) -> RenderedStreamResponse:
    """Return a measured WAV that a render worker seals block by block."""
    return RenderedStreamResponse(
        stream.iter_bytes(), media_type="audio/wav", content_length=stream.content_length
    )


@router.get("/generators")
def list_generator_schemas(user_id: UserId) -> dict[str, Any]:
    """Read Studio request schemas for the authenticated caller.

    Parameters
    ----------
    user_id : UserId
        Verified account supplied by the authentication dependency.

    Returns
    -------
    dict[str, Any]
        Versioned request constraints; no rendering or allowance is consumed.
    """
    from fluctara.api.v1.audio_catalogue import generator_catalogue

    return generator_catalogue()


@router.post("/binaural", summary="Generate a binaural beat")
@estimated_output_bytes(_wav_bytes)
async def generate_binaural(req: BinauralRequest) -> RenderedStreamResponse:
    """Render a binaural beat as a stereo WAV.

    Each ear gets a pure carrier, the right one ``beat_hz`` higher, so the beat is
    perceived in the brainstem (needs headphones).
    """
    from fluctara.audio.generator_streams import binaural_stream

    return _wav_stream(
        binaural_stream(
            carrier_hz=req.carrier_hz,
            beat_hz=req.beat_hz,
            amplitude=req.amplitude,
            phase_offset=req.phase_offset,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    )


@router.post("/monaural", summary="Generate a monaural beat")
@estimated_output_bytes(_wav_bytes)
async def generate_monaural(req: MonauralRequest) -> RenderedStreamResponse:
    """Render a monaural beat as a WAV.

    Both carriers are summed into one channel, so the beat envelope is physically
    present and audible without headphones.
    """
    from fluctara.audio.generator_streams import monaural_stream

    return _wav_stream(
        monaural_stream(
            carrier_hz=req.carrier_hz,
            beat_hz=req.beat_hz,
            amplitude=req.amplitude,
            phase_offset=req.phase_offset,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    )


@router.post("/isochronic", summary="Generate an isochronic tone")
@estimated_output_bytes(_wav_bytes)
async def generate_isochronic(req: IsochronicRequest) -> RenderedStreamResponse:
    """Render an isochronic tone as a WAV.

    A single carrier is pulsed on and off at ``pulse_hz`` with raised-cosine edges
    (no headphones required).
    """
    from fluctara.audio.generator_streams import isochronic_stream

    return _wav_stream(
        isochronic_stream(
            carrier_hz=req.carrier_hz,
            pulse_hz=req.pulse_hz,
            amplitude=req.amplitude,
            duty_cycle=req.duty_cycle,
            edge_samples=req.edge_samples,
            edge_ms=req.edge_ms,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    )


@router.post("/noise", summary="Generate shaped noise")
@estimated_output_bytes(_wav_bytes)
async def generate_noise(req: NoiseRequest) -> RenderedStreamResponse:
    """Render a coloured-noise bed as a WAV (white, pink, brown, blue or violet)."""
    from fluctara.audio.generator_streams import noise_stream

    return _wav_stream(
        noise_stream(
            color=req.color,
            amplitude=req.amplitude,
            seed=req.seed,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    )


@router.post("/mix", summary="Mix carriers into one stereo track")
@estimated_output_bytes(_wav_bytes)
async def generate_mix(req: MixRequest) -> RenderedStreamResponse:
    """Sum up to 32 carriers into one stereo WAV.

    Carriers are balanced for equal loudness, start at golden-angle phases and fade
    in and out over ``ramp_seconds``.
    """
    from fluctara.audio.generator_streams import mix_stream

    return _wav_stream(
        mix_stream(
            req.carrier_dicts(),
            master_amplitude=req.master_amplitude,
            ramp_seconds=req.ramp_seconds,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
            normalisation_mode=req.normalisation_mode,
        )
    )


@router.post(
    "/environmental-mix",
    summary="Render a carrier-preserving environmental mix and component receipt",
)
def generate_environmental_mix(req: EnvironmentalMixRequest) -> Response:
    """Return carrier, environmental, and composite WAV stems plus JSON receipt.

    A passing receipt is objective signal-preservation evidence only. It is not
    evidence of audibility, unchanged biological impact, hardware fidelity, or
    therapeutic efficacy.
    """
    from fluctara.audio.synthesizer import (
        BinauralParams,
        EnvironmentalMixParams,
        EnvironmentalProbeParams,
        EnvironmentalSourceParams,
        IsochronicParams,
        stereo_to_wav_bytes,
    )

    engine = _lazy_engine(req.sample_rate)
    source_kind = req.soundscape_kind
    source_id = f"procedural-{source_kind}"
    source_seed = req.seed
    if req.soundscape_source_id is not None:
        from fluctara.audio.soundscape_library import (
            ACTIVE_SOURCE_VERSION,
            get_soundscape_source,
        )

        library_source = get_soundscape_source(
            req.soundscape_source_id,
            ACTIVE_SOURCE_VERSION,
        )
        source_kind = library_source["kind"]
        source_id = library_source["source_id"]
        source_seed = library_source["seed"]
    if req.protocol_type == "binaural":
        left, right = engine.binaural(
            BinauralParams(
                carrier_hz=req.carrier_hz,
                beat_hz=req.modulation_hz,
                amplitude=req.carrier_amplitude,
                phase_offset=req.phase_offset,
            ),
            req.duration_s,
        )
        probe = EnvironmentalProbeParams(
            probe_id="api-binaural-carrier",
            kind="binaural",
            channels=[0, 1],
            carrier_hz=req.carrier_hz,
            secondary_carrier_hz=req.carrier_hz + req.modulation_hz,
            spectral_half_width_hz=req.spectral_half_width_hz,
            min_spectral_margin_db=req.min_spectral_margin_db,
        )
    else:
        mono = engine.isochronic(
            IsochronicParams(
                carrier_hz=req.carrier_hz,
                pulse_hz=req.modulation_hz,
                amplitude=req.carrier_amplitude,
                duty_cycle=req.duty_cycle,
                edge_samples=req.edge_samples,
            ),
            req.duration_s,
        )
        left = right = mono
        probe = EnvironmentalProbeParams(
            probe_id="api-isochronic-carrier",
            kind="isochronic",
            channels=[0, 1],
            carrier_hz=req.carrier_hz,
            modulation_hz=req.modulation_hz,
            spectral_half_width_hz=req.spectral_half_width_hz,
            min_spectral_margin_db=req.min_spectral_margin_db,
            min_temporal_margin_db=req.min_temporal_margin_db,
        )

    params = EnvironmentalMixParams(
        source=EnvironmentalSourceParams(
            kind=source_kind,
            source_id=source_id,
            source_version="fluctara-procedural-environment-v1",
            seed=source_seed,
        ),
        channel_map=["left_ear", "right_ear"],
        bed_routes=[
            {"source_channel": 0, "output_channel": 0, "gain_db": 0.0},
            {"source_channel": 0, "output_channel": 1, "gain_db": 0.0},
        ],
        probes=[probe],
        bed_gain_db=req.bed_gain_db,
        true_peak_ceiling_dbtp=req.true_peak_ceiling_dbtp,
    )
    try:
        composite, environmental, receipt = engine.environmental_mix([left, right], params)
    except ValueError as exc:
        # The native binding also raises ValueError for decoder failures.
        for reason in ("probe_band_exceeds_nyquist", "secondary_probe_band_exceeds_nyquist"):
            refusal = f"{reason}:{probe.probe_id}"
            if exc.args == (refusal,):
                raise HTTPException(422, refusal) from None
        # Invariant: the request model bounds every other value as tightly as the mixer does.
        raise HTTPException(  # pragma: no cover - the model refuses these values first
            status_code=422, detail=refusal_detail(exc, "Invalid environmental mix parameters")
        ) from exc
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    if not receipt.get("passed") or len(composite) != 2:
        raise HTTPException(status_code=422, detail={"environmental_mix_receipt": receipt})

    carrier_wav = stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth)
    environmental_wav = stereo_to_wav_bytes(
        environmental[0], environmental[1], req.sample_rate, req.bit_depth
    )
    composite_wav = stereo_to_wav_bytes(composite[0], composite[1], req.sample_rate, req.bit_depth)
    receipt_bytes = json.dumps(
        receipt, allow_nan=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, payload in (
            ("carrier.wav", carrier_wav),
            ("environmental.wav", environmental_wav),
            ("composite.wav", composite_wav),
            ("environmental_mix_receipt.json", receipt_bytes),
        ):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, payload)
    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=environmental-mix.zip",
            "X-Fluctara-Environmental-Receipt-SHA256": str(receipt["receipt_sha256"]),
        },
    )


@router.get(
    "/soundscape-library",
    summary="List governed procedural soundscape source versions",
)
def list_soundscape_library(
    user_id: UserId,
    include_withdrawn: bool = False,
    include_extended: bool = False,
) -> dict[str, Any]:
    """Return truthful procedural metadata; no field-recording claims are inferred."""
    del user_id
    from fluctara.audio.soundscape_library import (
        SOUNDSCAPE_LIBRARY_SCHEMA,
        SOUNDSCAPE_LIBRARY_VERSION,
        list_soundscape_sources,
    )

    return {
        "schema_version": SOUNDSCAPE_LIBRARY_SCHEMA,
        "library_version": SOUNDSCAPE_LIBRARY_VERSION,
        "sources": list_soundscape_sources(
            include_withdrawn=include_withdrawn,
            include_extended=include_extended,
        ),
    }


@router.get(
    "/soundscape-library/{source_id}/versions/{source_version}",
    summary="Get one exact soundscape source version",
)
def get_soundscape_library_version(
    source_id: str,
    source_version: str,
    user_id: UserId,
) -> dict[str, Any]:
    """Resolve an exact version without following supersession silently."""
    del user_id
    from fluctara.audio.soundscape_library import (
        SoundscapeSourceNotFoundError,
        get_soundscape_source,
    )

    try:
        return get_soundscape_source(source_id, source_version)
    except SoundscapeSourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Invalid soundscape request")
        ) from None


@router.post(
    "/soundscape-library/build",
    summary="Build and export a quality-gated procedural soundscape package",
)
def build_soundscape_library_package(
    req: SoundscapeLibraryBuildRequest,
    user_id: UserId,
) -> Response:
    """Return deterministic WAV variants and a hash-bound source passport."""
    del user_id
    from fluctara.audio.quality import AudioQualityViolation
    from fluctara.audio.soundscape_library import (
        SoundscapePackageRequest,
        SoundscapeSourceNotFoundError,
        build_soundscape_package,
    )

    frame_count = int(req.duration_seconds * req.sample_rate_hz)
    try:
        package = build_soundscape_package(
            SoundscapePackageRequest(
                source_id=req.source_id,
                source_version=req.source_version,
                sample_rate_hz=req.sample_rate_hz,
                start_frame=req.start_frame,
                frame_count=frame_count,
                purpose=req.purpose,
            ),
            environmental_mix_receipt=req.environmental_mix_receipt,
        )
    except SoundscapeSourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except AudioQualityViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Invalid soundscape request")
        ) from None
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from None
    return Response(
        content=package.archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename={req.source_id}-{req.source_version}.zip"
            ),
            "X-Fluctara-Soundscape-Passport-SHA256": str(package.passport["passport_sha256"]),
            "X-Fluctara-Soundscape-Package-SHA256": package.archive_sha256,
        },
    )


@router.post("/chaos", summary="Generate a strange-attractor modulation")
@estimated_output_bytes(_wav_bytes)
async def generate_chaos(req: ChaosRequest) -> RenderedStreamResponse:
    """Render the modulation signal of a chaotic attractor as a WAV.

    The attractor (Lorenz, Rössler, Chen, …) is the driver of the chaos-modulated beats.
    A step at which the attractor diverges is refused with 422.
    """
    from fluctara.audio.chaos import ChaosDivergence
    from fluctara.audio.generator_streams import chaos_stream

    try:
        stream = chaos_stream(
            attractor_type=req.attractor_type,
            dt=req.dt,
            initial_state=req.initial_state,
            duration_s=req.duration_s,
            sample_rate=req.sample_rate,
            bit_depth=req.bit_depth,
        )
    except ChaosDivergence as exc:
        raise HTTPException(422, str(exc)) from exc
    # Invariant: only an unknown attractor name raises a plain ValueError here, and the
    # request model accepts exactly the names the integrator knows.
    except ValueError:  # pragma: no cover - the model admits known names only
        raise HTTPException(422, "Invalid attractor parameters") from None
    return _wav_stream(stream)


@router.post("/binaural/chaos", summary="Generate a chaos-modulated binaural beat")
@estimated_output_bytes(_wav_bytes)
async def generate_binaural_chaos(req: BinauralChaosRequest) -> RenderedStreamResponse:
    """Render a binaural beat whose level follows a chaotic attractor.

    ``chaos_intensity`` sets the modulation depth.
    """
    from fluctara.audio.generator_streams import binaural_chaos_stream

    stream = binaural_chaos_stream(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
        chaos_type=req.chaos_type,
        chaos_intensity=req.chaos_intensity,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )
    return _wav_stream(stream)


@router.post("/isochronic/chaos", summary="Generate a chaos-modulated isochronic tone")
@estimated_output_bytes(_wav_bytes)
async def generate_isochronic_chaos(req: IsochronicChaosRequest) -> RenderedStreamResponse:
    """Render an isochronic tone whose level follows a chaotic attractor."""
    from fluctara.audio.generator_streams import isochronic_chaos_stream

    stream = isochronic_chaos_stream(
        carrier_hz=req.carrier_hz,
        pulse_hz=req.pulse_hz,
        amplitude=req.amplitude,
        duty_cycle=req.duty_cycle,
        edge_samples=req.edge_samples,
        edge_ms=req.edge_ms,
        chaos_type=req.chaos_type,
        chaos_intensity=req.chaos_intensity,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )
    return _wav_stream(stream)


@router.post("/multichannel", summary="Generate per-carrier stems as a WAV zip")
@estimated_output_bytes(_multichannel_bytes)
async def generate_multichannel(req: MixRequest) -> RenderedStreamResponse:
    """Render each of up to 32 carriers to its own WAV stems in a stored ZIP archive.

    Stems are named and ordered by carrier, for independent panning and mixing in a DAW;
    the archive has fixed timestamps, so the same request gives the same file.
    """
    from fluctara.audio.generator_streams import multichannel_archive
    from fluctara.audio.lut_mixer import mixer_carriers

    archive = multichannel_archive(
        mixer_carriers(req.carrier_dicts()),
        master_amplitude=req.master_amplitude,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )
    return RenderedStreamResponse(
        archive.iter_bytes(),
        media_type="application/zip",
        content_length=archive.content_length,
        headers={"Content-Disposition": "attachment; filename=multichannel.zip"},
    )


@router.post("/generative", summary="Generate an AI soundscape")
async def generate_ai_soundscape(req: GenerativeRequest) -> Response:
    """Render one block from the server-configured ONNX model.

    The model file and its expected SHA-256 digest are resolved server-side from
    ``FLUCTARA_GENERATIVE_MODEL_PATH`` and ``FLUCTARA_GENERATIVE_MODEL_SHA256``,
    never from the request. The latent passed to the model is currently zero for
    every request, so ``carrier_hz`` and ``beat_hz`` do not condition the output.
    Missing models, absent or mismatched digests, unavailable engines, invalid
    model output and output of another duration report 503 without fabricated audio.
    """
    from fluctara import config
    from fluctara.audio.synthesizer import GenerativeParams, mono_to_wav_bytes

    model_path = config.generative_model_path()
    if not model_path:
        raise HTTPException(503, "Generative model is not configured")

    expected_sha256 = config.generative_model_sha256() or ""
    engine = _lazy_engine(req.sample_rate)
    params = GenerativeParams(
        model_path=model_path,
        latent_dim=req.latent_dim,
        expected_sha256=expected_sha256,
    )
    try:
        mono = engine.ai_soundscape(params, req.carrier_hz, req.beat_hz, req.duration_s)
    except RuntimeError as exc:
        if exc.args == ("Generative model is unavailable",):
            if not expected_sha256:
                logger.error(
                    "Generative model at %s unusable: FLUCTARA_GENERATIVE_MODEL_SHA256 is not set",
                    model_path,
                )
            else:
                logger.error(
                    "Generative model at %s unusable (check FLUCTARA_GENERATIVE_MODEL_PATH and "
                    "FLUCTARA_GENERATIVE_MODEL_SHA256): %s",
                    model_path,
                    exc,
                )
        raise _rust_unavailable(exc) from exc
    return Response(
        content=mono_to_wav_bytes(mono, req.sample_rate, req.bit_depth), media_type="audio/wav"
    )
