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
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode == code, result.stderr
    receipt = json.loads(output.read_text())
    assert receipt["passed"] is (code == 0)
    assert receipt["schema_version"] == f"fluctara.ambient-qualification.v{version}"
    assert receipt["request"]["carrier_pcm_sha256"] == hashlib.sha256(payload).hexdigest()
    assert carrier.read_bytes() == payload
    before = output.read_bytes()
    refused = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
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
        timeout=120,
    )
    assert result.returncode == 2
    assert {
        "request_size": "request exceeds",
        "pcm_size": "byte length",
        "request_schema": "invalid qualification request",
        "digest": "qualification failed",
    }[invalid] in result.stderr
    assert not output.exists()


#: 2.5 s at 48 kHz. A 1.6-Hz beat needs four cycles, which is 120,000 frames
#: exactly; a two-second window would be refused by the observation contract
#: before attestation was ever reached.
ATTESTED_FRAMES = 120_000
ATTESTED_RATE = 48_000
CAPTURE_METADATA = b'{"schemaVersion":"fluctara.browser-plan-capture.v1","plan":"instant-calm"}'


def attested_case(tmp_path: Path, **overrides: object) -> list[str]:
    """Write a coherent window request, carrier, metadata and plan window.

    Returns the CLI argument list. Overrides are applied to the plan window so a
    single defect can be introduced without rebuilding the rest of the case.
    """
    payload = bytes(2 * ATTESTED_FRAMES * 4)
    carrier = tmp_path / "carrier.f32"
    carrier.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    metadata = tmp_path / "capture.json"
    metadata.write_bytes(CAPTURE_METADATA)
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "schema_version": "fluctara.ambient-window-request.v1",
                "source_id": "procedural-gentle-rain",
                "source_version": "1.0.0",
                "sample_rate_hz": ATTESTED_RATE,
                "start_frame": 0,
                "frame_count": ATTESTED_FRAMES,
                "request_id": "cli-attestation",
                "playback_epoch": 0,
                "selection_revision": 0,
                "carrier_pcm_sha256": digest,
                "capture_metadata_sha256": hashlib.sha256(CAPTURE_METADATA).hexdigest(),
                "probes": [
                    {
                        "probe_id": "declared",
                        "kind": "binaural",
                        "carrier_hz": 237.25,
                        "secondary_carrier_hz": 238.85,
                    }
                ],
                "bed_gain_db": -36.0,
            }
        )
    )
    window: dict[str, object] = {
        "schema_version": "fluctara.ambient-plan-window.v1",
        "capture_schema_version": "fluctara.browser-plan-capture.v1",
        "plan_id": "instant-calm",
        "sample_rate_hz": ATTESTED_RATE,
        "context_start_frame": 1024,
        "frame_count": ATTESTED_FRAMES,
        "master_volume": 0.7,
        "worklet_identity": "fluctara-tonal-worklet@1",
        "scenes": [
            {
                "scene_id": "calm-entry",
                "duration_ms": 2500,
                "transition_in_ms": 100,
                "transition_curve": "raised-cosine",
                "body": {
                    "type": "binaural",
                    "carrier_hz": 237.25,
                    "beat_hz": 1.6,
                    "amplitude": 0.31,
                },
            }
        ],
        "occurrences": [
            {
                "scene_index": 0,
                "cycle": 0,
                "window_start_frame": 0,
                "active_frames": ATTESTED_FRAMES,
                "tail_frames": 0,
                "content_start_frame": 0,
                "phase": {
                    "left_rad": 0.0,
                    "right_rad": 0.0,
                    "pulse_rad": 0.0,
                    "left_hz": 0.0,
                    "right_hz": 0.0,
                    "pulse_hz": 0.0,
                },
            }
        ],
        "route": {
            "mode": "stereo-identity",
            "pan": 0.0,
            "matrix": [[1.0, 0.0], [0.0, 1.0]],
            "transport_epoch": 0,
        },
        "origin": {"kind": "start"},
        "pcm_sha256": digest,
        "capture_metadata_sha256": hashlib.sha256(CAPTURE_METADATA).hexdigest(),
    }
    window.update(overrides)
    plan_window = tmp_path / "plan-window.json"
    plan_window.write_text(json.dumps(window))
    return [
        sys.executable,
        str(ROOT / "tools/qualify_ambient_interval.py"),
        "--request",
        str(request),
        "--carrier",
        str(carrier),
        "--output",
        str(tmp_path / "evidence.json"),
        "--capture-metadata",
        str(metadata),
        "--plan-window",
        str(plan_window),
    ]


