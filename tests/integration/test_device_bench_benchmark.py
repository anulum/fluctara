# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device bench benchmark harness tests
"""Run the device bench benchmark on short real captures and check its receipt."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from benchmarks.benchmark_device_bench import (
    RUST_CASES,
    SOURCES,
    STAGES,
    main,
    measure_stages,
    synthetic_cyton_capture,
)

from fluctara.contracts.device_bench import ZERO_DIGEST, canonical_device_bench_json
from tests.device_python import run_device_python


def _write(tmp_path: Path, seconds: int) -> Path:
    path = tmp_path / f"capture-{seconds}s.json"
    assert main(["write-capture", "--seconds", str(seconds), "--output", str(path)]) == 0
    return path


def _measure(capture: Path, output: Path, *extra: str) -> int:
    return main(
        [
            "measure",
            "--capture",
            str(capture),
            "--samples",
            "1",
            "--warmup",
            "0",
            "--isolation",
            "pytest; no reserved cores",
            "--output",
            str(output),
            *extra,
        ]
    )


def test_the_receipt_times_every_stage_of_a_full_evaluation(tmp_path: Path) -> None:
    """The receipt times every stage of a full evaluation and identifies its sources."""
    capture = _write(tmp_path, 3)
    output = tmp_path / "result.json"
    assert _measure(capture, output, "--warmup", "1") == 0
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["warmup_runs"] == 1
    assert set(result["python_results"]["stages"]) == set(STAGES)
    for summary in result["python_results"]["stages"].values():
        assert len(summary["samples_s"]) == 1
        assert summary["median_s"] > 0
    assert result["python_results"]["record_verdict"] == "incomplete"
    assert result["workload"]["blocks"] == 75
    assert result["workload"]["samples"] == 750
    assert set(result["source_sha256"]) == set(SOURCES)
    assert "rust_results" not in result


@pytest.mark.parametrize("indent", [None, 2])
def test_workload_counts_the_original_capture_bytes(tmp_path: Path, indent: int | None) -> None:
    """Changing JSON whitespace must affect file size but preserve the sealed capture."""
    capture = _write(tmp_path, 3)
    document = json.loads(capture.read_bytes())
    payload = (json.dumps(document, indent=indent) + "\n").replace("\n", "\r\n").encode("utf-8")
    capture.write_bytes(payload)
    output = tmp_path / "receipt.json"
    assert _measure(capture, output) == 0
    workload = json.loads(output.read_bytes())["workload"]
    assert workload["capture_bytes"] == len(payload)
    assert workload["capture_sha256"] == document["capture_sha256"]
    assert capture.read_bytes() == payload


def test_undecodable_capture_is_rejected_before_a_receipt(tmp_path: Path) -> None:
    """Require UTF-8 even when the file starts with a complete capture."""
    capture = _write(tmp_path, 3)
    with capture.open("ab") as stream:
        stream.write(b"\xff")
    output = tmp_path / "receipt.json"
    with pytest.raises(UnicodeDecodeError):
        _measure(capture, output)
    assert not output.exists()


def test_rust_criterion_estimates_are_merged_in_seconds(tmp_path: Path) -> None:
    """Rust criterion estimates are merged in seconds."""
    criterion = tmp_path / "criterion"
    for index, case in enumerate(RUST_CASES, start=1):
        estimates = criterion / "device_bench_validate" / case / "new" / "estimates.json"
        estimates.parent.mkdir(parents=True)
        estimates.write_text(
            json.dumps(
                {"median": {"point_estimate": index * 1e6}, "mean": {"point_estimate": 2e6}}
            ),
            encoding="utf-8",
        )
    output = tmp_path / "result.json"
    assert _measure(_write(tmp_path, 3), output, "--rust-criterion", str(criterion)) == 0
    rust = json.loads(output.read_text(encoding="utf-8"))["rust_results"]
    assert rust["capture_fixture"] == {"median_s": 0.001, "mean_s": 0.002}
    assert rust["long_capture"]["median_s"] == 0.004

    (criterion / "device_bench_validate" / "long_capture" / "new" / "estimates.json").unlink()
    with pytest.raises(FileNotFoundError):
        _measure(_write(tmp_path, 4), tmp_path / "again.json", "--rust-criterion", str(criterion))


def test_a_workload_that_skips_part_of_the_evaluation_is_refused(tmp_path: Path) -> None:
    """A workload that skips part of the evaluation is refused."""
    # One second holds fewer than two test-signal periods, so a required check
    # stays unmeasured and the timed path would not be the full evaluation.
    short = canonical_device_bench_json(synthetic_cyton_capture(1))
    with pytest.raises(RuntimeError, match="required check did not pass"):
        measure_stages(short, samples=1, warmup=0)

    payload = synthetic_cyton_capture(3).model_dump(mode="json", by_alias=True)
    raw = bytearray(base64.b64decode(payload["packets"][2]["payload_b64"]))
    raw[8 * 10 + 1] ^= 0x01
    payload["packets"][2]["payload_b64"] = base64.b64encode(bytes(raw)).decode()
    payload["capture_sha256"] = ZERO_DIGEST
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    with pytest.raises(RuntimeError, match="did not match"):
        measure_stages(json.dumps(payload), samples=1, warmup=0)


def test_bad_inputs_are_refused_before_any_timing(tmp_path: Path) -> None:
    """Bad inputs are refused before any timing."""
    record = Path("tests/fixtures/device_bench_record_v1.json")
    with pytest.raises(RuntimeError, match="not a device session capture"):
        _measure(record, tmp_path / "result.json")
    for bad in ("0", "-2", "many"):
        with pytest.raises(SystemExit) as exc:
            main(["write-capture", "--seconds", bad, "--output", str(tmp_path / "x.json")])
        assert exc.value.code == 2
    assert not (tmp_path / "x.json").exists()


def _run_command(*arguments: str) -> str:
    """Launch the public module in a separate interpreter with the test installation."""
    result = run_device_python(
        "-m",
        "benchmarks.benchmark_device_bench",
        *arguments,
        pythonpath=os.pathsep.join(str(Path(entry).resolve()) for entry in sys.path),
    )
    return result.stdout


def test_the_module_runs_as_a_script(tmp_path: Path) -> None:
    """Check the one-second command's canonical bytes, packet count and digest."""
    output = tmp_path / "one second.json"
    text = _run_command("write-capture", "--seconds", "1", "--output", str(output))
    capture = synthetic_cyton_capture(1)
    assert output.read_bytes() == (canonical_device_bench_json(capture) + "\n").encode("utf-8")
    assert text.strip() == f"{output}: 25 blocks, {capture.capture_sha256}"


