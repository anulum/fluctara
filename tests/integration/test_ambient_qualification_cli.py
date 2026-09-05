# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Captured-carrier qualification command integration
"""Run the real CLI, native mixer, bounded file input and evidence output."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from tools.qualify_ambient_interval import main

from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("amplitude,code,version", [(0.2, 0, 1), (0.9, 2, 1), (0.2, 0, 2)])
def test_cli_records_native_pass_or_bed_refusal(
    tmp_path: Path, amplitude: float, code: int, version: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fluctara_engine")
    duration = 2 if version == 1 else 2.5
    pcm = np.asarray(
        AudioSynthesizer(48000).binaural(BinauralParams(amplitude=amplitude), duration)
    )
    payload = pcm.astype("<f4").tobytes()
    carrier = tmp_path / "carrier.f32"
    carrier.write_bytes(payload)
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "schema_version": f"fluctara.ambient-qualification-request.v{version}",
                "source_id": "procedural-gentle-rain",
                "source_version": "1.0.0",
                "sample_rate_hz": 48000,
                "start_frame": 0,
                "frame_count": int(48000 * duration),
                "request_id": "cli-capture",
                "playback_epoch": 0,
                "selection_revision": 0,
                "carrier_pcm_sha256": hashlib.sha256(payload).hexdigest(),
                "carrier_kind": "binaural",
                "carrier_hz": 400.0,
                "secondary_carrier_hz": 410.0,
                "bed_gain_db": -36.0,
            }
        )
    )
    output = tmp_path / "evidence.json"
    command = [
        sys.executable,
        str(ROOT / "tools/qualify_ambient_interval.py"),
        "--request",
        str(request),
        "--carrier",
        str(carrier),
        "--output",
        str(output),
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == code, result.stderr
    receipt = json.loads(output.read_text())
    assert receipt["passed"] is (code == 0)
    assert receipt["schema_version"] == f"fluctara.ambient-qualification.v{version}"
    assert receipt["request"]["carrier_pcm_sha256"] == hashlib.sha256(payload).hexdigest()
    assert carrier.read_bytes() == payload
    before = output.read_bytes()
    refused = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert refused.returncode == 2 and "must not be overwritten" in refused.stderr
    assert output.read_bytes() == before
    direct_output = tmp_path / "direct-evidence.json"
    monkeypatch.setattr(sys, "argv", [*command[1:-1], str(direct_output)])
    assert main() == code
    assert json.loads(direct_output.read_text()) == receipt


@pytest.mark.parametrize("invalid", ["request_size", "pcm_size", "request_schema", "digest"])
def test_cli_rejects_oversized_input_before_output(tmp_path: Path, invalid: str) -> None:
    request = tmp_path / "request.json"
    carrier = tmp_path / "carrier.f32"
    output = tmp_path / "evidence.json"
    carrier.write_bytes(b"invalid")
    request.write_text(
        " " * 65537
        if invalid == "request_size"
        else json.dumps(
            {
                "schema_version": "fluctara.ambient-qualification-request.v1",
                "source_id": "procedural-gentle-rain",
                "source_version": "1.0.0",
                "sample_rate_hz": 48000,
                "start_frame": 0,
                "frame_count": 96000,
                "request_id": "cli-capture",
                "playback_epoch": 0,
                "selection_revision": 0,
                "carrier_pcm_sha256": "0" * 64,
                "carrier_kind": "binaural",
                "carrier_hz": 400.0,
                "secondary_carrier_hz": 410.0,
            }
        )
    )
    if invalid == "request_schema":
        request.write_text("{}")
    if invalid == "digest":
        carrier.write_bytes(bytes(2 * 96000 * 4))
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/qualify_ambient_interval.py"),
            "--request",
            str(request),
            "--carrier",
            str(carrier),
            "--output",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert {
        "request_size": "request exceeds",
        "pcm_size": "byte length",
        "request_schema": "invalid qualification request",
        "digest": "qualification failed",
    }[invalid] in result.stderr
    assert not output.exists()