def run_cli(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the qualification command from the repository root."""
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)


def test_cli_attests_a_window_that_implies_the_declared_probe(tmp_path: Path) -> None:
    """A plan that implies the probe must reach qualification, not be refused first.

    The run may still refuse on the audio itself — the carrier here is silence —
    and that is a different verdict reached later. What this asserts is that no
    attestation refusal was raised, which is what the flag is for.
    """
    result = run_cli(attested_case(tmp_path))
    assert "plan window does not bind" not in result.stderr
    assert "probes not implied" not in result.stderr


def test_cli_refuses_a_probe_the_captured_plan_does_not_imply(tmp_path: Path) -> None:
    """The defect a digest cannot see: intact bytes, a probe from another plan."""
    command = attested_case(
        tmp_path,
        scenes=[
            {
                "scene_id": "other",
                "duration_ms": 2500,
                "transition_in_ms": 100,
                "transition_curve": "raised-cosine",
                "body": {
                    "type": "binaural",
                    "carrier_hz": 400.0,
                    "beat_hz": 10.0,
                    "amplitude": 0.2,
                },
            }
        ],
    )
    result = run_cli(command)
    assert result.returncode == 2
    assert "probes not implied by the captured plan" in result.stderr
    assert "binaural@237.25Hz" in result.stderr
    assert not (tmp_path / "evidence.json").exists()


def test_cli_refuses_a_window_bound_to_other_capture_metadata(tmp_path: Path) -> None:
    """An attestation of the wrong capture must not lend it authority."""
    result = run_cli(attested_case(tmp_path, capture_metadata_sha256="1" * 64))
    assert result.returncode == 2
    assert "does not bind the supplied capture metadata" in result.stderr


def test_cli_refuses_a_window_bound_to_other_audio(tmp_path: Path) -> None:
    """Correct metadata does not license a different carrier."""
    result = run_cli(attested_case(tmp_path, pcm_sha256="2" * 64))
    assert result.returncode == 2
    assert "does not bind the requested carrier" in result.stderr


def test_cli_refuses_an_unreadable_plan_window(tmp_path: Path) -> None:
    """A malformed attestation is refused rather than partially believed."""
    command = attested_case(tmp_path)
    Path(command[-1]).write_text("{}")
    result = run_cli(command)
    assert result.returncode == 2
    assert "invalid plan window" in result.stderr


def test_cli_refuses_an_oversized_plan_window(tmp_path: Path) -> None:
    """Bounded input, like every other file this command reads."""
    command = attested_case(tmp_path)
    Path(command[-1]).write_text(" " * 65_537)
    result = run_cli(command)
    assert result.returncode == 2
    assert "plan window exceeds 65536 bytes" in result.stderr


def test_cli_requires_capture_metadata_to_attest(tmp_path: Path) -> None:
    """There is nothing to bind the window to without the capture it describes."""
    command = attested_case(tmp_path)
    result = run_cli(command[:8] + command[10:])
    assert result.returncode == 2
    assert "requires --capture-metadata" in result.stderr


def test_cli_rejects_a_plan_window_on_a_non_window_request(tmp_path: Path) -> None:
    """The single-interval request declares no probes, so there is nothing to attest.

    Version 2 rather than 1 because version 1 caps the window at two seconds and
    this case shares the 2.5-second carrier; the point is the request family, not
    its duration limit.
    """
    command = attested_case(tmp_path)
    request = Path(command[3])
    body = json.loads(request.read_text())
    request.write_text(
        json.dumps(
            {
                **{
                    key: value
                    for key, value in body.items()
                    if key not in ("probes", "schema_version", "capture_metadata_sha256")
                },
                "schema_version": "fluctara.ambient-qualification-request.v2",
                "carrier_kind": "binaural",
                "carrier_hz": 237.25,
                "secondary_carrier_hz": 238.85,
            }
        )
    )
    result = run_cli(command)
    assert result.returncode == 2
    assert "applies only to an aggregate window request" in result.stderr
