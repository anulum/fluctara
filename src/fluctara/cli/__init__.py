# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cli
"""Fluctara CLI entry point."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Literal

from fluctara.cli import ops
from fluctara.devices.bench.cli_parser import BENCH_ACQUISITIONS

#: Unit acquisition kinds re-exported for CLI contract tests.
_BENCH_ACQUISITIONS = BENCH_ACQUISITIONS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fluctara",
        description="Fluctara — Rust-first SCPN audio engine",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Start the API server")

    ops.register(sub)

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

    cal = sub.add_parser("calibrate", help="Run baseline calibration")
    cal.add_argument("--duration", type=float, default=10.0, help="Calibration duration in seconds")
    cal.add_argument(
        "--sample-rate", type=float, default=256.0, help="EEG sample rate in Hz (64-4096)"
    )

    conformance = sub.add_parser(
        "conformance",
        help="Run deterministic replay conformance for a device adapter fixture",
    )
    conformance.add_argument("--fixture", required=True, help="Conformance suite JSON path")
    conformance.add_argument("--output", help="Write the canonical receipt JSON")
    conformance.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )
    device_bench = _add_device_bench_parser(sub)
    edge_sync = sub.add_parser(
        "edge-sync",
        help="Replay a smartwatch edge-node sync fixture",
    )
    edge_sync.add_argument("--fixture", required=True, help="Edge-sync suite JSON path")
    edge_sync.add_argument("--output", help="Write the canonical receipt JSON")
    edge_sync.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )

    args = parser.parse_args(argv)

    if args.command == "serve":
        return _serve()
    elif args.command == "ops":
        return ops.run(args)
    elif args.command == "generate":
        return _generate(args)
    elif args.command == "calibrate":
        return _calibrate(args)
    elif args.command == "conformance":
        return _conformance(args)
    elif args.command == "edge-sync":
        return _edge_sync(args)
    elif args.command == "device-bench":
        if args.bench_command is None:
            device_bench.print_help()
            return 0
        from fluctara.devices.bench.commands import run_device_bench

        return run_device_bench(args)
    else:
        parser.print_help()
        return 0


def _add_device_bench_parser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``device-bench`` and its subcommands; their handlers load on use."""
    from fluctara.devices.bench.cli_parser import add_device_bench_parser

    return add_device_bench_parser(sub)


def _serve() -> int:
    import uvicorn

    from fluctara.config import load_config
    from fluctara.server import create_app

    cfg = load_config()
    app = create_app(cors_origins=cfg.cors_origins)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)
    return 0


def _generate(args: argparse.Namespace) -> int:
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


def _calibrate(args: argparse.Namespace) -> int:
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


def _conformance(args: argparse.Namespace) -> int:
    from fluctara.contracts.conformance import (
        AdapterConformanceSuite,
        canonical_conformance_json,
        parse_conformance_contract,
    )
    from fluctara.devices.conformance import run_conformance_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_conformance_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, AdapterConformanceSuite):
            raise ValueError("fixture must contain a conformance suite")
        receipt = run_conformance_suite(contract)
        rendered = canonical_conformance_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Replay conformance "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _edge_sync(args: argparse.Namespace) -> int:
    from fluctara.contracts.edge_sync import (
        EdgeSyncSuite,
        canonical_edge_sync_json,
        parse_edge_sync_contract,
    )
    from fluctara.devices.edge_sync import run_edge_sync_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_edge_sync_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, EdgeSyncSuite):
            raise ValueError("fixture must contain an edge-sync suite")
        receipt = run_edge_sync_suite(contract)
        rendered = canonical_edge_sync_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Edge-sync replay "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _version() -> str:
    from fluctara import __version__

    return __version__
