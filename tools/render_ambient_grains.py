# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Granular ambience render command
"""Render a span of granular ambience to a file, in bounded blocks."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
import soundfile

from fluctara.audio.ambient_grains import GrainLibraryError, load_library
from fluctara.audio.ambient_granular import GranularError, render_grains, schedule_for
from fluctara.audio.ambient_stream import DEFAULT_BLOCK_FRAMES, AmbientStreamError, plan_blocks


def nonnegative_seconds(value: str) -> float:
    """Parse a finite, non-negative time before opening any input or output.

    Parameters
    ----------
    value:
        Command-line time in seconds.

    Returns
    -------
    float
        A finite time greater than or equal to zero.

    Raises
    ------
    argparse.ArgumentTypeError
        If the text is not a finite, non-negative number.
    """
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("time must be a finite, non-negative number") from error
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("time must be a finite, non-negative number")
    return seconds


def main() -> int:
    """Render from a pinned library and report what was produced.

    The span is composed from bounded blocks through the same `plan_blocks`
    division the transport uses, so a render of any length holds one block at a
    time and a long audition costs what a short one costs per block. The printed
    peak and RMS are measured over what was written, never assumed.

    Returns
    -------
    int
        Zero once the file is written. A refusal exits through `argparse`'s own
        error path instead.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--duration-seconds", type=nonnegative_seconds, required=True)
    parser.add_argument("--start-seconds", type=nonnegative_seconds, default=0.0)
    parser.add_argument("--grain-seconds", type=nonnegative_seconds, default=0.25)
    parser.add_argument("--overlap", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; a render must not overwrite one")
    try:
        library = load_library(args.library)
        schedule = schedule_for(library.sample_rate_hz, args.grain_seconds, args.overlap)
        start_frame = int(args.start_seconds * library.sample_rate_hz)
        frame_count = int(args.duration_seconds * library.sample_rate_hz)
        if start_frame + frame_count > (1 << 64) - 1:
            raise AmbientStreamError("span exceeds the unsigned 64-bit frame range")
        blocks = plan_blocks(start_frame, frame_count, DEFAULT_BLOCK_FRAMES)
    except (ValueError, OverflowError):
        parser.error("render refused: time cannot be represented as an audio frame")
    except (GrainLibraryError, GranularError, AmbientStreamError) as error:
        parser.error(f"render refused: {error}")

    peak = 0.0
    total_square = 0.0
    with soundfile.SoundFile(
        str(args.output),
        mode="w",
        samplerate=library.sample_rate_hz,
        channels=1,
        subtype="FLOAT",
    ) as destination:
        for block_start, block_frames in blocks:
            block = render_grains(library, schedule, args.seed, block_start, block_frames)
            destination.write(block)
            peak = max(peak, float(np.max(np.abs(block))))
            total_square += float(np.sum(np.square(block, dtype=np.float64)))

    print(
        f"{library.library_id} {library.library_version} "
        f"seed={args.seed} "
        f"grain={schedule.grain_frames} overlap={schedule.overlap} "
        f"peak={peak:.6f} rms={np.sqrt(total_square / frame_count):.6f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
