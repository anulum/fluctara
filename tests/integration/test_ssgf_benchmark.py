# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real SSGF benchmark command contract
"""Exercise real Git/native benchmark inputs, measured receipts and CLI admission."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from benchmarks.benchmark_ssgf import main

_BASELINE = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def test_real_comparison_records_all_operations_and_actual_source(tmp_path: Path) -> None:
    """Measure real entry points with their owning native source provenance.

    Parameters
    ----------
    tmp_path : Path
        Isolated output directory supplied by pytest.

    Returns
    -------
    None
        The actual receipt identifies the decoder and loss implementation.
    """
    output = tmp_path / "comparison.json"
    if importlib.util.find_spec("fluctara_engine") is None:
        with pytest.raises(ModuleNotFoundError) as unavailable:
            main(
                [
                    "--baseline-revision",
                    _BASELINE,
                    "--output",
                    str(output),
                    "--samples",
                    "2",
                    "--warmup",
                    "1",
                ]
            )
        assert unavailable.value.name == "fluctara_engine"
        assert not output.exists()
        return
    assert (
        main(
            [
                "--baseline-revision",
                _BASELINE,
                "--output",
                str(output),
                "--samples",
                "2",
                "--warmup",
                "1",
            ]
        )
        == 0
    )
    receipt = json.loads(output.read_text())
    assert receipt["baseline_revision"] == _BASELINE
    source = subprocess.check_output(
        [
            "git",
            "show",
            f"{_BASELINE}:src/fluctara/scpn/ssgf.py",
        ]
    )
    assert receipt["baseline_wrapper_sha256"] == hashlib.sha256(source).hexdigest()
    assert receipt["native_artifacts_sha256"]
    for owner in ("decoder.rs", "costs.rs"):
        relative = f"fluctara-rs/crates/fluctara-ssgf/src/{owner}"
        assert (
            receipt["source_sha256"][relative]
            == hashlib.sha256(Path(relative).read_bytes()).hexdigest()
        )
    assert "same loaded native kernel" in receipt["limitations"]
    assert receipt["cpu_affinity"]
    assert "host" not in receipt
    assert receipt["warmup_samples_per_operation"] == 1
    expected = {
        f"{operation}/{implementation}"
        for operation in ("init", "step_1", "step_5", "step_100", "audio", "step_audio_5")
        for implementation in ("before", "current", "native")
    }
    assert set(receipt["results"]) == expected
    for measurement in receipt["results"].values():
        assert measurement["samples"] == 2
        assert 0 < measurement["min_us"] <= measurement["median_us"]
        assert measurement["median_us"] <= measurement["p95_us"] <= measurement["max_us"]


@pytest.mark.parametrize("value", ["0", "-1", "fraction"])
def test_invalid_cli_samples_do_not_create_a_result(tmp_path: Path, value: str) -> None:
    """Invalid sample counts are rejected before a measurement receipt can be written."""
    output = tmp_path / "refused.json"
    with pytest.raises(SystemExit) as refused:
        main(["--baseline-revision", _BASELINE, "--output", str(output), "--samples", value])
    assert refused.value.code == 2
    assert not output.exists()


def test_script_entry_runs_the_default_measurement_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The script measures default counts or refuses actual native absence without a receipt."""
    script = Path(__file__).resolve().parents[2] / "benchmarks/benchmark_ssgf.py"
    output = tmp_path / "default-counts.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(script),
            "--baseline-revision",
            _BASELINE,
            "--output",
            str(output),
            "--warmup",
            "0",
        ],
    )
    if importlib.util.find_spec("fluctara_engine") is None:
        with pytest.raises(ModuleNotFoundError) as unavailable:
            runpy.run_path(str(script), run_name="__main__")
        assert unavailable.value.name == "fluctara_engine"
        assert not output.exists()
        return
    with pytest.raises(SystemExit) as completed:
        runpy.run_path(str(script), run_name="__main__")
    assert completed.value.code == 0
    receipt = json.loads(output.read_text())
    assert receipt["results"]["init/current"]["samples"] == 250
    assert receipt["results"]["step_100/current"]["samples"] == 40
    assert receipt["results"]["audio/native"]["samples"] == 500
