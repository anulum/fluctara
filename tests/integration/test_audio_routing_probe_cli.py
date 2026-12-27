# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physical Audio Routing Probe Integration Tests
"""Real subprocess inventory, capture, playback, receipt and CLI journeys."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier
from typing import Any, cast

import pytest

import fluctara.ops.audio_routing_probe as routing_probe
from fluctara.cli import main
from fluctara.contracts.audio_routing import (
    AudioRoutingEnvelope,
    AudioRoutingPlan,
    RouteExpectation,
    RoutingThresholds,
)
from fluctara.ops.audio_routing_probe import (
    AudioRoutingProbeError,
    audio_routing_toolchain_sha256,
    discover_pipewire_inventory,
    load_audio_routing_plan,
    run_audio_routing_probe,
    verify_audio_routing_envelope,
)


def _plan(**updates: object) -> AudioRoutingPlan:
    payload: dict[str, object] = {
        "schema_version": "fluctara.audio-routing-plan.v1",
        "plan_id": "subprocess-probe",
        "setup_id": "fixture",
        "playback_node": "fixture.output",
        "capture_node": "fixture.input",
        "sample_rate": 48_000,
        "playback_channels": 2,
        "capture_channels": 2,
        "routes": (
            RouteExpectation(
                output_channel=0,
                capture_channel=0,
                physical_output_id="speaker-left",
                physical_capture_id="loopback-left",
            ),
            RouteExpectation(
                output_channel=1,
                capture_channel=1,
                physical_output_id="speaker-right",
                physical_capture_id="loopback-right",
            ),
        ),
        "mode": "exclusive",
        "measurement_authority": "digital_loopback",
        "probe_level_dbfs": -36.0,
        "probe_frames": 2_048,
        "gap_frames": 8_192,
        "pre_roll_frames": 1_024,
        "tail_frames": 1_024,
        "launch_uncertainty_frames": 1_024,
        "thresholds": RoutingThresholds(
            maximum_round_trip_latency_ms=100.0,
            maximum_channel_skew_ms=2.0,
            maximum_gain_spread_db=1.0,
            minimum_route_gain_db=-40.0,
            minimum_route_snr_db=40.0,
            minimum_crosstalk_rejection_db=50.0,
            minimum_headroom_db=20.0,
        ),
        "fallback": "stop_and_report",
    }
    payload.update(updates)
    return AudioRoutingPlan.model_validate(payload)


def _node(node_id: int, name: str, stream: str, channels: int) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": "PipeWire:Interface:Node",
        "info": {
            "props": {
                "node.name": name,
                "node.description": "Fixture Multichannel",
                "object.serial": node_id + 1_000,
                "alsa.long_card_name": "Fixture USB Audio",
                "alsa.driver_name": "snd_usb_audio",
                "alsa.resolution_bits": 32,
                "audio.channels": channels,
                "audio.position": ",".join(f"AUX{index}" for index in range(channels)),
                "api.alsa.pcm.stream": stream,
            },
            "params": {
                "EnumFormat": [
                    {
                        "mediaType": "audio",
                        "mediaSubtype": "raw",
                        "format": "F32LE",
                        "rate": 48_000,
                        "channels": channels,
                    }
                ]
            },
        },
    }


def _dump(*, link_state: str | None = None) -> list[dict[str, Any]]:
    records = [_node(10, "fixture.output", "playback", 2), _node(20, "fixture.input", "capture", 2)]
    if link_state is not None:
        records.append(
            {
                "id": 30,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": link_state,
                    "props": {"link.input.node": 10, "link.output.node": 99},
                },
            }
        )
    return records


def _executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _install_fake_pipewire(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    records: object | None = None,
    playback_exit: int = 0,
    recorder_mode: str = "capture",
) -> Path:
    binary = tmp_path / "bin"
    binary.mkdir()
    dump_payload = json.dumps(_dump() if records is None else records)
    _executable(
        binary / "pw-dump",
        f"""#!{sys.executable}
import sys
if '--version' in sys.argv:
    print('pw-dump fixture 1.0')
