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
import runpy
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


def test_the_module_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The module runs as a script."""
    output = tmp_path / "script.json"
    monkeypatch.setattr(
        sys, "argv", ["benchmark", "write-capture", "--seconds", "1", "--output", str(output)]
    )
    monkeypatch.delitem(sys.modules, "benchmarks.benchmark_device_bench", raising=False)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("benchmarks.benchmark_device_bench", run_name="__main__")
    assert exc.value.code == 0
    assert output.exists()
