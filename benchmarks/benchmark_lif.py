# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public single-neuron simulation benchmark
"""Measure the existing Python LIF model without a network or native substitute."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.uncertainty import mean_uncertainty
from fluctara.api.v1.lif import LIFNeuronConfig, LIFNeuronEntrainment


def measure(repeats: int) -> dict[str, object]:
    """Measure complete public-model calls and retain source/runtime provenance.

    Parameters
    ----------
    repeats : int
        Positive number of measured calls after one warmup per case.

    Returns
    -------
    dict[str, object]
        Per-call seconds, request parameters, source hashes and host metadata.

    Raises
    ------
    ValueError
        If the requested repeat count is not positive.
    """
    if repeats < 1:
        raise ValueError("repeats must be positive")
    cases = {
        "quiet_0.2s": (0.2, 0.0),
        "noisy_0.2s": (0.2, 0.3),
        "quiet_1s": (1.0, 0.0),
    }
    timings: dict[str, dict[str, float | int | None]] = {}
    for name, (duration, noise) in cases.items():
        neuron = LIFNeuronEntrainment(LIFNeuronConfig(noise_std=noise))
        neuron.simulate_entrainment(10.0, duration_s=duration)
        samples: list[float] = []
        for _ in range(repeats):
            start = time.perf_counter()
            neuron.simulate_entrainment(10.0, duration_s=duration)
            samples.append(time.perf_counter() - start)
        timings[name] = mean_uncertainty(samples)
    root = Path(__file__).resolve().parents[1]
    sources = [
        root / "src/fluctara/api/v1/lif.py",
        root / "src/fluctara/lif.py",
        Path(__file__).resolve(),
    ]
    return {
        "measured_at": datetime.now(UTC).isoformat(),
        "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "implementation": "python-standard-library",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "host_load_average": os.getloadavg(),
        "method": {"repeats": repeats, "warmup": 1, "frequency_hz": 10.0, "cases": cases},
        "seconds_per_call": {name: summary["mean"] for name, summary in timings.items()},
        "uncertainty_s": timings,
        "source_sha256": {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sources
            if path.is_file()
        },
        "limitations": (
            "Shared host; noise generation and corrected numerical contracts "
            "can differ from a historical model."
        ),
    }


def main() -> None:
    """Write measured model costs to the explicitly supplied JSON destination."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    args.output.write_text(json.dumps(measure(args.repeats), indent=2) + "\n")


if __name__ == "__main__":
    main()
