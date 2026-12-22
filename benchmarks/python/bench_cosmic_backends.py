# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic kernel backend timings
"""Time the cosmic kernels that have a compiled counterpart on both backends in one process.

Each kernel is called through its public function, first with the compiled engine and then
with every ``engine_function`` lookup answering ``None``, which is how the modules behave
without the engine. For each backend the script reports the median, range and uncertainty of
``--repeats`` timed batches of ``--calls`` calls, in nanoseconds per call, and checks that both
backends return the same value within the tolerance the tests use.

Run from the backend checkout with the compiled engine installed::

    .venv/bin/python -m benchmarks.python.bench_cosmic_backends --output report.json

Timings depend on the host, its load and the engine build; record them with the report's
host section and compare only runs made under the same conditions.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmarks.uncertainty import mean_uncertainty

from fluctara.cosmic import astrology, cgp, ephemeris, geometry

_MODULES = (astrology, cgp, ephemeris, geometry)
_MOMENT = datetime(2026, 9, 14, 21, 0, tzinfo=UTC)
# Adjacent f64 period boundaries whose seconds and reciprocals remain finite.
_MIN_PERIOD_DAYS = float.fromhex("0x0.0000308b9141ap-1022")
_MAX_PERIOD_DAYS = float.fromhex("0x1.845c8a0ce5128p+1007")


def _absent(name: str) -> None:
    """Answer every engine lookup as the modules do without the compiled engine."""


@contextmanager
def without_engine() -> Iterator[None]:
    """Make every cosmic module resolve engine functions as if the engine were absent."""
    originals = [module.engine_function for module in _MODULES]
    try:
        for module in _MODULES:
            vars(module)["engine_function"] = _absent
        yield
    finally:
        for module, original in zip(_MODULES, originals, strict=True):
            vars(module)["engine_function"] = original


def _kernels() -> dict[str, Callable[[], float]]:
    """Public calls, including both accepted period extremes, checked on both backends."""
    sgr_a = geometry.EquatorialCoord(266.4168166 / 15.0, -29.007825)
    return {
        "equatorial_to_galactic": lambda: geometry.equatorial_to_galactic(sgr_a)[0],
        "planetary_frequency_hz": lambda: cgp.planetary_frequency_hz(365.256),
        "planetary_frequency_min_period": lambda: cgp.planetary_frequency_hz(_MIN_PERIOD_DAYS),
        "planetary_frequency_max_period": lambda: cgp.planetary_frequency_hz(_MAX_PERIOD_DAYS),
        "cgp_angular_separation": lambda: cgp._separation()(350.0, 10.0),
        "ascendant_polar_78N": lambda: astrology.whole_sign_houses(_MOMENT, 78.22, 15.65)[0],
        "ascendant_zurich": lambda: astrology.whole_sign_houses(_MOMENT, 47.37, 8.54)[0],
    }


def _time(call: Callable[[], float], calls: int, repeats: int) -> dict[str, float]:
    """Median, minimum and maximum nanoseconds per call over ``repeats`` batches."""
    per_call = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        for _ in range(calls):
            call()
        per_call.append((time.perf_counter_ns() - start) / calls)
    return {
        "median_ns": statistics.median(per_call),
        "uncertainty_ns": mean_uncertainty(per_call),
        "min_ns": min(per_call),
        "max_ns": max(per_call),
    }


def measure(calls: int, repeats: int) -> dict[str, Any]:
    """Time every kernel on both backends and check that their results agree."""
    if ephemeris.engine_function("py_ascendant") is None:
        raise SystemExit("the compiled engine is not installed; both backends are required")
    results: dict[str, Any] = {}
    for name, call in _kernels().items():
        engine_value = call()
        engine = _time(call, calls, repeats)
        with without_engine():
            floor_value = call()
            floor = _time(call, calls, repeats)
        results[name] = {
            "engine": engine,
            "python": floor,
            "python_over_engine": floor["median_ns"] / engine["median_ns"],
            "agree_within_1e-6": math.isclose(engine_value, floor_value, abs_tol=1e-6),
            "values": {"engine": engine_value, "python": floor_value},
        }
    return results


def main() -> None:
    """Parse arguments, measure, and write the report with its host description."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--calls", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    report = {
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "host": {
            "machine": platform.machine(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "load_average": os.getloadavg(),
            "python": platform.python_version(),
        },
        "calls": arguments.calls,
        "repeats": arguments.repeats,
        "kernels": measure(arguments.calls, arguments.repeats),
    }
    with arguments.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
