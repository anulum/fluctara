# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Direct generator memory profile
"""Measure peak memory and time of the direct ``/api/v1/audio`` generators in fresh processes.

Each case runs in its own Linux process: it imports the application, records the high-water
resident memory as the baseline, calls the generator endpoint directly, reads the whole body
(streamed chunks or a complete body) and records the new high-water mark and the elapsed time.
The engine used is whatever the process imports; run once with the compiled engine installed
and once with ``fluctara_engine`` unimportable to cover both backends::

    .venv/bin/python benchmarks/python/profile_audio_generators.py --output engine.jsonl
    .venv/bin/python benchmarks/python/profile_audio_generators.py --case binaural:300:44100:16

The baseline is itself a high-water mark, so ``peak - baseline`` is the extra memory the render
needed, not an exact live allocation. Results depend on the host and its load; the report lists
both. The profile calls endpoints without admission, custody sealing or HTTP.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import resource
import subprocess
import sys
import time
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

#: Default cases: route, seconds, sample rate, bit depth.
DEFAULT_CASES = (
    "binaural:300:44100:16",
    "monaural:300:44100:16",
    "isochronic:300:44100:16",
    "noise_white:300:44100:16",
    "noise_pink:300:44100:16",
    "mix32:60:44100:16",
    "chaos:300:44100:16",
    "binaural_chaos:300:44100:16",
    "isochronic_chaos:300:44100:16",
    "multichannel32:30:44100:16",
)


def _calls(
    seconds: float, rate: int, bits: int
) -> dict[str, Callable[[], Coroutine[Any, Any, Any]]]:
    """Every profiled route as a zero-argument call of its endpoint."""
    from fluctara.api.v1 import audio

    common: dict[str, Any] = {"duration_s": seconds, "sample_rate": rate, "bit_depth": bits}
    carriers: list[audio.MixCarrier] = [
        audio.BinauralMixCarrier(
            type="binaural",
            carrier_hz=100.0 + 30.0 * i,
            beat_hz=6.0,
            amplitude=0.5,
            phase_offset=0.0,
        )
        for i in range(32)
    ]
    return {
        "binaural": lambda: audio.generate_binaural(audio.BinauralRequest(**common)),
        "monaural": lambda: audio.generate_monaural(audio.MonauralRequest(**common)),
        "isochronic": lambda: audio.generate_isochronic(audio.IsochronicRequest(**common)),
        "noise_white": lambda: audio.generate_noise(audio.NoiseRequest(color="white", **common)),
        "noise_pink": lambda: audio.generate_noise(audio.NoiseRequest(color="pink", **common)),
        "mix32": lambda: audio.generate_mix(audio.MixRequest(carriers=carriers, **common)),
        "multichannel32": lambda: audio.generate_multichannel(
            audio.MixRequest(carriers=carriers, **common)
        ),
        "chaos": lambda: audio.generate_chaos(audio.ChaosRequest(**common)),
        "binaural_chaos": lambda: audio.generate_binaural_chaos(
            audio.BinauralChaosRequest(**common)
        ),
        "isochronic_chaos": lambda: audio.generate_isochronic_chaos(
            audio.IsochronicChaosRequest(**common)
        ),
    }


def profile_case(case: str) -> dict[str, Any]:
    """Render one ``route:seconds:rate:bits`` case in this process and describe its cost."""
    route, seconds, rate, bits = case.split(":")
    call = _calls(float(seconds), int(rate), int(bits))[route]
    from fluctara.audio import synthesizer

    baseline = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    response = asyncio.run(call())
    chunks = getattr(response, "chunks", None)
    body = len(response.body) if chunks is None else sum(len(chunk) for chunk in chunks)
    elapsed = time.perf_counter() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "case": case,
        "engine": synthesizer.engine_class("RustChaosEngine") is not None,
        "body_bytes": body,
        "baseline_rss_kib": baseline,
        "peak_rss_kib": peak,
        "extra_rss_mib": round((peak - baseline) / 1024, 1),
        "elapsed_s": round(elapsed, 3),
    }


def main() -> None:
    """Profile one case in this process, or every case in its own process into a report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", help="profile only this route:seconds:rate:bits here")
    parser.add_argument("--output", type=Path, help="new JSON-lines report for all cases")
    arguments = parser.parse_args()
    if arguments.case:
        print(json.dumps(profile_case(arguments.case)))
        return
    if arguments.output is None:
        parser.error("--output is required without --case")
    with arguments.output.open("x", encoding="utf-8") as report:
        host = {"processor": platform.processor(), "logical_cpus": os.cpu_count()}
        report.write(json.dumps({**host, "load_average": os.getloadavg()}) + "\n")
        for case in DEFAULT_CASES:
            finished = subprocess.run(
                [sys.executable, __file__, "--case", case],
                capture_output=True,
                text=True,
                check=True,
            )
            report.write(finished.stdout)
            report.flush()
        report.write(json.dumps({"load_average_after": os.getloadavg()}) + "\n")


if __name__ == "__main__":
    main()
