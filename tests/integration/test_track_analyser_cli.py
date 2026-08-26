# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local Track Analyser CLI Integration Tests
"""Exercise the upload-free analyser through its real process boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]  # no type data

from fluctara.audio.synthesizer import stereo_to_wav_bytes

ROOT = Path(__file__).parents[2]
CLI = ROOT / "tools/track_analyser.py"
SCHEMA = ROOT / "schemas/fluctara.track-analysis-report.v1.schema.json"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, str(CLI), *arguments],
        cwd=ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def _track(path: Path) -> Path:
    sample_rate_hz = 48_000
    time = np.arange(sample_rate_hz * 2, dtype=np.float64) / sample_rate_hz
    signal = (0.2 * np.sin(2.0 * np.pi * 220.0 * time)).astype(np.float32)
    path.write_bytes(stereo_to_wav_bytes(signal, signal, sample_rate_hz, 16))
    return path


def test_cli_emits_accessible_schema_valid_local_report(tmp_path: Path) -> None:
    track = _track(tmp_path / "private-track.wav")
    text_result = _run(str(track), "--seam-frame", "48000")
    assert text_result.returncode == 0, text_result.stderr
    assert "FLUCTARA local track analysis" in text_result.stdout
    assert "Integrated loudness:" in text_result.stdout
    assert "Effective limits:" in text_result.stdout
    assert "Interpretation limits:" in text_result.stdout
    assert "therapeutic quality" in text_result.stdout
    assert "private-track.wav" not in text_result.stdout
    assert str(tmp_path) not in text_result.stdout

    result = _run(str(track), "--seam-frame", "48000", "--output-format", "json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(report)
    assert report["metrics"]["seams"][0][0]["boundary_frame"] == 48_000
    assert report["privacy"]["processing"] == "local_only"
    assert report["privacy"]["network_requests"] == 0
    assert "private-track.wav" not in result.stdout
    assert str(tmp_path) not in result.stdout


def test_cli_reports_closed_failures_without_emitting_a_report(tmp_path: Path) -> None:
    track = _track(tmp_path / "bounded.wav")
    too_small = _run(str(track), "--max-file-bytes", "44")
    assert too_small.returncode == 2
    assert too_small.stdout == ""
    assert "empty or exceeds max_file_bytes" in too_small.stderr

    revocations = tmp_path / "revocations.json"
    revocations.write_text("{}")
    unpaired = _run(str(track), "--revocations", str(revocations))
    assert unpaired.returncode == 2
    assert "revocations require an authenticated reference" in unpaired.stderr

    array = tmp_path / "reference-array.json"
    array.write_text("[]")
    wrong_shape = _run(str(track), "--reference", str(array))
    assert wrong_shape.returncode == 2
    assert "must contain a JSON object" in wrong_shape.stderr

    malformed = tmp_path / "reference-malformed.json"
    malformed.write_text("{")
    invalid_json = _run(str(track), "--reference", str(malformed))
    assert invalid_json.returncode == 2
    assert "Expecting property name" in invalid_json.stderr
