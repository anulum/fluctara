# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio
"""FastAPI routes for audio generation and governed asset packages.

Direct generators return WAV. Environmental and library builds return
deterministic ZIP archives with hash-bound evidence.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_resources import router as resource_router
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/audio", tags=["audio"], route_class=AudioResourceRoute)
router.include_router(resource_router)
UserId = Annotated[str, Depends(get_current_user_id)]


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


class IsochronicRequest(BaseModel):
    """Carrier, pulse rate, level, duty cycle, edge length and format of an isochronic tone."""

    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class NoiseRequest(BaseModel):
    """Colour, level, seed and output format of a noise bed."""

    color: Literal["white", "pink", "brown", "blue", "violet"] = "pink"
    amplitude: float = Field(0.3, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    seed: int = Field(42, ge=0)


class ChaosRequest(BaseModel):
    """Attractor, integration step, optional start state and output format of a chaos modulation."""

    attractor_type: str = Field("lorenz")
    dt: float = Field(0.01, ge=0.0001, le=1.0)
    initial_state: tuple[float, float, float] | None = None
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class BinauralChaosRequest(BaseModel):
    """A binaural beat with the attractor and depth of its chaotic level modulation."""

    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    chaos_type: str = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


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


class IsochronicChaosRequest(BaseModel):
    """An isochronic tone with the attractor and depth of its chaotic level modulation."""

    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    chaos_type: str = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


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


MixCarrier = Annotated[BinauralMixCarrier | IsochronicMixCarrier, Field(discriminator="type")]


class MixRequest(BaseModel):
    """Carriers and output format of a stereo mix or a multichannel stem archive."""

    model_config = ConfigDict(allow_inf_nan=False)
    carriers: list[MixCarrier] = Field(default_factory=list, max_length=MAX_MIX_CARRIERS)
    master_amplitude: float = Field(0.85, ge=0.0, le=1.0)
    ramp_seconds: float = Field(2.0, ge=0.0, le=30.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16

    @model_validator(mode="after")
    def carriers_below_nyquist(self) -> MixRequest:
        """Refuse a carrier whose highest tone would alias at the requested sample rate."""
        nyquist = self.sample_rate / 2
        for index, carrier in enumerate(self.carriers):
            highest = carrier.carrier_hz + (
                carrier.beat_hz if isinstance(carrier, BinauralMixCarrier) else 0.0
            )
            if highest >= nyquist:
                raise ValueError(
                    f"carrier {index} reaches {highest:g} Hz, at or above the Nyquist "
                    f"frequency {nyquist:g} Hz of the sample rate"
                )
        return self

    def carrier_dicts(self) -> list[dict[str, Any]]:
        """Return the carriers as the dicts the synthesizer's mixer reads."""
        return [carrier.model_dump() for carrier in self.carriers]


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
        raise HTTPException(status_code=503, detail=str(e)) from e


def _rust_unavailable(exc: RuntimeError) -> HTTPException:
    return HTTPException(status_code=503, detail=str(exc))


def _wav_response(wav_bytes: bytes) -> Response:
    return Response(content=wav_bytes, media_type="audio/wav")


@router.get("/generators")
def list_generator_schemas(user_id: UserId) -> dict[str, Any]:
    """Read Studio request schemas for the authenticated caller.

    Parameters
    ----------
    user_id : str
        Verified account supplied by the authentication dependency.

    Returns
    -------
    dict of str to Any
        Versioned request constraints; no rendering or allowance is consumed.
    """
    from fluctara.api.v1.audio_catalogue import generator_catalogue

    return generator_catalogue()


