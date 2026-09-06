# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-interval probe observation command
"""Observe named intervals of an existing capture; write evidence, never audio."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from fluctara.audio.ambient_local_probe import NativeProbeUnavailableError, observe_interval
from fluctara.contracts.ambient_local_observation import (
    LocalObservationReport,
    ObservationInterval,
)

MAX_JSON_BYTES = 65_536


def parse_interval(value: str) -> ObservationInterval:
    """Parse a `label:start:frames` interval argument.

    Raises
    ------
    ValueError
        The argument is not three colon-separated fields, or the contract
        refuses the values.
    """
    parts = value.split(":")
    if len(parts) != 3:
        raise ValueError("interval must be label:start_frame:frame_count")
    label, start, frames = parts
    return ObservationInterval(label=label, start_frame=int(start), frame_count=int(frames))


def read_channels(path: Path, frames: int) -> list[list[float]]:
    """Read exactly two channel-major float32 little-endian channels.

    Raises
    ------
    ValueError
        The file is not exactly the length two channels of `frames` require.
    """
    expected = 2 * frames * 4
    with path.open("rb") as source:
        payload = source.read(expected + 1)
    if len(payload) != expected:
        raise ValueError(f"{path.name} is not {expected} bytes")
    samples = np.frombuffer(payload, dtype="<f4").reshape(2, frames)
    return [channel.astype(float).tolist() for channel in samples]


def main() -> int:
    """Observe each interval and write one evidence file; 0 when all observed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carrier", type=Path, required=True)
    parser.add_argument("--reconstructed", type=Path, required=True)
    parser.add_argument("--bed", type=Path)
    parser.add_argument("--frames", type=int, required=True)
    parser.add_argument("--rate", type=int, required=True, choices=(44_100, 48_000))
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--interval", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        parser.error("output already exists; evidence must not be overwritten")
    if args.frames < 1 or args.frames > 40 * args.rate:
        parser.error("frames must be between one and forty seconds")
    with args.probe.open("rb") as source:
        probe_bytes = source.read(MAX_JSON_BYTES + 1)
    if len(probe_bytes) > MAX_JSON_BYTES:
        parser.error("probe exceeds 65536 bytes")
    try:
        probe = json.loads(probe_bytes)
        intervals = [parse_interval(value) for value in args.interval]
        carrier = read_channels(args.carrier, args.frames)
        reconstructed = read_channels(args.reconstructed, args.frames)
        bed = (
            read_channels(args.bed, args.frames)
            if args.bed is not None
            else [[0.0] * args.frames, [0.0] * args.frames]
        )
    except ValueError as error:
        parser.error(str(error))

    try:
        observed = [
            observe_interval(probe, carrier, reconstructed, bed, args.rate, interval)
            for interval in intervals
        ]
    except NativeProbeUnavailableError:
        parser.error("native engine unavailable; no observation is written")
    except ValueError as error:
        parser.error(f"observation refused: {error}")

    try:
        report = LocalObservationReport(
            schema_version="fluctara.ambient-local-observations.v1",
            sample_rate_hz=args.rate,
            frames=args.frames,
            bed_present=args.bed is not None,
            observations=tuple(observed),
        )
    except ValueError as error:
        parser.error(f"report refused: {error}")
    with args.output.open("x", encoding="utf-8") as destination:
        destination.write(report.model_dump_json(indent=2) + "\n")
    withheld = [item.label for item in observed if not item.carries_spectral_evidence]
    if withheld:
        print(f"observed; spectral evidence withheld from: {', '.join(withheld)}")
    else:
        print("observed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