else:
    print({dump_payload!r})
""",
    )
    _executable(
        binary / "pw-play",
        f"""#!{sys.executable}
import sys
if '--version' in sys.argv:
    print('pw-play fixture 1.0')
    raise SystemExit(0)
from pathlib import Path
import numpy as np
import soundfile as sf
stimulus_path = Path(sys.argv[-1])
capture_path = stimulus_path.with_name('capture.wav')
prefix, rate = sf.read(capture_path, dtype='float64', always_2d=True)
stimulus, _ = sf.read(stimulus_path, dtype='float64', always_2d=True)
sf.write(capture_path, np.vstack((prefix, stimulus)), rate, format='WAV', subtype='FLOAT')
raise SystemExit({playback_exit})
""",
    )
    if recorder_mode == "capture":
        recorder_body = """
import signal
import sys
import time
from pathlib import Path
import numpy as np
import soundfile as sf
if '--version' in sys.argv:
    print('pw-record fixture 1.0')
    raise SystemExit(0)
capture = Path(sys.argv[-1])
rate = 48000
prefix = np.zeros((4096, 2), dtype=np.float64)
sf.write(capture, prefix, rate, format='WAV', subtype='FLOAT')
signal.signal(signal.SIGINT, lambda *_: raise_exit())
def raise_exit():
    raise SystemExit(0)
while True:
    time.sleep(0.02)
"""
    elif recorder_mode == "stop":
        recorder_body = """
import sys
if '--version' in sys.argv:
    print('pw-record fixture 1.0')
raise SystemExit(1)
"""
    else:
        recorder_body = """
import sys
if '--version' in sys.argv:
    print('pw-record fixture 1.0')
else:
    open(sys.argv[-1], 'wb').write(b'not-a-wave' * 8)
    import time
    time.sleep(10)
