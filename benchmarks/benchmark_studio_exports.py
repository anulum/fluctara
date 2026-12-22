# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Studio stream cost comparison
"""Measure declared Python and compiled Rust lanes with identical finite stream input."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt

from benchmarks.uncertainty import mean_uncertainty
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_streams import (
    NoiseColour,
    NoiseConfiguration,
    NoiseStream,
    StreamBackend,
    TonalConfiguration,
    TonalStream,
)

Configuration = TonalConfiguration | NoiseConfiguration


def _samples(
    configuration: Configuration, backend: StreamBackend, frames: int
) -> npt.NDArray[np.float32]:
    """Run a real public stream and expose stereo float32 for cross-language comparison."""
    if isinstance(configuration, NoiseConfiguration):
        mono = NoiseStream(configuration, backend=backend).generate(frames)
        return np.stack((mono, mono)).astype(np.float32)
    return TonalStream(configuration, backend=backend).generate(frames)


def measure_studio_stream_cost(*, repeats: int = 5, frames: int = 48000) -> dict[str, object]:
    """Measure construction plus complete bounded generation, checking actual lane equality.

    Parameters
    ----------
    repeats : int
        One to twenty measured calls after a warmup for every lane and case.
    frames : int
        One to 65536 frames per call; all lanes receive the same frame count.

    Returns
    -------
    dict[str, object]
        Actual nanosecond samples, stream input, PCM hashes and runtime provenance.
        This excludes network, account admission, codecs and storage publication.

    Raises
    ------
    ValueError
        A timing count or frame bound is invalid.
    RuntimeError
        The actual compiled and declared reference outputs differ.
    Exception
        A required runtime or measured stream cannot execute.
    """
    if type(repeats) is not int or not 1 <= repeats <= 20:
        raise ValueError("Studio benchmark requires one to twenty repeats")
    if type(frames) is not int or not 1 <= frames <= 65536:
        raise ValueError("Studio benchmark requires one to 65536 frames")
    cases: list[tuple[str, Configuration]] = []
    colors: tuple[NoiseColour, ...] = ("white", "pink", "brown", "blue", "violet")
    for rate in (44100, 48000):
        for kind in ("binaural", "isochronic"):
            cases.append(
                (
                    f"{kind}-{rate}",
                    TonalConfiguration(
                        sample_rate=rate,
                        left_hz=220,
                        right_hz=220 if kind == "isochronic" else 230,
                        pulse_hz=1.6 if kind == "isochronic" else 10,
                        amplitude=0.25,
                        isochronic=kind == "isochronic",
                        duty_cycle=0.5,
                        edge_samples=220,
                    ),
                )
            )
    for color in colors:
        cases.append((f"noise-{color}", NoiseConfiguration(seed=42, color=color, amplitude=0.25)))
    results: list[dict[str, object]] = []
    for name, configuration in cases:
        digests: dict[str, str] = {}
        for backend in ("native", "python"):
            lane: StreamBackend = backend
            _samples(configuration, lane, frames)
            timings: list[int] = []
            for _ in range(repeats):
                started = time.perf_counter_ns()
                samples = _samples(configuration, lane, frames)
                timings.append(time.perf_counter_ns() - started)
            digest = hashlib.sha256(samples.T.astype("<f4").tobytes()).hexdigest()
            digests[lane] = digest
            results.append(
                {
                    "case": name,
                    "lane": lane,
                    "configuration": configuration.model_dump(mode="json"),
                    "frames": frames,
                    "channels": 2,
                    "pcm_sha256": digest,
                    "elapsed_ns": timings,
                    "median_ns": statistics.median(timings),
                    "uncertainty_ns": mean_uncertainty(timings),
                    "min_ns": min(timings),
                    "max_ns": max(timings),
                }
            )
        if digests["native"] != digests["python"]:
            raise RuntimeError("Studio benchmark lanes produced different PCM")
    return {
        "schema_version": "fluctara.studio-stream-cost.v1",
        "measured_at": datetime.now(UTC).isoformat(),
        "host_context": (
            "Shared Samsung workstation; no CPU isolation; production cost acceptance pending"
        ),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "host_load_average": os.getloadavg(),
        "native_profile": "operator-selected loaded artifact",
        "renderer": studio_renderer_identity().model_dump(mode="json"),
        "method": {
            "warmup": 1,
            "repeats": repeats,
            "frames": frames,
            "boundary": "public stream construction and generation; hashing excluded from timing",
        },
        "results": results,
    }


def main() -> int:
    """Write one measured, non-overwriting artifact to the caller's explicit output path."""
    parser = argparse.ArgumentParser(description="Compare actual Studio stream execution lanes")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--frames", type=int, default=48000)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    output: Path = arguments.output
    if not output.is_absolute():
        parser.error("Studio benchmark output must be absolute")
    results = measure_studio_stream_cost(repeats=arguments.repeats, frames=arguments.frames)
    with output.open("x") as destination:
        destination.write(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
