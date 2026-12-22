# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public cymatics generator benchmarks
"""Measure the same public generator requests with native and reference implementations."""

from __future__ import annotations

import argparse
import hashlib
import importlib.abc
import importlib.machinery
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

from benchmarks.uncertainty import mean_uncertainty


class ReferenceOnly(importlib.abc.MetaPathFinder):
    """Refuse actual native module imports in an isolated reference-only process."""

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> importlib.machinery.ModuleSpec | None:
        """Make the optional engine genuinely unavailable instead of replacing its outputs."""
        if fullname == "fluctara_engine":
            raise ModuleNotFoundError("Native engine disabled for reference benchmark")
        return None


def measure(operation: Callable[[], object]) -> list[float]:
    """Return seconds per request of five ten-request groups after warmup."""
    operation()
    samples = []
    for _ in range(5):
        started = time.perf_counter()
        for _ in range(10):
            operation()
        samples.append((time.perf_counter() - started) / 10)
    return samples


def main() -> int:
    """Measure actual installed native or isolated reference calls and write a receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.python_only:
        sys.modules.pop("fluctara_engine", None)
        sys.meta_path.insert(0, ReferenceOnly())
    from fluctara.cymatics.generator import _HAS_RUST, CymaticsGenerator

    if args.python_only == _HAS_RUST:
        raise RuntimeError("requested execution mode is unavailable")
    generator = CymaticsGenerator(resolution=256)
    operations: dict[str, Callable[[], object]] = {
        "chladni_256": lambda: generator.chladni(3, 5, 440.0),
        "faraday_256": lambda: generator.faraday(80.0, 0.8, 0.1),
        "lissajous_1000": lambda: generator.lissajous(3.0, 4.0, 0.5, 1000),
        "trace_2205": lambda: generator.oscilloscope([440.0], duration_ms=50.0),
        "spectrum_44100": lambda: generator.spectrum(frequencies=[440.0]),
    }
    source = Path(__file__).resolve().parents[1]
    cpu = next(
        (
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        platform.processor(),
    )
    native_artifacts: dict[str, str] = {}
    if not args.python_only:
        import fluctara_engine

        native_artifacts = {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path(fluctara_engine.__file__).parent.glob("*.so")
        }
    samples = {name: measure(call) for name, call in operations.items()}
    result = {
        "measured_at": datetime.now(UTC).isoformat(),
        "mode": "python-only" if args.python_only else "native",
        "head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source, text=True
        ).strip(),
        "source_sha256": {
            str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                source / "src/fluctara/cymatics/generator.py",
                source / "src/fluctara/cymatics/contracts.py",
                source / "src/fluctara/cymatics/reference.py",
                source / "src/fluctara/cymatics/signals.py",
                source / "fluctara-rs/crates/fluctara-audio/src/cymatics.rs",
                source / "fluctara-rs/crates/fluctara-python/src/bindings/cymatics.rs",
            ]
        },
        "python": sys.version,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu": cpu,
        "native_artifacts_sha256": native_artifacts,
        "rayon_num_threads": os.environ.get("RAYON_NUM_THREADS", "unspecified"),
        "rustc": subprocess.check_output(["rustc", "--version"], text=True).strip(),
        "method": "Warmup then five groups of ten real requests; median seconds/request",
        "seconds_per_request": {name: statistics.median(group) for name, group in samples.items()},
        "uncertainty_s": {name: mean_uncertainty(group) for name, group in samples.items()},
        "process_max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps({"mode": result["mode"], "seconds_per_request": result["seconds_per_request"]})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
