# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio session and baseline calibration commands
"""``fluctara generate`` and ``fluctara calibrate``: an audio session and a baseline calibration.

``generate`` writes a binaural WAV session, optionally with coloured noise, and records it in the
session store; ``calibrate`` measures baseline EEG band powers from a seeded synthetic signal.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Literal


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``fluctara generate`` and ``fluctara calibrate``.

    Parameters
    ----------
    sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The top-level command's subparsers.
    """
    gen = sub.add_parser("generate", help="Generate an audio session")
    gen.add_argument("-o", "--output", required=True, help="Output WAV file path")
    gen.add_argument("-d", "--duration", type=float, default=60.0, help="Duration in seconds")
    gen.add_argument("--carrier", type=float, default=400.0, help="Carrier frequency Hz")
    gen.add_argument("--beat", type=float, default=10.0, help="Binaural beat frequency Hz")
    gen.add_argument("--amplitude", type=float, default=0.8, help="Binaural amplitude (0-1)")
    gen.add_argument("--sample-rate", type=int, default=44100, help="Audio sample rate Hz")
    gen.add_argument(
        "--bit-depth", type=int, choices=[16, 24, 32], default=16, help="WAV bit depth"
    )
    gen.add_argument(
        "--noise",
        choices=["white", "pink", "brown", "blue", "violet"],
        help="Mix background noise",
    )
    gen.add_argument("--noise-amp", type=float, default=0.15, help="Noise amplitude (0-1)")
    gen.set_defaults(handler=handle_generate)

    cal = sub.add_parser("calibrate", help="Run baseline calibration")
    cal.add_argument("--duration", type=float, default=10.0, help="Calibration duration in seconds")
    cal.add_argument(
        "--sample-rate", type=float, default=256.0, help="EEG sample rate in Hz (64-4096)"
    )
    cal.set_defaults(handler=handle_calibrate)


def handle_generate(args: argparse.Namespace) -> int:
    """Write a binaural WAV session and record it in the session store.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``generate`` arguments.

    Returns
    -------
    int
        ``0`` once the file and the session are written, ``1`` when the output directory is missing.
    """
    from fluctara.audio.synthesizer import (
        AudioSynthesizer,
        BinauralParams,
        NoiseParams,
        stereo_to_wav_bytes,
    )
    from fluctara.db.sessions import SessionStore

    output = Path(args.output)
    if not output.parent.exists():
        print(f"Error: directory {output.parent} does not exist", file=sys.stderr)
        return 1

    duration = args.duration
    engine = AudioSynthesizer(sample_rate=args.sample_rate)

    left, right = engine.binaural(
        BinauralParams(carrier_hz=args.carrier, beat_hz=args.beat, amplitude=args.amplitude),
        duration,
    )

    if args.noise:
        noise_buf = engine.noise(NoiseParams(color=args.noise, amplitude=args.noise_amp), duration)
        left = left + noise_buf
        right = right + noise_buf

    wav = stereo_to_wav_bytes(left, right, sample_rate=args.sample_rate, bit_depth=args.bit_depth)
    output.write_bytes(wav)

    store = SessionStore()
    session = store.create(
        protocol_id=f"binaural_{args.beat}hz",
        state={
            "carrier_hz": args.carrier,
            "beat_hz": args.beat,
            "amplitude": args.amplitude,
            "duration_s": duration,
            "sample_rate": args.sample_rate,
            "bit_depth": args.bit_depth,
        },
    )
    store.update(session.id, duration_s=duration)

    carrier, beat = args.carrier, args.beat
    print(f"Generated {duration:.0f}s binaural audio ({carrier} Hz carrier, {beat} Hz beat)")
    if args.noise:
        print(f"  + {args.noise} noise at amplitude {args.noise_amp}")
    print(f"  Output: {output}")
    print(f"  Session: {session.id}")
    print(f"  Size: {len(wav):,} bytes")
    return 0


def handle_calibrate(args: argparse.Namespace) -> int:
    """Measure baseline EEG band powers and print their averages.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``calibrate`` arguments.

    Returns
    -------
    int
        ``0`` after a calibration, ``1`` for a rate or duration that cannot give one full window.
    """
    import math

    import numpy as np

    from fluctara.biometrics.processing import (
        EEG_SAMPLE_RATE_RANGE_HZ,
        BiometricsAnalyzer,
        band_power_window,
    )

    duration = args.duration
    sample_rate = args.sample_rate
    low, high = EEG_SAMPLE_RATE_RANGE_HZ
    if not math.isfinite(sample_rate) or not low <= sample_rate <= high:
        print(
            f"Error: EEG sample rate must be a finite number from {low:g} to {high:g} Hz",
            file=sys.stderr,
        )
        return 1
    if not math.isfinite(duration) or duration <= 0.0:
        print("Error: calibration duration must be a finite positive number", file=sys.stderr)
        return 1

    window = band_power_window(sample_rate)
    n_samples = int(duration * sample_rate)
    full_windows = n_samples // window
    if full_windows < 1:
        print(
            f"Error: duration {duration:g}s at {sample_rate:g} Hz yields {n_samples} samples, "
            f"fewer than one {window}-sample window (minimum {window / sample_rate:.3f}s)",
            file=sys.stderr,
        )
        return 1

    engine = BiometricsAnalyzer(eeg_sample_rate=sample_rate, eeg_window=window)

    rng = np.random.default_rng(seed=0)
    band_readings = []

    print(f"Calibrating ({duration:g}s at {sample_rate:g} Hz, {window}-sample windows)...")
    t0 = time.monotonic()

    for _ in range(full_windows):
        chunk = rng.normal(0, 50, size=window).tolist()
        powers = engine.eeg_band_powers(chunk)
        band_readings.append(powers)

    elapsed = time.monotonic() - t0

    # Every band power is numeric; "dominant", the only other key, names a band.
    numeric_bands: tuple[Literal["delta", "theta", "alpha", "beta", "gamma", "smr"], ...] = (
        "delta",
        "theta",
        "alpha",
        "beta",
        "gamma",
        "smr",
    )
    avg_powers: dict[str, float] = {}
    for band in numeric_bands:
        vals = [r[band] for r in band_readings]
        avg_powers[band] = sum(vals) / len(vals)

    print(f"Calibration complete in {elapsed:.2f}s ({len(band_readings)} windows)")
    print("Baseline band powers (uV^2):")
    for name, power in sorted(avg_powers.items()):
        print(f"  {name:>10}: {power:.4f}")
    return 0