"""
    _executable(binary / "pw-record", f"#!{sys.executable}\n{recorder_body}")
    monkeypatch.setenv("PATH", str(binary))
    return binary


def _write_plan(path: Path, plan: AudioRoutingPlan) -> None:
    path.write_text(plan.model_dump_json(indent=2) + "\n", encoding="utf-8")


def test_real_subprocess_probe_and_cli_inventory_probe_verify_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    plan = _plan()
    plan_path = tmp_path / "plan.json"
    inventory_path = tmp_path / "inventory.json"
    receipt_path = tmp_path / "receipt.json"
    _write_plan(plan_path, plan)

    assert (
        main(
            [
                "ops",
                "audio-routing-inventory",
                "--plan",
                str(plan_path),
                "--output",
                str(inventory_path),
            ]
        )
        == 0
    )
    inventory = json.loads(inventory_path.read_text())
    assert inventory["playback"]["channels"] == 2
    assert inventory["capture"]["channels"] == 2

    assert (
        main(
            ["ops", "audio-routing-probe", "--plan", str(plan_path), "--receipt", str(receipt_path)]
        )
        == 0
    )
    envelope = AudioRoutingEnvelope.model_validate_json(receipt_path.read_text())
    assert envelope.receipt.passed
    assert len(envelope.receipt.routes) == 2
    assert not envelope.receipt.raw_capture_retained

    assert (
        main(
            [
                "ops",
                "audio-routing-verify",
                "--plan",
                str(plan_path),
                "--receipt",
                str(receipt_path),
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "playback_channels=2 capture_channels=2" in output
    assert "Audio routing probe passed: routes=2" in output
    assert "passed=true" in output


def test_raw_capture_custody_is_explicit_private_and_verified(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    raw = tmp_path / "private" / "capture.wav"
    start = Barrier(2)

    def retain() -> bool:
        """Start both probes together and distinguish a name collision from other errors."""
        start.wait(timeout=120)
        try:
            envelope = run_audio_routing_probe(_plan(retain_raw_capture=True), raw_capture_path=raw)
        except AudioRoutingProbeError as exc:
            assert "already exists" in str(exc)
            return False
        assert envelope.receipt.raw_capture_retained
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(retain) for _ in range(2)]
        assert sorted(attempt.result() for attempt in attempts) == [False, True]
    assert raw.is_file()
    assert stat.S_IMODE(raw.stat().st_mode) == 0o600
    assert list(raw.parent.iterdir()) == [raw]
    recording = raw.read_bytes()
    assert recording.startswith(b"RIFF")
    with pytest.raises(AudioRoutingProbeError, match="already exists"):
        run_audio_routing_probe(_plan(retain_raw_capture=True), raw_capture_path=raw)
    assert raw.read_bytes() == recording

    link = tmp_path / "redirect.wav"
    target = tmp_path / "other.wav"
    link.symlink_to(target)
    with pytest.raises(AudioRoutingProbeError, match="already exists"):
        run_audio_routing_probe(_plan(retain_raw_capture=True), raw_capture_path=link)
    assert link.is_symlink()
    assert not target.exists()


def test_inventory_counts_only_active_distinct_playback_streams(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _dump(link_state="active")
    records.extend(
        [
            {
                "id": 31,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": "running",
                    "props": {"link.input.node": "10", "link.output.node": "99"},
                },
            },
            {
                "id": 32,
                "type": "PipeWire:Interface:Link",
                "info": {
                    "state": "active",
                    "props": {"link.input.node": 999, "link.output.node": 100},
                },
            },
            {
                "id": 33,
                "type": "PipeWire:Interface:Link",
                "info": {"state": "active", "props": {"link.input.node": "bad"}},
            },
            {"id": 34, "type": "unrelated"},
        ]
    )
    _install_fake_pipewire(tmp_path, monkeypatch, records=records)
    inventory = discover_pipewire_inventory(_plan())
    assert inventory.concurrent_playback_streams == 1
    with pytest.raises(AudioRoutingProbeError, match="refuses concurrent"):
        run_audio_routing_probe(_plan())
    assert discover_pipewire_inventory(_plan(mode="shared")).concurrent_playback_streams == 1


@pytest.mark.parametrize(
    ("records", "message"),
    [
        ({"not": "a list"}, "root must be a list"),
        ([], "missing or ambiguous"),
        (_dump() + [_node(11, "fixture.output", "playback", 2)], "missing or ambiguous"),
        (
            [
                {
                    "id": 10,
                    "type": "PipeWire:Interface:Node",
                    "info": {"props": {"node.name": "fixture.output"}},
                },
                _node(20, "fixture.input", "capture", 2),
            ],
            "metadata is incomplete",
        ),
    ],
)
def test_inventory_rejects_invalid_or_ambiguous_nodes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    records: object,
    message: str,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch, records=records)
    with pytest.raises(AudioRoutingProbeError, match=message):
        discover_pipewire_inventory(_plan())


def test_plan_and_envelope_loading_fail_closed(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    with pytest.raises(AudioRoutingProbeError, match="plan is not valid"):
        load_audio_routing_plan(missing)
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}", encoding="utf-8")
    with pytest.raises(AudioRoutingProbeError, match="plan is not valid"):
        load_audio_routing_plan(invalid)

    plan = _plan()
    envelope_path = tmp_path / "receipt.json"
    envelope_path.write_text("{}", encoding="utf-8")
    with pytest.raises(AudioRoutingProbeError, match="envelope is invalid"):
        verify_audio_routing_envelope(plan, envelope_path)


def test_verify_rejects_a_different_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    plan = _plan()
    envelope = run_audio_routing_probe(plan)
    path = tmp_path / "receipt.json"
    path.write_text(envelope.model_dump_json(), encoding="utf-8")
    with pytest.raises(AudioRoutingProbeError, match="does not match"):
        verify_audio_routing_envelope(plan.model_copy(update={"plan_id": "different"}), path)


def test_probe_rejects_custody_format_playback_and_capture_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    with pytest.raises(AudioRoutingProbeError, match="custody"):
        run_audio_routing_probe(_plan(retain_raw_capture=True))
    with pytest.raises(AudioRoutingProbeError, match="format does not match"):
        run_audio_routing_probe(_plan(sample_rate=44_100))

    failed_play = tmp_path / "failed-play"
    failed_play.mkdir()
    _install_fake_pipewire(failed_play, monkeypatch, playback_exit=1)
    with pytest.raises(AudioRoutingProbeError, match="playback probe failed"):
        run_audio_routing_probe(_plan())

    stopped_record = tmp_path / "stopped-record"
    stopped_record.mkdir()
    _install_fake_pipewire(stopped_record, monkeypatch, recorder_mode="stop")
    with pytest.raises(AudioRoutingProbeError, match="stopped before playback"):
        run_audio_routing_probe(_plan())

    invalid_capture = tmp_path / "invalid-capture"
    invalid_capture.mkdir()
    _install_fake_pipewire(invalid_capture, monkeypatch, recorder_mode="invalid")
    with pytest.raises(AudioRoutingProbeError, match="capture clock is unreadable"):
        run_audio_routing_probe(_plan())


def test_toolchain_digest_uses_exact_sources_and_pipewire_versions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    first = audio_routing_toolchain_sha256()
    second = audio_routing_toolchain_sha256()
    assert first == second
    assert len(first) == 64


def test_cli_reports_probe_error_without_exposing_subprocess_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch, records=[])
    plan_path = tmp_path / "plan.json"
    _write_plan(plan_path, _plan())
    assert (
        main(
            [
                "ops",
                "audio-routing-inventory",
                "--plan",
                str(plan_path),
                "--output",
                str(tmp_path / "out.json"),
            ]
        )
        == 1
    )
    error = capsys.readouterr().err
    assert "PipeWire endpoint is missing or ambiguous" in error
    assert "Traceback" not in error


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (subprocess.CompletedProcess(("pw-dump",), 1, "", "denied"), "command failed"),
        (subprocess.CompletedProcess(("pw-dump",), 0, "not-json", ""), "not valid JSON"),
    ],
)
def test_inventory_reports_pipewire_command_and_document_failures(
    monkeypatch: pytest.MonkeyPatch,
    result: subprocess.CompletedProcess[str],
    message: str,
) -> None:
    monkeypatch.setattr(routing_probe, "_run_process", lambda *_args, **_kwargs: result)
    with pytest.raises(AudioRoutingProbeError, match=message):
        discover_pipewire_inventory(_plan())


@pytest.mark.parametrize(
    ("record", "message"),
    [
        ({}, "info is missing"),
        ({"info": {}}, "format metadata is missing"),
        ({"info": {"params": {"EnumFormat": []}}}, "format is ambiguous"),
        ({"info": {"params": {"EnumFormat": [{}]}}}, "rate is missing"),
        (
            {"info": {"params": {"EnumFormat": [{"rate": {"default": 96_000}}]}}},
            "rate is missing",
        ),
        ({"info": {"params": {"EnumFormat": [{"rate": True}]}}}, "rate is missing"),
        (
            {
                "info": {
                    "params": {
                        "EnumFormat": [{"rate": {"default": 48_000, "min": 96_000, "max": 48_000}}]
                    }
                }
            },
            "rate is missing",
        ),
    ],
)
def test_endpoint_rate_rejects_incomplete_clock_metadata(
    record: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(AudioRoutingProbeError, match=message):
        routing_probe._endpoint_rate(record)


def test_endpoint_rate_accepts_a_bounded_pipewire_range() -> None:
    record = {
        "info": {
            "params": {"EnumFormat": [{"rate": {"default": 48_000, "min": 44_100, "max": 96_000}}]}
        }
    }
    assert routing_probe._endpoint_rate(record) == 48_000


def test_probe_rejects_capture_rate_drift_and_recorder_start_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    original_read = routing_probe._read_capture

    def wrong_rate(path: Path) -> tuple[Any, int]:
        samples, _ = original_read(path)
        return samples, 44_100

    monkeypatch.setattr(routing_probe, "_read_capture", wrong_rate)
    with pytest.raises(AudioRoutingProbeError, match="sample rate does not match"):
        run_audio_routing_probe(_plan())

    monkeypatch.setattr(routing_probe, "_read_capture", original_read)

    original_popen: Any = subprocess.Popen

    def refuse_recorder(command: Any, *args: object, **kwargs: object) -> Any:
        if command[0] == "pw-record":
            raise PermissionError("fixture denies execution")
        return original_popen(command, *args, **kwargs)

    monkeypatch.setattr(
        "fluctara.ops.audio_routing_probe.subprocess.Popen",
        refuse_recorder,
    )
    with pytest.raises(AudioRoutingProbeError, match="could not start"):
        run_audio_routing_probe(_plan())


def test_recorder_wait_and_stop_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Recorder:
        killed = False

        def poll(self) -> None:
            return None

        def send_signal(self, _signal: int) -> None:
            return None

        def wait(self, timeout: float) -> int:
            if timeout == 5.0 and not self.killed:
                raise subprocess.TimeoutExpired("pw-record", timeout)
            return 0

        def kill(self) -> None:
            self.killed = True

    times = iter((0.0, 6.0))
    monkeypatch.setattr(
        "fluctara.ops.audio_routing_probe.time.monotonic",
        lambda: next(times),
    )
    recorder = Recorder()
    process = cast(subprocess.Popen[bytes], recorder)
    with pytest.raises(AudioRoutingProbeError, match="did not become ready"):
        routing_probe._wait_for_recorder(tmp_path / "missing.wav", process)
    routing_probe._stop_recorder(process)
    assert recorder.killed


def test_io_and_toolchain_defensive_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_run(*_args: object, **_kwargs: object) -> None:
        raise subprocess.TimeoutExpired("pw-dump", 1.0)

    monkeypatch.setattr(
        "fluctara.ops.audio_routing_probe.subprocess.run",
        fail_run,
    )
    with pytest.raises(AudioRoutingProbeError, match="subprocess failed"):
        discover_pipewire_inventory(_plan())

    monkeypatch.setattr(
        "fluctara.ops.audio_routing_probe.sf.read",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("bad wave")),
    )
    with pytest.raises(AudioRoutingProbeError, match="capture artefact is unreadable"):
        routing_probe._read_capture(tmp_path / "capture.wav")

    source = tmp_path / "source.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setattr(
        "fluctara.ops.audio_routing_probe.os.open",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("denied")),
    )
    destination = tmp_path / "private" / "capture.wav"
    with pytest.raises(AudioRoutingProbeError, match="custody failed"):
        routing_probe._retain_private_capture(source, destination)
    assert not destination.exists()

    failed = subprocess.CompletedProcess(("pw-play", "--version"), 1, "", "")
    monkeypatch.setattr(routing_probe, "_run_process", lambda *_args, **_kwargs: failed)
    with pytest.raises(AudioRoutingProbeError, match="version query failed"):
        routing_probe._tool_version(("pw-play", "--version"))
    empty = subprocess.CompletedProcess(("pw-play", "--version"), 0, "", "")
    monkeypatch.setattr(routing_probe, "_run_process", lambda *_args, **_kwargs: empty)
    with pytest.raises(AudioRoutingProbeError, match="version is empty"):
        routing_probe._tool_version(("pw-play", "--version"))
    with pytest.raises(AudioRoutingProbeError, match="source is unreadable"):
        routing_probe._file_sha256(tmp_path / "missing.py")


def test_environment_and_timestamp_are_explicit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pipewire(tmp_path, monkeypatch)
    with pytest.raises(AudioRoutingProbeError, match="UTC offset"):
        discover_pipewire_inventory(_plan(), observed_at=datetime(2026, 8, 28))

    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/fixture")
    monkeypatch.setenv("PIPEWIRE_REMOTE", "fixture-remote")
    environment = routing_probe._process_environment()
    assert environment["XDG_RUNTIME_DIR"] == "/run/user/fixture"
    assert environment["PIPEWIRE_REMOTE"] == "fixture-remote"
