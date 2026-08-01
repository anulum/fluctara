#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Deterministic probes for FLUCTARA render and loop seam mechanisms.

This is a diagnostic, not a mastering oracle. It reports sample-domain and
short-window spectral facts for exact production generators. It makes no claim
that a measured seam is audible or that an unmeasured owner tuple is clean.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    BinauralParams,
    NoiseColorName,
    NoiseParams,
    stereo_to_wav_bytes,
)
from fluctara.protocols.templates import (
    PROTOCOL_TEMPLATES,
    _phase_sample_counts,
    render_protocol_template_wav,
)

FloatArray = npt.NDArray[np.float64]


def _round(value: float) -> float:
    """Keep JSON stable and readable without hiding small discontinuities."""
    return round(float(value), 9)


def decode_pcm16_stereo(wav_bytes: bytes) -> FloatArray:
    """Decode the diagnostic's production 16-bit stereo WAV into [-1, 1]."""
    with wave.open(BytesIO(wav_bytes), "rb") as reader:
        if reader.getnchannels() != 2 or reader.getsampwidth() != 2:
            raise ValueError("probe expects 16-bit stereo PCM")
        raw = reader.readframes(reader.getnframes())
    return np.frombuffer(raw, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32768.0


def _rms(values: FloatArray) -> float:
    return float(np.sqrt(np.mean(np.square(values)))) if values.size else 0.0


def _high_band_fraction(values: FloatArray, sample_rate: int, low_hz: float = 2_000.0) -> float:
    if values.size < 8:
        return 0.0
    windowed = (values - np.mean(values)) * np.hanning(values.size)
    power = np.square(np.abs(np.fft.rfft(windowed)))
    freqs = np.fft.rfftfreq(values.size, 1.0 / sample_rate)
    total = float(np.sum(power))
    return float(np.sum(power[freqs >= low_hz]) / total) if total > 0.0 else 0.0


def seam_metrics(samples: FloatArray, boundary: int, sample_rate: int) -> dict[str, float | int]:
    """Measure one boundary without assigning perceptual meaning."""
    if samples.ndim != 1 or boundary <= 1 or boundary >= samples.size - 1:
        raise ValueError("boundary must be inside a mono sample array")
    edge_n = max(4, int(round(0.005 * sample_rate)))
    context_n = max(edge_n * 4, int(round(0.020 * sample_rate)))
    lo = max(0, boundary - context_n)
    hi = min(samples.size, boundary + context_n)
    local = samples[lo:hi]
    derivatives = np.diff(local)
    jump = float(samples[boundary] - samples[boundary - 1])
    derivative_rms = _rms(derivatives)

    edge = samples[max(0, boundary - edge_n) : min(samples.size, boundary + edge_n)]
    shoulder = np.concatenate(
        [
            samples[max(0, boundary - 3 * edge_n) : max(0, boundary - 2 * edge_n)],
            samples[
                min(samples.size, boundary + 2 * edge_n) : min(samples.size, boundary + 3 * edge_n)
            ],
        ]
    )
    edge_rms = _rms(edge)
    shoulder_rms = _rms(shoulder)
    return {
        "boundary_sample": boundary,
        "sample_jump": _round(jump),
        "jump_over_local_derivative_rms": _round(abs(jump) / max(derivative_rms, 1.0e-15)),
        "center_pair_peak": _round(max(abs(samples[boundary - 1]), abs(samples[boundary]))),
        "edge_10ms_rms": _round(edge_rms),
        "shoulder_rms": _round(shoulder_rms),
        "edge_to_shoulder_rms": _round(edge_rms / max(shoulder_rms, 1.0e-15)),
        "high_band_fraction_2khz": _round(_high_band_fraction(local, sample_rate)),
    }


def probe_protocol_template(
    protocol_id: str = "instant_calm", duration_s: float = 3.0, sample_rate: int = 44_100
) -> dict[str, Any]:
    """Render the production template stitch and measure every phase boundary."""
    template = PROTOCOL_TEMPLATES[protocol_id]
    n_samples = int(duration_s * sample_rate)
    counts = _phase_sample_counts(template, n_samples)
    audio = decode_pcm16_stereo(
        render_protocol_template_wav(
            protocol_id, duration_s=duration_s, sample_rate=sample_rate, bit_depth=16
        )
    )
    boundaries = np.cumsum(counts)[:-1]
    measured = []
    for boundary in boundaries:
        measured.append(
            {
                "boundary_sample": int(boundary),
                "left": seam_metrics(audio[:, 0], int(boundary), sample_rate),
                "right": seam_metrics(audio[:, 1], int(boundary), sample_rate),
            }
        )
    return {
        "scenario": "protocol_template_edge_fade_stitch",
        "status": "confirmed_render_mechanism",
        "tuple": {
            "protocol_id": protocol_id,
            "duration_s": duration_s,
            "sample_rate": sample_rate,
            "bit_depth": 16,
            "generator": "fluctara.protocols.templates.render_protocol_template_wav",
            "phase_counts": counts,
            "edge_fade_ms_each_side": 5.0,
        },
        "boundaries": measured,
        "interpretation": (
            "Production applies a fade to zero at both sides of each concatenate "
            "boundary. The sample jump is suppressed, but the paired fades create "
            "a deterministic approximately 10 ms amplitude notch. Audibility "
            "requires listening evidence."
        ),
    }


def probe_noise_loop(
    *,
    color: NoiseColorName = "pink",
    seed: int = 42,
    duration_s: float = 5.0,
    sample_rate: int = 44_100,
) -> dict[str, Any]:
    """Measure the current browser scene player's finite repeated noise tile."""
    engine = AudioSynthesizer(sample_rate)
    tile = engine.noise(NoiseParams(color=color, amplitude=0.3, seed=seed), duration_s).astype(
        np.float64
    )
    repeated = np.concatenate([tile, tile])
    metrics = seam_metrics(repeated, tile.size, sample_rate)
    return {
        "scenario": "finite_noise_tile_loop",
        "status": "confirmed_render_mechanism",
        "tuple": {
            "color": color,
            "seed": seed,
            "duration_s": duration_s,
            "sample_rate": sample_rate,
            "generator": "AudioSynthesizer.noise",
            "browser_mapping": (
                "fluctara-app scene-render.ts NOISE_LOOP_S=5 seed=42 source.loop=true"
            ),
        },
        "metrics": metrics,
        "tile_repeat_correlation": _round(float(np.corrcoef(tile, repeated[tile.size :])[0, 1])),
        "interpretation": (
            "The exact finite stochastic tile repeats and its last sample is "
            "followed by its first sample. This creates a deterministic periodic "
            "endpoint jump; audibility depends on level, spectrum, output and listener."
        ),
    }


def probe_periodic_loop(
    *,
    carrier_hz: float = 200.0,
    beat_hz: float = 10.0,
    duration_s: float = 1.0,
    sample_rate: int = 44_100,
) -> dict[str, Any]:
    """Control: measure a whole-cycle binaural tile used by built-in plans."""
    engine = AudioSynthesizer(sample_rate)
    left, right = engine.binaural(
        BinauralParams(carrier_hz=carrier_hz, beat_hz=beat_hz, amplitude=0.6), duration_s
    )
    left2 = np.concatenate([left.astype(np.float64), left.astype(np.float64)])
    right2 = np.concatenate([right.astype(np.float64), right.astype(np.float64)])
    return {
        "scenario": "whole_cycle_binaural_loop_control",
        "status": "control_not_a_confirmed_click",
        "tuple": {
            "carrier_hz": carrier_hz,
            "beat_hz": beat_hz,
            "duration_s": duration_s,
            "sample_rate": sample_rate,
            "generator": "AudioSynthesizer.binaural",
        },
        "left": seam_metrics(left2, left.size, sample_rate),
        "right": seam_metrics(right2, right.size, sample_rate),
        "interpretation": (
            "The built-in whole-cycle tonal tile continues with an ordinary "
            "one-sample waveform slope at the loop. This control does not establish "
            "every arbitrary frequency tuple as seamless."
        ),
    }


def run_all() -> dict[str, Any]:
    """Run the stable CI-sized tuple set."""
    return {
        "schema_version": "1.0.0",
        "authority": (
            "Objective deterministic diagnostic only; no audibility, efficacy or fixed claim."
        ),
        "probes": [probe_protocol_template(), probe_noise_loop(), probe_periodic_loop()],
    }


def write_listening_artifacts(directory: Path) -> dict[str, Any]:
    """Write exact WAV candidates and a hash manifest for bounded listening.

    These files expose the measured mechanisms; their existence is not a human
    audibility result. The manifest deliberately keeps the tuple in the filename
    and content hash so a listening note can cite the exact object.
    """
    directory.mkdir(parents=True, exist_ok=True)
    sample_rate = 44_100
    files: list[dict[str, Any]] = []

    template_name = "template_instant_calm_3s_44100_pcm16.wav"
    template_bytes = render_protocol_template_wav(
        "instant_calm", duration_s=3.0, sample_rate=sample_rate, bit_depth=16
    )

    engine = AudioSynthesizer(sample_rate)
    noise = engine.noise(NoiseParams(color="pink", amplitude=0.3, seed=42), 5.0)
    repeated_noise = np.concatenate([noise, noise])
    noise_name = "noise_pink_seed42_5s_tile_repeated_44100_pcm16.wav"
    noise_bytes = stereo_to_wav_bytes(repeated_noise, repeated_noise, sample_rate, 16)

    left, right = engine.binaural(
        BinauralParams(carrier_hz=200.0, beat_hz=10.0, amplitude=0.6), 1.0
    )
    tonal_name = "control_binaural_200_210hz_1s_tile_repeated_44100_pcm16.wav"
    tonal_bytes = stereo_to_wav_bytes(
        np.concatenate([left, left]), np.concatenate([right, right]), sample_rate, 16
    )

    descriptions = {
        template_name: "Production phase stitch with paired 5 ms edge fades.",
        noise_name: "Production browser noise tuple repeated at its 5 s loop boundary.",
        tonal_name: "Whole-cycle tonal loop negative control.",
    }
    for name, payload in (
        (template_name, template_bytes),
        (noise_name, noise_bytes),
        (tonal_name, tonal_bytes),
    ):
        path = directory / name
        path.write_bytes(payload)
        files.append(
            {
                "file": name,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "description": descriptions[name],
            }
        )

    manifest = {
        "schema_version": "1.0.0",
        "authority": "Listening candidates only; no audibility or fixed claim.",
        "files": files,
    }
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pretty", action="store_true", help="indent JSON output")
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        help="write exact listenable WAVs and a SHA-256 manifest to this directory",
    )
    args = parser.parse_args()
    result = run_all()
    if args.artifact_dir is not None:
        result["listening_artifacts"] = write_listening_artifacts(args.artifact_dir)
    print(json.dumps(result, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
