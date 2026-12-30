# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device bench evaluation benchmark
"""Time the device bench pipeline on a long deterministic capture, in Python and Rust.

``write-capture`` builds a deterministic OpenBCI Cyton session: ADS1299
test-signal square waves on every EEG row, a package counter and nominal
host arrival times, recorded through the production chunk sink and frame
builder. ``measure`` times each stage an operator runs on such a file: parse
and validate the capture, replay it through the adapter, build the conformance
receipt, evaluate it, and re-validate the record. With ``--rust-criterion`` it
merges the Rust contract-validation estimates that
``FLUCTARA_BENCH_CAPTURE=<capture> cargo bench -p fluctara-types --bench
types_bench -- device_bench`` measured on the same file.

Results are local regression observations on one host, not service capacity or
latency claims.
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
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from brainflow.board_shim import BoardShim

from benchmarks.uncertainty import mean_uncertainty
from fluctara.contracts.device_bench import (
    BenchTarget,
    CaptureAuthority,
    CheckOutcome,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
    canonical_device_bench_json,
    parse_device_bench_contract,
)
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.evaluate import evaluate_capture
from fluctara.devices.bench.replay import replay_brainflow_capture, replay_conformance_receipt
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType

ROOT = Path(__file__).resolve().parents[1]
CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
RATE_HZ = 250
BLOCK_SAMPLES = 10
BLOCK_NS = BLOCK_SAMPLES * 1_000_000_000 // RATE_HZ
HALF_PERIOD_SAMPLES = 128
TEST_LEVEL_UV = 1875.0
STAGES = ("parse_capture", "replay", "receipt", "evaluate", "parse_record")
RUST_CASES = ("capture_fixture", "record_fixture", "inventory_fixture", "long_capture")
SOURCES = (
    "benchmarks/benchmark_device_bench.py",
    "src/fluctara/contracts/device_bench.py",
    "src/fluctara/devices/bench/capture.py",
    "src/fluctara/devices/bench/evaluate.py",
    "src/fluctara/devices/bench/measure.py",
    "src/fluctara/devices/bench/replay.py",
    "src/fluctara/devices/exg_montage.py",
    "src/fluctara/devices/neuro/brainflow_adapter.py",
    "src/fluctara/devices/neuro/brainflow_clock.py",
    "fluctara-rs/crates/fluctara-types/src/device_bench.rs",
    "fluctara-rs/crates/fluctara-types/benches/types_bench.rs",
)


def positive_int(value: str) -> int:
    """Parse a positive integer command-line value.

    Parameters
    ----------
    value : str
        Command-line argument.

    Returns
    -------
    int
        The value.

    Raises
    ------
    argparse.ArgumentTypeError
        When the value is not a positive integer.
    """
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not an integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"{value} is not positive")
    return number


def synthetic_cyton_capture(seconds: int) -> DeviceSessionCapture:
    """Return a deterministic ideal Cyton test-signal session of ``seconds``.

    Parameters
    ----------
    seconds : int
        Session length; the session holds ``seconds * 250`` samples in blocks
        of ten.

    Returns
    -------
    DeviceSessionCapture
        A sealed ``synthetic_fixture`` capture whose frame digests come from the
        production frame builder.
    """
    rows = int(BoardShim.get_num_rows(CYTON.board_id))
    counter_row = int(BoardShim.get_package_num_channel(CYTON.board_id))
    timestamp_row = int(BoardShim.get_timestamp_channel(CYTON.board_id))
    eeg_rows = [int(row) for row in BoardShim.get_eeg_channels(CYTON.board_id)]
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=counter_row)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=0)
    blocks = seconds * RATE_HZ // BLOCK_SAMPLES
    for block_index in range(blocks):
        samples = np.arange(block_index * BLOCK_SAMPLES, (block_index + 1) * BLOCK_SAMPLES)
        block = np.zeros((rows, BLOCK_SAMPLES))
        block[counter_row] = samples % 256
        levels = np.where(samples % (2 * HALF_PERIOD_SAMPLES) < HALF_PERIOD_SAMPLES, -1.0, 1.0)
        block[eeg_rows] = levels * TEST_LEVEL_UV
        block[timestamp_row] = 1_796_334_000.0 + samples / RATE_HZ
        sink("default", block, (block_index + 1) * BLOCK_NS)
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=(blocks + 1) * BLOCK_NS)
    draft = _seal(recorder)
    for frame in replay_brainflow_capture(draft, CYTON).frames:
        recorder.add_frame(frame)
    return _seal(recorder)


def _seal(recorder: CaptureRecorder) -> DeviceSessionCapture:
    """Seal the current packets and frame digests with the same synthetic Cyton identity."""
    return recorder.seal(
        capture_id="benchmark.cyton.long",
        target=BenchTarget(
            device_type="openbci_cyton",
            transport="brainflow_local",
            adapter_id="fluctara.brainflow",
            adapter_version="benchmark",
            unit_serial_sha256="sha256:" + hashlib.sha256(b"benchmark-unit").hexdigest(),
            firmware_version="v3.1.2",
            host_os="linux",
            host_os_version="benchmark",
            runtime_id="brainflow",
            runtime_version="benchmark",
            application_version="benchmark",
            site_id="bench.benchmark",
        ),
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.eeg.cyton.test_signal",
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
    )


def measure_stages(text: str, *, samples: int, warmup: int) -> dict[str, Any]:
    """Time every pipeline stage on one capture document.

    Parameters
    ----------
    text : str
        The capture JSON.
    samples : int
        Retained timings per stage.
    warmup : int
        Untimed runs of the whole pipeline before timing.

    Returns
    -------
    dict[str, Any]
        Per-stage timings in seconds and the evaluated record's outcomes.

    Raises
    ------
    RuntimeError
        When the document is not a capture, its replay does not match, or a
        required check does not pass, so the timed path would not be the full
        evaluation.
    """
    timings: dict[str, list[float]] = {stage: [] for stage in STAGES}
    verdict = ""
    for run in range(warmup + samples):
        laps = _Laps(timings, measured=run >= warmup)
        capture = _capture(text)
        laps.lap("parse_capture")
        replay = replay_brainflow_capture(capture, CYTON)
        laps.lap("replay")
        receipt = replay_conformance_receipt(capture, replay)
        laps.lap("receipt")
        record = evaluate_capture(
            capture,
            info=CYTON,
            replay=replay,
            receipt=receipt,
            record_id="benchmark.record",
            operator_id="benchmark",
            evaluator_version="benchmark",
            evaluated_at_utc_us=1_796_334_700_000_000,
            limitations=("Deterministic synthetic benchmark session.",),
        )
        laps.lap("evaluate")
        record_text = canonical_device_bench_json(record)
        laps.restart()
        parse_device_bench_contract(record_text)
        laps.lap("parse_record")
        if not replay.matches or not receipt.passed:
            raise RuntimeError("replay of the benchmark capture did not match")
        if any(
            check.required and check.outcome is not CheckOutcome.PASS for check in record.checks
        ):
            raise RuntimeError("a required check did not pass; the timed path is incomplete")
        verdict = record.verdict.value
    return {
        "stages": {stage: _summary(values) for stage, values in timings.items()},
        "record_verdict": verdict,
    }


class _Laps:
    """Consecutive stage timings of one pipeline run."""

    def __init__(self, timings: dict[str, list[float]], *, measured: bool) -> None:
        """Start the timer for a warmup or a measured pass over the same capture."""
        self._timings = timings
        self._measured = measured
        self._started = time.perf_counter_ns()

    def lap(self, stage: str) -> None:
        """Record elapsed seconds outside warmup and start timing the next stage."""
        now = time.perf_counter_ns()
        if self._measured:
            self._timings[stage].append((now - self._started) / 1e9)
        self._started = now

    def restart(self) -> None:
        """Exclude intervening setup, such as serialising a record before parsing it."""
        self._started = time.perf_counter_ns()


def rust_estimates(criterion_dir: Path) -> dict[str, Any]:
    """Read the Rust ``device_bench`` criterion estimates measured on the same capture.

    Parameters
    ----------
    criterion_dir : Path
        Criterion's output directory (``$CARGO_TARGET_DIR/criterion``).
        Reading a missing estimate raises ``FileNotFoundError``. The long
        capture requires ``FLUCTARA_BENCH_CAPTURE`` to name the file when
        running the Rust benchmark.

    Returns
    -------
    dict[str, Any]
        Median and mean point estimates in seconds per case.
    """
    cases: dict[str, Any] = {}
    for case in RUST_CASES:
        path = criterion_dir / "device_bench_validate" / case / "new" / "estimates.json"
        estimates = json.loads(path.read_text(encoding="utf-8"))
        cases[case] = {
            "median_s": estimates["median"]["point_estimate"] / 1e9,
            "mean_s": estimates["mean"]["point_estimate"] / 1e9,
        }
    return cases


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``write-capture`` or ``measure``.

    Parameters
    ----------
    argv : Sequence[str] | None
        Command-line arguments. ``None`` reads ``sys.argv``.

    Returns
    -------
    int
        Zero on success.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write-capture", help="Write the deterministic long capture")
    write.add_argument("--seconds", type=positive_int, default=600)
    write.add_argument("--output", type=Path, required=True)
    measure = commands.add_parser("measure", help="Time the pipeline on a capture")
    measure.add_argument("--capture", type=Path, required=True)
    measure.add_argument("--samples", type=positive_int, default=5)
    measure.add_argument("--warmup", type=int, default=1, choices=range(0, 11))
    measure.add_argument("--isolation", required=True, help="How the cores were isolated")
    measure.add_argument("--rust-criterion", type=Path, help="Criterion output directory")
    measure.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    BoardShim.disable_board_logger()

    if args.command == "write-capture":
        capture = synthetic_cyton_capture(args.seconds)
        args.output.write_text(canonical_device_bench_json(capture) + "\n", encoding="utf-8")
        print(f"{args.output}: {len(capture.packets)} blocks, {capture.capture_sha256}")
        return 0

    text, capture_bytes = _read_capture(args.capture)
    capture = _capture(text)
    load_before = list(os.getloadavg())
    python = measure_stages(text, samples=args.samples, warmup=args.warmup)
    load_after = list(os.getloadavg())
    result = {
        "measured_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "processor": _processor(),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "brainflow": _distribution_version("brainflow"),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "isolation": args.isolation,
        "load_before": load_before,
        "load_after": load_after,
        "source_revision": _git("rev-parse", "HEAD"),
        "source_tree_clean": _git("status", "--porcelain", "--untracked-files=no") == "",
        "source_sha256": {name: _file_digest(ROOT / name) for name in SOURCES},
        "workload": {
            "seconds": len(capture.packets) * BLOCK_SAMPLES // RATE_HZ,
            "blocks": len(capture.packets),
            "samples": len(capture.packets) * BLOCK_SAMPLES,
            "capture_bytes": capture_bytes,
            "capture_sha256": capture.capture_sha256,
        },
        "samples_per_stage": args.samples,
        "warmup_runs": args.warmup,
        "method": (
            "perf_counter_ns around each real call; the whole pipeline runs once per sample, "
            "stages in operator order; allocations included; Rust estimates are criterion medians "
            "of parse-and-validate on the same capture file and the shared fixtures"
        ),
        "limitations": (
            "One host, no confidence interval, no service capacity or latency claim; the "
            "capture is synthetic and ideal, so every required check passes and the verdict "
            "is incomplete by authority; BrainFlow parsing of a live board is not timed"
        ),
        "python_results": python,
    }
    if args.rust_criterion is not None:
        result["rust_results"] = rust_estimates(args.rust_criterion)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for stage, summary in python["stages"].items():
        print(f"{stage:<14} median {summary['median_s'] * 1e3:10.2f} ms")
    return 0


def _read_capture(path: Path) -> tuple[str, int]:
    """Decode and count the same input bytes before any newline conversion."""
    data = path.read_bytes()
    return data.decode("utf-8"), len(data)


def _capture(text: str) -> DeviceSessionCapture:
    """Validate the contract and reject inventory or record JSON supplied as a capture."""
    capture = parse_device_bench_contract(text)
    if not isinstance(capture, DeviceSessionCapture):
        raise RuntimeError("the benchmark input is not a device session capture")
    return capture


def _summary(values: list[float]) -> dict[str, Any]:
    """Keep each observation alongside the median, extrema and uncertainty of the mean."""
    return {
        "samples_s": values,
        "median_s": statistics.median(values),
        "uncertainty_s": mean_uncertainty(values),
        "min_s": min(values),
        "max_s": max(values),
    }


def _processor() -> str:
    """Read the CPU model when present, falling back to the machine architecture."""
    lines = Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
    names = [line.split(":", 1)[1].strip() for line in lines if line.startswith("model name")]
    return names[0] if names else platform.machine()


def _distribution_version(name: str) -> str:
    """Report the installed distribution version used for this measurement."""
    from importlib.metadata import version

    return version(name)


def _git(*arguments: str) -> str:
    """Query the benchmark checkout even when launched from another directory."""
    return subprocess.run(
        ["git", *arguments], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _file_digest(path: Path) -> str:
    """Identify the exact source bytes used for this stage, including local edits."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    sys.exit(main())
