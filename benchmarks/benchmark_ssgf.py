# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible SSGF wrapper and native comparison
"""Compare a recorded Git wrapper, the current bridge and the real native engine.

Run from a compiled installation. Results are local regression observations;
this harness does not reserve cores or measure ASGI, networking or rendering.
Each step sample starts with a fresh engine, constructed outside the timing.
All three entry points use the same loaded native kernel; the recorded wrapper
is a wrapper baseline, not a preserved native implementation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import types
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Protocol, cast

from benchmarks.uncertainty import mean_uncertainty
from fluctara.scpn.ssgf import SSGFBridge
from fluctara.scpn.ssgf_types import NativeSSGFEngine


class BaselineBridge(Protocol):
    """Public operations of the recorded pre-change Python wrapper."""

    def step(self, n_outer: int = 1) -> object:
        """Advance the recorded wrapper's actual native engine.

        Parameters
        ----------
        n_outer : int
            Number of outer cycles.

        Returns
        -------
        object
            Recorded wrapper's native log projection.
        """

    def audio_mapping(self) -> object:
        """Read the recorded wrapper's actual native audio intent.

        Returns
        -------
        object
            Recorded wrapper's audio projection.
        """


def positive_samples(value: str) -> int:
    """Parse a positive CLI sample count before running any measurement.

    Parameters
    ----------
    value : str
        Command-line argument.

    Returns
    -------
    int
        Positive number of retained samples per operation and implementation.

    Raises
    ------
    argparse.ArgumentTypeError
        The value is not a positive integer.
    """
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("samples must be a positive integer") from exc
    if count < 1:
        raise argparse.ArgumentTypeError("samples must be a positive integer")
    return count


def measure(call: Callable[[], object]) -> int:
    """Time one real computation, including its returned allocation.

    Parameters
    ----------
    call : Callable[[], object]
        Synchronous native or wrapper operation.

    Returns
    -------
    int
        Elapsed monotonic nanoseconds.
    """
    started = time.perf_counter_ns()
    call()
    return time.perf_counter_ns() - started


def summarise(samples: list[int]) -> dict[str, object]:
    """Report retained samples in microseconds, with a nearest-rank p95.

    Parameters
    ----------
    samples : list[int]
        Nonempty observed nanosecond durations.

    Returns
    -------
    dict[str, object]
        Count, median, p95, minimum, maximum and the uncertainty of the mean.
    """
    ordered = sorted(samples)
    return {
        "samples": len(samples),
        "median_us": statistics.median(samples) / 1000,
        "uncertainty_us": mean_uncertainty([sample / 1000 for sample in samples]),
        "p95_us": ordered[(95 * len(ordered) + 99) // 100 - 1] / 1000,
        "min_us": min(samples) / 1000,
        "max_us": max(samples) / 1000,
    }


def step_and_audio(
    advance: Callable[[int], object],
    read: Callable[[], object],
    count: int,
) -> tuple[object, object]:
    """Measure the paired operations exposed by the recorded/native interfaces.

    Parameters
    ----------
    advance : Callable[[int], object]
        Real outer-cycle operation.
    read : Callable[[], object]
        Real audio-intent projection.
    count : int
        Outer cycles for this fresh geometry sample.

    Returns
    -------
    tuple[object, object]
        Actual step logs and the resulting audio intent.
    """
    return advance(count), read()


def main(argv: Sequence[str] | None = None) -> int:
    """Run all six operations against the recorded/current/native implementations.

    Parameters
    ----------
    argv : Sequence[str] or None
        CLI arguments; ``None`` reads the process arguments.

    Returns
    -------
    int
        Zero after the measured JSON receipt is written.

    Notes
    -----
    The baseline is loaded from its real local Git object. No checkout, engine
    replacement or generated transport response is used. Default retained
    samples vary by operation; ``--samples`` overrides all six counts.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=positive_samples)
    parser.add_argument("--warmup", type=int, choices=range(101), default=10)
    args = parser.parse_args(argv)
    import fluctara_engine
    from fluctara_engine import RustSSGFEngine

    repository = Path(__file__).resolve().parents[1]
    source = subprocess.check_output(
        ["git", "show", f"{args.baseline_revision}:src/fluctara/scpn/ssgf.py"],
        cwd=repository,
    )
    module = types.ModuleType("ssgf_recorded_baseline")
    sys.modules[module.__name__] = module
    exec(compile(source, "recorded-git-ssgf.py", "exec"), module.__dict__)
    baseline = cast(type[BaselineBridge], module.__dict__["SSGFBridge"])
    constructor = cast(type[NativeSSGFEngine], RustSSGFEngine)
    load_before = os.getloadavg()
    series: dict[str, dict[str, object]] = {}
    for operation, count, default_samples in [
        ("init", 0, 250),
        ("step", 1, 120),
        ("step", 5, 120),
        ("step", 100, 40),
        ("audio", 5, 500),
        ("step_audio", 5, 120),
    ]:
        repetitions = args.samples or default_samples
        observed: dict[str, list[int]] = {"before": [], "current": [], "native": []}
        before_audio = baseline()
        current_audio = SSGFBridge()
        native_audio = constructor()
        before_audio.step(5)
        current_audio.step(5)
        native_audio.run(5)
        for index in range(repetitions + args.warmup):
            old = baseline()
            current = SSGFBridge()
            native = constructor()
            calls: tuple[Callable[[], object], Callable[[], object], Callable[[], object]]
            if operation == "init":
                calls = (baseline, SSGFBridge, constructor)
            elif operation == "step":
                calls = (
                    partial(old.step, count),
                    partial(current.step, count),
                    partial(native.run, count),
                )
            elif operation == "audio":
                calls = (
                    before_audio.audio_mapping,
                    current_audio.audio_mapping,
                    native_audio.audio_mapping,
                )
            else:
                calls = (
                    partial(step_and_audio, old.step, old.audio_mapping, count),
                    partial(current.advance, count),
                    partial(step_and_audio, native.run, native.audio_mapping, count),
                )
            for offset in range(3):
                position = (index + offset) % 3
                duration = measure(calls[position])
                if index >= args.warmup:
                    observed[("before", "current", "native")[position]].append(duration)
        key = operation if operation in {"init", "audio"} else f"{operation}_{count}"
        for label, samples in observed.items():
            series[f"{key}/{label}"] = summarise(samples)
    sources = [
        "src/fluctara/scpn/ssgf.py",
        "src/fluctara/scpn/ssgf_contract.py",
        "src/fluctara/scpn/ssgf_types.py",
        "fluctara-rs/crates/fluctara-ssgf/src/engine.rs",
        "fluctara-rs/crates/fluctara-ssgf/src/decoder.rs",
        "fluctara-rs/crates/fluctara-ssgf/src/costs.rs",
        "fluctara-rs/crates/fluctara-python/src/bindings/physics.rs",
    ]
    receipt = {
        "measured_at": datetime.now(UTC).isoformat(),
        "host": platform.node(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "isolation": "No reserved cores; shared-host local regression evidence only",
        "load_before": load_before,
        "load_after": os.getloadavg(),
        "baseline_revision": args.baseline_revision,
        "baseline_wrapper_sha256": hashlib.sha256(source).hexdigest(),
        "source_sha256": {
            name: hashlib.sha256((repository / name).read_bytes()).hexdigest() for name in sources
        },
        "native_artifacts_sha256": {
            name.name: hashlib.sha256(name.read_bytes()).hexdigest()
            for name in Path(fluctara_engine.__file__).parent.glob("*.so")
        },
        "warmup_samples_per_operation": args.warmup,
        "method": (
            "Rotated real calls; seed42/default parameters; fresh engines outside step timing; "
            "initialised engine for audio; allocations included"
        ),
        "limitations": (
            "No confidence interval, production latency or service capacity claim; "
            "ASGI, networking and rendering are not timed; all entry points use the same "
            "loaded native kernel, so before identifies the recorded wrapper, not an old kernel"
        ),
        "results": series,
    }
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "results": series}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
