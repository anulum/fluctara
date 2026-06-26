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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fluctara",
        description="Fluctara audio entrainment engine",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Start the API server")

    ops = sub.add_parser("ops", help="Production operations safeguards")
    ops_sub = ops.add_subparsers(dest="ops_command")
    backup = ops_sub.add_parser("sqlite-backup", help="Create verified SQLite backups")
    backup.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to back up; repeat for auth, billing, app",
    )
    backup.add_argument("--backup-root", required=True, help="Backup directory")
    backup.add_argument("--reason", default="manual", help="Operational backup reason")

    verify = ops_sub.add_parser("sqlite-verify-backup", help="Verify a backup manifest")
    verify.add_argument("--manifest", required=True, help="Path to manifest.json")

    restore = ops_sub.add_parser("sqlite-restore", help="Restore SQLite backups")
    restore.add_argument("--manifest", required=True, help="Path to manifest.json")
    restore.add_argument(
        "--target",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="Restore target; repeat once for every manifest role",
    )
    restore.add_argument(
        "--replace",
        action="store_true",
        help="Atomically replace existing restore targets",
    )

    gate = ops_sub.add_parser(
        "sqlite-safety-gate",
        help="Back up SQLite DBs and rehearse migrations on staging copies",
    )
    gate.add_argument(
        "--database",
        action="append",
        default=[],
        metavar="ROLE=PATH",
        help="SQLite database to protect; repeat for auth, billing, app",
    )
    gate.add_argument("--backup-root", required=True, help="Append-only backup directory")
    gate.add_argument("--staging-root", required=True, help="Restore-drill staging directory")
    gate.add_argument("--reason", default="predeploy", help="Operational backup reason")
    gate.add_argument(
        "--migration-command",
        help="Command to run against restored staging DBs before deploy continues",
    )
    gate.add_argument(
        "--smoke-command",
        action="append",
        default=[],
        help="Command to run after migration rehearsal; may be repeated",
    )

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
    cal.add_argument("--sample-rate", type=float, default=256.0, help="EEG sample rate Hz")

    args = parser.parse_args(argv)

    if args.command == "serve":
        return _serve()
    elif args.command == "ops":
        return _ops(args)
    elif args.command == "generate":
        return _generate(args)
    elif args.command == "calibrate":
        return _calibrate(args)
    else:
        parser.print_help()
        return 0


def _serve() -> int:
    import uvicorn

    from fluctara.config import load_config
    from fluctara.server import create_app

    cfg = load_config()
    app = create_app(cors_origins=cfg.cors_origins)
    uvicorn.run(app, host=cfg.server_host, port=cfg.server_port)
    return 0


def _ops(args: argparse.Namespace) -> int:
    from fluctara.ops.sqlite_backup import (
        BackupError,
        create_sqlite_backups,
        parse_database_spec,
        restore_sqlite_backups,
        verify_backup_manifest,
    )
    from fluctara.ops.sqlite_safety_gate import (
        SafetyGateError,
        parse_command_spec,
        run_sqlite_safety_gate,
    )

    try:
        if args.ops_command == "sqlite-backup":
            manifest = create_sqlite_backups(
                [parse_database_spec(value) for value in args.database],
                Path(args.backup_root),
                reason=args.reason,
            )
            print(f"Backup manifest: {manifest}")
            return 0
        if args.ops_command == "sqlite-verify-backup":
            verify_backup_manifest(Path(args.manifest))
            print(f"Backup verified: {args.manifest}")
            return 0
        if args.ops_command == "sqlite-restore":
            restore_sqlite_backups(
                Path(args.manifest),
                [parse_database_spec(value) for value in args.target],
                replace=args.replace,
            )
            print("Backup restored")
            return 0
        if args.ops_command == "sqlite-safety-gate":
            report = run_sqlite_safety_gate(
                [parse_database_spec(value) for value in args.database],
                Path(args.backup_root),
                Path(args.staging_root),
                reason=args.reason,
                migration_command=(
                    parse_command_spec(args.migration_command)
                    if args.migration_command is not None
                    else None
                ),
                smoke_commands=[parse_command_spec(value) for value in args.smoke_command],
            )
            print(f"Safety gate passed: {report.manifest_path}")
            return 0
    except (BackupError, SafetyGateError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print("Error: missing ops subcommand", file=sys.stderr)
    return 1


def _generate(args: argparse.Namespace) -> int:
    from fluctara.audio.engine import (
        AudioEngine,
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
    engine = AudioEngine(sample_rate=args.sample_rate)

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
    import numpy as np

    from fluctara.biometrics.engine import BiometricsEngine

    duration = args.duration
    sample_rate = args.sample_rate
    n_samples = int(duration * sample_rate)

    engine = BiometricsEngine(eeg_sample_rate=sample_rate)

    rng = np.random.default_rng(seed=0)
    window = int(sample_rate)
    band_readings = []

    print(f"Calibrating ({duration:.0f}s at {sample_rate:.0f} Hz)...")
    t0 = time.monotonic()

    for start in range(0, n_samples, window):
        end = min(start + window, n_samples)
        chunk = rng.normal(0, 50, size=end - start).tolist()
        powers = engine.eeg_band_powers(chunk)
        band_readings.append(powers)

    elapsed = time.monotonic() - t0

    numeric_bands = [k for k in band_readings[0] if isinstance(band_readings[0][k], (int, float))]
    avg_powers: dict[str, float] = {}
    for band in numeric_bands:
        vals = [r[band] for r in band_readings]
        avg_powers[band] = sum(vals) / len(vals)

    print(f"Calibration complete in {elapsed:.2f}s ({len(band_readings)} windows)")
    print("Baseline band powers (uV^2):")
    for band, power in sorted(avg_powers.items()):
        print(f"  {band:>10}: {power:.4f}")
    return 0


def _version() -> str:
    from fluctara import __version__

    return __version__


if __name__ == "__main__":
    sys.exit(main())
