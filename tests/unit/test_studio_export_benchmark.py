# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual Studio stream benchmark and receipt qualification
"""Exercise public measurements, finite CLI inputs and retained output integrity."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from benchmarks.benchmark_studio_exports import main, measure_studio_stream_cost

from fluctara.studio.export_streams import TonalStream


@pytest.mark.parametrize("repeats", [-1, 0, 21, True])
def test_benchmark_refuses_invalid_repeats(repeats: int) -> None:
    """Refuse ambiguous or out-of-budget counts before running any stream."""
    with pytest.raises(ValueError, match="one to twenty repeats"):
        measure_studio_stream_cost(repeats=repeats, frames=128)


@pytest.mark.parametrize("frames", [-1, 0, 65537, True])
def test_benchmark_refuses_invalid_frames(frames: int) -> None:
    """Refuse invalid allocation bounds before native or reference generation."""
    with pytest.raises(ValueError, match="one to 65536 frames"):
        measure_studio_stream_cost(repeats=1, frames=frames)


def test_actual_cli_measures_all_lanes_and_preserves_existing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measure actual streams through the CLI and retain an existing receipt verbatim."""
    output = tmp_path / "comparison.json"
    script = Path(__file__).parents[2] / "benchmarks/benchmark_studio_exports.py"
    monkeypatch.setattr(
        sys, "argv", [str(script), "--output", str(output), "--repeats", "1", "--frames", "128"]
    )
    with pytest.raises(SystemExit) as completed:
        runpy.run_path(str(script), run_name="__main__")
    assert completed.value.code == 0
    original = output.read_bytes()
    receipt = json.loads(original)
    assert receipt["renderer"]["toolchain"]["native"] == "studio-streams.v1"
    records = receipt["results"]
    assert len(records) == 18
    assert {row["lane"] for row in records} == {"native", "python"}
    for name in {row["case"] for row in records}:
        lanes = [row for row in records if row["case"] == name]
        assert len(lanes) == 2 and lanes[0]["pcm_sha256"] == lanes[1]["pcm_sha256"]
    for row in records:
        assert row["frames"] == 128 and row["channels"] == 2
        assert len(row["elapsed_ns"]) == 1 and row["elapsed_ns"][0] > 0
        assert row["min_ns"] == row["median_ns"] == row["max_ns"]
    with pytest.raises(FileExistsError):
        main()
    assert output.read_bytes() == original
    monkeypatch.setattr(sys, "argv", [str(script), "--output", "relative.json"])
    with pytest.raises(SystemExit) as refused:
        main()
    assert refused.value.code == 2
    assert not Path("relative.json").exists()


def test_actual_generation_then_changed_pcm_refuses_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Detect altered measured samples after genuine native generation, before a receipt."""
    actual = TonalStream.generate
    calls = 0

    def damaged(stream: TonalStream, frames: int) -> npt.NDArray[np.float32]:
        """Change one completed native measurement while retaining the actual stream call."""
        nonlocal calls
        samples = actual(stream, frames)
        calls += 1
        if calls == 2:
            samples[0, -1] += np.float32(0.01)
        return samples

    monkeypatch.setattr(TonalStream, "generate", damaged)
    with pytest.raises(RuntimeError, match="different PCM"):
        measure_studio_stream_cost(repeats=1, frames=128)
    assert calls == 4