def test_measure_command_reports_the_input_and_all_stage_medians(tmp_path: Path) -> None:
    """Check the printed medians against the receipt from the actual CLI pipeline."""
    capture = _write(tmp_path, 3)
    output = tmp_path / "measured stages.json"
    isolation = "pytest with no reserved cores"
    text = _run_command(
        "measure",
        "--capture",
        str(capture),
        "--samples",
        "2",
        "--warmup",
        "1",
        "--isolation",
        isolation,
        "--output",
        str(output),
    )
    receipt = json.loads(output.read_bytes())
    assert receipt["isolation"] == isolation
    assert receipt["processor"] and "host" not in receipt
    assert receipt["samples_per_stage"] == 2
    assert receipt["warmup_runs"] == 1
    assert receipt["workload"] == {
        "seconds": 3,
        "blocks": 75,
        "samples": 750,
        "capture_bytes": capture.stat().st_size,
        "capture_sha256": json.loads(capture.read_bytes())["capture_sha256"],
    }
    assert receipt["source_sha256"] == {
        name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in SOURCES
    }
    results = receipt["python_results"]
    assert results["record_verdict"] == "incomplete"
    assert tuple(results["stages"]) == STAGES
    for stage, line in zip(STAGES, text.splitlines(), strict=True):
        timings = results["stages"][stage]
        first, second = timings["samples_s"]
        assert first > 0 and second > 0
        median = (first + second) / 2
        assert timings["median_s"] == median
        uncertainty = timings["uncertainty_s"]
        assert uncertainty["count"] == 2
        assert uncertainty["mean"] == pytest.approx(median)
        standard = abs(first - second) / 2
        assert uncertainty["standard_uncertainty"] == pytest.approx(standard)
        assert uncertainty["coverage_probability"] == 0.95
        assert uncertainty["coverage_factor"] > 0
        assert uncertainty["expanded_uncertainty"] == pytest.approx(
            standard * uncertainty["coverage_factor"]
        )
        assert line.split() == [stage, "median", f"{median * 1000:.2f}", "ms"]