@router.post("/binaural", summary="Generate a binaural beat")
async def generate_binaural(req: BinauralRequest) -> Response:
    """Render a binaural beat as a stereo WAV.

    Each ear gets a pure carrier, the right one ``beat_hz`` higher, so the beat is
    perceived in the brainstem (needs headphones).
    """
    from fluctara.audio.synthesizer import BinauralParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = BinauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    left, right = engine.binaural(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/monaural", summary="Generate a monaural beat")
async def generate_monaural(req: MonauralRequest) -> Response:
    """Render a monaural beat as a WAV.

    Both carriers are summed into one channel, so the beat envelope is physically
    present and audible without headphones.
    """
    from fluctara.audio.synthesizer import MonauralParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MonauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    mono = engine.monaural(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/isochronic", summary="Generate an isochronic tone")
async def generate_isochronic(req: IsochronicRequest) -> Response:
    """Render an isochronic tone as a WAV.

    A single carrier is pulsed on and off at ``pulse_hz`` with raised-cosine edges
    (no headphones required).
    """
    from fluctara.audio.synthesizer import IsochronicParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = IsochronicParams(
        carrier_hz=req.carrier_hz,
        pulse_hz=req.pulse_hz,
        amplitude=req.amplitude,
        duty_cycle=req.duty_cycle,
        edge_samples=req.edge_samples,
    )
    mono = engine.isochronic(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/noise", summary="Generate shaped noise")
async def generate_noise(req: NoiseRequest) -> Response:
    """Render a coloured-noise bed as a WAV (white, pink, brown, blue or violet)."""
    from fluctara.audio.synthesizer import NoiseParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = NoiseParams(color=req.color, amplitude=req.amplitude, seed=req.seed)
    mono = engine.noise(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/mix", summary="Mix carriers into one stereo track")
async def generate_mix(req: MixRequest) -> Response:
    """Sum up to 32 carriers into one stereo WAV.

    Carriers are balanced for equal loudness, start at golden-angle phases and fade
    in and out over ``ramp_seconds``.
    """
    from fluctara.audio.synthesizer import MixerParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MixerParams(
        carriers=req.carrier_dicts(),
        master_amplitude=req.master_amplitude,
        ramp_seconds=req.ramp_seconds,
    )
    left, right = engine.mix(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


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
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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
        "sources": list_soundscape_sources(include_withdrawn=include_withdrawn),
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
    from fluctara.audio.soundscape_library import get_soundscape_source

    try:
        return get_soundscape_source(source_id, source_version)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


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
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (ValueError, AudioQualityViolation) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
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
async def generate_chaos(req: ChaosRequest) -> Response:
    """Render the modulation signal of a chaotic attractor as a WAV.

    The attractor (Lorenz, Rössler, Chen, …) is the driver of the chaos-modulated beats.
    """
    from fluctara.audio.synthesizer import ChaosParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = ChaosParams(
        attractor_type=req.attractor_type, dt=req.dt, initial_state=req.initial_state
    )
    try:
        mono = engine.generate_chaos(params, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/binaural/chaos", summary="Generate a chaos-modulated binaural beat")
async def generate_binaural_chaos(req: BinauralChaosRequest) -> Response:
    """Render a binaural beat whose level follows a chaotic attractor.

    ``chaos_intensity`` sets the modulation depth.
    """
    from fluctara.audio.synthesizer import BinauralParams, ChaosParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    p = BinauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    c = ChaosParams(attractor_type=req.chaos_type)
    try:
        left, right = engine.binaural_chaos(p, c, req.chaos_intensity, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/isochronic/chaos", summary="Generate a chaos-modulated isochronic tone")
async def generate_isochronic_chaos(req: IsochronicChaosRequest) -> Response:
    """Render an isochronic tone whose level follows a chaotic attractor."""
    from fluctara.audio.synthesizer import ChaosParams, IsochronicParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    p = IsochronicParams(
        carrier_hz=req.carrier_hz,
        pulse_hz=req.pulse_hz,
        amplitude=req.amplitude,
        duty_cycle=req.duty_cycle,
        edge_samples=req.edge_samples,
    )
    c = ChaosParams(attractor_type=req.chaos_type)
    try:
        mono = engine.isochronic_chaos(p, c, req.chaos_intensity, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/multichannel", summary="Generate per-carrier stems as a WAV zip")
async def generate_multichannel(req: MixRequest) -> Response:
    """Render each of up to 32 carriers to its own WAV stems in a ZIP archive.

    Stems are named and ordered by carrier, for independent panning and mixing in a DAW.
    """
    from fluctara.audio.synthesizer import MixerParams, mono_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MixerParams(
        carriers=req.carrier_dicts(),
        master_amplitude=req.master_amplitude,
        ramp_seconds=req.ramp_seconds,
    )
    channel_map = engine.mix_multichannel(params, req.duration_s)

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        for ch_id, data in channel_map.items():
            wav = mono_to_wav_bytes(data, req.sample_rate, req.bit_depth)
            zf.writestr(f"{ch_id}.wav", wav)

    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=multichannel.zip"},
    )


@router.post("/generative", summary="Generate an AI soundscape")
async def generate_ai_soundscape(req: GenerativeRequest) -> Response:
    """Render one block from the server-configured ONNX model.

    The model file is resolved server-side from ``FLUCTARA_GENERATIVE_MODEL_PATH``,
    never from the request. The latent passed to the model is currently zero for
    every request, so ``carrier_hz`` and ``beat_hz`` do not condition the output.
    Missing models, unavailable engines, invalid model output and output of another
    duration report 503 without fabricated audio.
    """
    from fluctara.audio.synthesizer import GenerativeParams, mono_to_wav_bytes

    model_path = os.environ.get("FLUCTARA_GENERATIVE_MODEL_PATH", "").strip()
    if not model_path:
        raise HTTPException(503, "Generative model is not configured")

    engine = _lazy_engine(req.sample_rate)
    params = GenerativeParams(model_path=model_path, latent_dim=req.latent_dim)
    try:
        mono = engine.ai_soundscape(params, req.carrier_hz, req.beat_hz, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(mono_to_wav_bytes(mono, req.sample_rate, req.bit_depth))
