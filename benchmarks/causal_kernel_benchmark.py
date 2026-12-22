# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal WCLS backend benchmark
"""Measure Python-reference and Rust/PyO3 WCLS paths on identical inputs."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import time
from collections.abc import Sequence

from benchmarks.uncertainty import mean_uncertainty
from fluctara.causal.native import KernelBackend, kernel_backend, wcls_constant_effect


def _inputs(decisions: int) -> tuple[tuple[bool, ...], tuple[float, ...], tuple[float, ...]]:
    actions = tuple(index % 2 == 0 for index in range(decisions))
    propensities = tuple(0.2 + 0.6 * (index % 17) / 16.0 for index in range(decisions))
    outcomes = tuple(
        math.sin(index * 0.1) + 0.4 * float(action) for index, action in enumerate(actions)
    )
    return actions, propensities, outcomes


def _measure(
    backend: KernelBackend,
    inputs: tuple[tuple[bool, ...], tuple[float, ...], tuple[float, ...]],
    *,
    rounds: int,
    iterations: int,
) -> tuple[list[float], float]:
    timings: list[float] = []
    checksum = 0.0
    for _ in range(rounds):
        started = time.perf_counter_ns()
        for _ in range(iterations):
            checksum += wcls_constant_effect(
                *inputs,
                centring_probability=0.5,
                hac_lag=3,
                backend=backend,
            ).effect
        timings.append((time.perf_counter_ns() - started) / iterations)
    return timings, checksum


def benchmark(decisions: int, rounds: int, iterations: int) -> dict[str, object]:
    """Return measured backend parity and latency with host context."""

    if kernel_backend() != "rust_pyo3":
        raise RuntimeError("build the Rust/PyO3 extension before benchmarking")
    inputs = _inputs(decisions)
    python_result = wcls_constant_effect(
        *inputs,
        centring_probability=0.5,
        hac_lag=3,
        backend="python",
    )
    rust_result = wcls_constant_effect(
        *inputs,
        centring_probability=0.5,
        hac_lag=3,
        backend="rust",
    )
    python_timings, python_checksum = _measure(
        "python", inputs, rounds=rounds, iterations=iterations
    )
    rust_timings, rust_checksum = _measure("rust", inputs, rounds=rounds, iterations=iterations)
    python_ns, rust_ns = statistics.median(python_timings), statistics.median(rust_timings)
    return {
        "benchmark": "constant_effect_wcls_with_newey_west_uncertainty",
        "isolation": "loaded_host_non_isolated",
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
        "load_average_before_output": os.getloadavg(),
        "decisions": decisions,
        "rounds": rounds,
        "iterations_per_round": iterations,
        "python_median_ns": python_ns,
        "rust_pyo3_median_ns": rust_ns,
        "python_uncertainty_ns": mean_uncertainty(python_timings),
        "rust_pyo3_uncertainty_ns": mean_uncertainty(rust_timings),
        "rust_speedup": python_ns / rust_ns,
        "effect_absolute_difference": abs(python_result.effect - rust_result.effect),
        "standard_error_absolute_difference": abs(
            python_result.standard_error - rust_result.standard_error
        ),
        "checksum_absolute_difference": abs(python_checksum - rust_checksum),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run the bounded benchmark and print one JSON evidence object."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decisions", type=int, default=256)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--iterations", type=int, default=1_000)
    args = parser.parse_args(argv)
    decisions = int(args.decisions)
    rounds = int(args.rounds)
    iterations = int(args.iterations)
    if decisions < 3 or rounds < 1 or iterations < 1:
        parser.error("decisions must be at least 3; rounds and iterations must be positive")
    print(json.dumps(benchmark(decisions, rounds, iterations), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
