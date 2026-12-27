# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real pylsl XML, Markers, and LSL Bench Replay Integration Tests
"""End-to-end real ``pylsl`` integration tests for LSL ``<desc>`` XML channel
normalisation, irregular ``Markers`` ``EventFrame`` streaming, live-to-replay
``lsl_chunk_f64le`` digest identity, and ``fluctara device-bench`` CLI flow.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pylsl
import pytest

from fluctara.cli import main as cli_main
from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    BenchVerdict,
    CaptureAuthority,
    CheckOutcome,
    DeviceBenchRecord,
    DeviceSessionCapture,
    EvidenceTier,
    PayloadEncoding,
)
from fluctara.contracts.frames import EventFrame, SignalFrame, TimeRole
from fluctara.devices.bench import session as bench_session
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.replay import replay_conformance_receipt, replay_lsl_capture
from fluctara.devices.bench.session import LSL_SYNTHETIC_RUNTIME_ID, record_lsl_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
)


def test_real_pylsl_xml_channel_labels_unit_scaling_and_on_chunk() -> None:
    """Real ``pylsl`` outlet with ``<desc>`` XML maps labels and scales ``V -> uV``."""
    name = f"fluctara-xml-{uuid.uuid4().hex[:8]}"
    info = pylsl.StreamInfo(name, "EEG", 2, 256.0, "float32", f"{name}-src")
    desc = info.desc()
    desc.append_child_value("manufacturer", "BioLab")
    desc.append_child_value("model", "Cap-2")
    channels = desc.append_child("channels")
    for label, unit in (("Fp1", "V"), ("Oz", "mV")):
        ch = channels.append_child("channel")
        ch.append_child_value("label", label)
        ch.append_child_value("type", "EEG")
        ch.append_child_value("unit", unit)
    outlet = pylsl.StreamOutlet(info)

    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=0.4)
    adapter.connect()
    frames: list[SignalFrame] = []
    chunks: list[tuple[list[list[float]], list[float], LslChunkClockState | None, int]] = []
    got = threading.Event()

    def _on_frame(frame: SignalFrame) -> None:
        frames.append(frame)
        got.set()

    def _on_chunk(
        raw: list[list[float]],
        ts: list[float],
        clk: LslChunkClockState | None,
        arr: int,
    ) -> None:
        chunks.append((raw, ts, clk, arr))

    try:
        assert adapter.metadata is not None
        assert adapter.metadata.manufacturer == "BioLab"
        assert adapter.metadata.model == "Cap-2"
        adapter.start_stream(_on_frame, on_chunk=_on_chunk)
        deadline = time.monotonic() + 120
        while not got.is_set() and time.monotonic() < deadline:
            outlet.push_chunk([[1.5e-5, 2.5e-3]] * 4)
            got.wait(0.05)
        assert got.is_set()
    finally:
        adapter.disconnect()

    first = frames[0]
    assert [c.channel_id for c in first.channels] == ["fp1", "oz"]
    assert [c.unit_ucum for c in first.channels] == ["uV", "uV"]
    assert first.quality == []
    assert first.source.manufacturer == "BioLab"
    assert first.source.model == "Cap-2"
    vals = signal_frame_channels(first)
    assert vals[0][0] == pytest.approx(15.0, rel=1e-4)
    assert vals[1][0] == pytest.approx(2.5, rel=1e-4)
    assert len(chunks) >= 1
    assert chunks[0][0][0][0] == pytest.approx(1.5e-5, rel=1e-4)


def test_real_pylsl_irregular_markers_outlet_round_trip() -> None:
    """Irregular ``nominal_srate == 0.0`` string ``Markers`` outlet emits ``EventFrame``."""
    name = f"fluctara-markers-{uuid.uuid4().hex[:8]}"
    info = pylsl.StreamInfo(name, "Markers", 1, 0.0, "string", f"{name}-src")
    outlet = pylsl.StreamOutlet(info)

    adapter = LslMarkersAdapter(stream_type="Markers", name=name, resolve_timeout=0.4)
    adapter.connect()
    events: list[EventFrame] = []
    got = threading.Event()

    def _on_event(ev: EventFrame) -> None:
        events.append(ev)
        if len(events) >= 2:
            got.set()

    try:
        adapter.start_stream(_on_event)
        # Quiet interval must NOT stall irregular markers stream.
        time.sleep(0.08)
        assert adapter.lost_reason is None
        outlet.push_sample(["trial_start"])
        time.sleep(0.05)
        outlet.push_sample(["stimulus_40hz"])
        assert got.wait(120.0)
    finally:
        adapter.disconnect()

    assert [ev.fields["marker"].value for ev in events[:2]] == ["trial_start", "stimulus_40hz"]
    assert all(ev.event_type == "lsl.marker" for ev in events[:2])
    assert all(ev.time.role is TimeRole.EXPERIMENT_CORRECTED for ev in events[:2])


def test_real_lsl_bench_record_replay_conformance_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Record a real synthetic LSL session, prove exact replay digest match, and run CLI."""
    capture = record_lsl_session(
        DeviceType.LSL_STREAM,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="integ.lsl.bench.0001",
        duration_s=0.35,
        unit_serial_sha256=unit_serial_digest("LSL-SYNTH-001"),
        firmware_version="v1.0.0",
        site_id="bench.integ",
        stream_type="EEG",
        resolve_timeout_s=0.4,
    )
    assert capture.authority is CaptureAuthority.SYNTHETIC_FIXTURE
    assert capture.target.runtime_id == LSL_SYNTHETIC_RUNTIME_ID
    assert capture.payload_encoding is PayloadEncoding.LSL_CHUNK_F64LE
    assert capture.lsl_stream is not None
    assert [c.channel_id for c in capture.lsl_stream.channels] == ["fp1", "fp2"]
    assert len(capture.packets) >= 3

    info = DEVICE_CATALOG[DeviceType.LSL_STREAM]
    replay = replay_lsl_capture(capture, info)
    assert replay.matches is True, f"mismatched indices: {replay.mismatched_indices}"
    assert replay.mismatched_indices == ()
    assert len(replay.frames) == len(capture.packets)
    assert replay.frames[0].source.manufacturer == "FluctaraBenchSynthetic"

    receipt = replay_conformance_receipt(capture, replay)
    assert receipt.passed is True

    # Replay error branches
    with pytest.raises(ValueError, match="does not match"):
        replay_lsl_capture(capture, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])

    wrong_enc = DeviceSessionCapture.model_validate(
        json.loads(Path("tests/fixtures/device_session_capture_v1.json").read_text("utf-8"))
    )
    with pytest.raises(ValueError, match="do not replay through LSL"):
        replay_lsl_capture(wrong_enc, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])

    # Tampered packet channel prefix and mismatched channel count in lsl_stream
    raw_dict: dict[str, Any] = capture.model_dump(mode="json", by_alias=True)
    bad_ch = dict(raw_dict)
    bad_ch["packets"] = [dict(p) for p in raw_dict["packets"]]
    bad_ch["packets"][0]["channel"] = "brainflow:default"
    bad_ch["capture_sha256"] = ZERO_DIGEST
    import hashlib

    bad_ch["capture_sha256"] = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(bad_ch, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
    )
    with pytest.raises(ValueError, match="expected an lsl: channel"):
        replay_lsl_capture(DeviceSessionCapture.model_validate(bad_ch), info)

    bad_cnt = dict(raw_dict)
    bad_cnt["lsl_stream"] = dict(
        raw_dict["lsl_stream"], channels=raw_dict["lsl_stream"]["channels"][:1]
    )
    bad_cnt["capture_sha256"] = ZERO_DIGEST
    bad_cnt["capture_sha256"] = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(bad_cnt, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
    )
    with pytest.raises(ValueError, match="declares 1"):
        replay_lsl_capture(DeviceSessionCapture.model_validate(bad_cnt), info)

    # Full CLI round-trip: capture -> replay -> evaluate -> verify
    cap_path = tmp_path / "lsl-cli-cap.json"
    receipt_path = tmp_path / "lsl-cli-receipt.json"
    rec_path = tmp_path / "lsl-cli-rec.json"
    assert (
        cli_main(
            [
                "device-bench",
                "capture",
                "--device",
                "lsl_stream",
                "--synthetic-board",
                "--capture-id",
                "cli.lsl.0001",
                "--duration-s",
                "0.3",
                "--unit-serial",
                "CLI-LSL-1",
                "--firmware-version",
                "v1.0.0",
                "--site-id",
                "bench.cli",
                "--lsl-stream-type",
                "EEG",
                "--output",
                str(cap_path),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            ["device-bench", "replay", "--capture", str(cap_path), "--output", str(receipt_path)]
        )
        == 0
    )
    assert "Replay matched" in capsys.readouterr().out
    assert (
        cli_main(
            [
                "device-bench",
                "evaluate",
                "--capture",
                str(cap_path),
                "--record-id",
                "cli.lsl.rec.0001",
                "--operator-id",
                "bench.op",
                "--limitation",
                "Synthetic LSL CLI rehearsal.",
                "--output",
                str(rec_path),
            ]
        )
        == 1
    )
    record = DeviceBenchRecord.model_validate_json(rec_path.read_text(encoding="utf-8"))
    assert record.replay_passed is True
    assert record.verdict is BenchVerdict.INCOMPLETE
    assert {c.check_id: c.outcome for c in record.checks}[
        "signal_path_reference"
    ] is CheckOutcome.NOT_MEASURED
    assert cli_main(["device-bench", "verify", str(cap_path), str(rec_path)]) == 0

    # Non-synthetic record_lsl_session against an external live pylsl outlet (plus stream loss
    # ending recording early to cover close_once idempotency) and PackageNotFoundError fallback.
    live_name = f"fluctara-live-bench-{uuid.uuid4().hex[:8]}"
    live_info = pylsl.StreamInfo(live_name, "EEG", 1, 256.0, "float32", f"{live_name}-src")
    live_outlet = pylsl.StreamOutlet(live_info)
    stop_live = threading.Event()

    def _feed_live() -> None:
        while not stop_live.is_set():
            live_outlet.push_chunk([[1.0]] * 8)
            stop_live.wait(0.02)

    feeder = threading.Thread(target=_feed_live, daemon=True)
    feeder.start()
    try:
        live_cap = record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="integ.lsl.live.0001",
            duration_s=0.25,
            unit_serial_sha256=unit_serial_digest("LSL-LIVE-001"),
            firmware_version="v1.0.0",
            site_id="bench.live",
            stream_type="EEG",
            stream_name=live_name,
            resolve_timeout_s=0.4,
        )
    finally:
        stop_live.set()
        feeder.join(timeout=120)
    assert live_cap.authority is CaptureAuthority.LIVE_HARDWARE
    live_replay = replay_lsl_capture(live_cap, info)
    assert live_replay.matches is True
    assert [q.code for q in live_replay.frames[0].quality] == [LSL_UNIT_NOT_DECLARED_QUALITY_CODE]

    # Real pylsl mixed-unit outlet: valid V + omitted <unit> + unrecognised 'counts'.
    mixed_name = f"fluctara-mixed-units-{uuid.uuid4().hex[:8]}"
    mixed_info = pylsl.StreamInfo(mixed_name, "EEG", 3, 256.0, "float32", f"{mixed_name}-src")
    mixed_desc = mixed_info.desc()
    mixed_chs = mixed_desc.append_child("channels")
    for label, unit in (("Fp1", "V"), ("Fp2", None), ("RawAdc", "counts")):
        ch = mixed_chs.append_child("channel")
        ch.append_child_value("label", label)
        ch.append_child_value("type", "EEG")
        if unit is not None:
            ch.append_child_value("unit", unit)
    mixed_outlet = pylsl.StreamOutlet(mixed_info)
    stop_mixed = threading.Event()

    def _feed_mixed() -> None:
        while not stop_mixed.is_set():
            mixed_outlet.push_chunk([[1.2e-5, 25.0, 4096.0]] * 8)
            stop_mixed.wait(0.02)

    mixed_feeder = threading.Thread(target=_feed_mixed, daemon=True)
    mixed_feeder.start()
    try:
        mixed_cap = record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="integ.lsl.mixed.0001",
            duration_s=0.25,
            unit_serial_sha256=unit_serial_digest("LSL-MIXED-001"),
            firmware_version="v1.0.0",
            site_id="bench.mixed",
            stream_type="EEG",
            stream_name=mixed_name,
            resolve_timeout_s=0.4,
        )
    finally:
        stop_mixed.set()
        mixed_feeder.join(timeout=120)
    mixed_replay = replay_lsl_capture(mixed_cap, info)
    assert mixed_replay.matches is True
    first_mixed = mixed_replay.frames[0]
    assert [c.unit_ucum for c in first_mixed.channels] == ["uV", "uV", "1"]
    assert [(q.code, q.channel_index) for q in first_mixed.quality] == [
        (LSL_UNIT_NOT_DECLARED_QUALITY_CODE, 1),
        (LSL_UNIT_UNRECOGNISED_QUALITY_CODE, 2),
    ]
    mixed_vals = signal_frame_channels(first_mixed)
    assert mixed_vals[0][0] == pytest.approx(12.0, rel=1e-4)
    assert mixed_vals[1][0] == pytest.approx(25.0, rel=1e-4)
    assert mixed_vals[2][0] == pytest.approx(4096.0, rel=1e-4)

    # Simulate early stream loss so close_once runs both from on_lost and from finally.
    loss_name = f"fluctara-loss-bench-{uuid.uuid4().hex[:8]}"
    loss_info = pylsl.StreamInfo(loss_name, "EEG", 1, 256.0, "float32", f"{loss_name}-src")
    loss_outlet = pylsl.StreamOutlet(loss_info)
    orig_adapter = LslAdapter
    created_loss_adapters: list[LslAdapter] = []
    stop_loss = threading.Event()

    def _make_loss_adapter(**kw: Any) -> LslAdapter:
        inst = orig_adapter(**kw, stall_timeout=0.25)
        created_loss_adapters.append(inst)
        return inst

    def _feed_then_stall() -> None:
        while not stop_loss.is_set():
            if created_loss_adapters and created_loss_adapters[0].samples_received >= 4:
                break
            loss_outlet.push_chunk([[2.0]] * 4)
            stop_loss.wait(0.015)

    stall_thread = threading.Thread(target=_feed_then_stall, daemon=True)
    stall_thread.start()
    monkeypatch.setattr(bench_session, "LslAdapter", _make_loss_adapter)
    try:
        loss_cap = record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="integ.lsl.loss.0001",
            duration_s=2.0,
            unit_serial_sha256=unit_serial_digest("LSL-LOSS-001"),
            firmware_version="v1.0.0",
            site_id="bench.loss",
            stream_type="EEG",
            stream_name=loss_name,
            resolve_timeout_s=0.4,
        )
    finally:
        stop_loss.set()
        stall_thread.join(timeout=120)
        monkeypatch.setattr(bench_session, "LslAdapter", orig_adapter)
    assert len(loss_cap.packets) >= 1

    # Cover PackageNotFoundError fallback for pylsl version through public record_lsl_session.
    from importlib.metadata import PackageNotFoundError

    def _missing_pkg(_name: str) -> str:
        raise PackageNotFoundError(_name)

    pkg_name = f"fluctara-pkg-bench-{uuid.uuid4().hex[:8]}"
    pkg_info = pylsl.StreamInfo(pkg_name, "EEG", 1, 256.0, "float32", f"{pkg_name}-src")
    pkg_outlet = pylsl.StreamOutlet(pkg_info)
    stop_pkg = threading.Event()

    def _feed_pkg() -> None:
        while not stop_pkg.is_set():
            pkg_outlet.push_chunk([[1.0]] * 8)
            stop_pkg.wait(0.02)

    pkg_feeder = threading.Thread(target=_feed_pkg, daemon=True)
    pkg_feeder.start()
    monkeypatch.setattr(bench_session, "package_version", _missing_pkg)
    try:
        pkg_cap = record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=False,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="integ.lsl.pkg.0001",
            duration_s=0.25,
            unit_serial_sha256=unit_serial_digest("LSL-PKG-001"),
            firmware_version="v1.0.0",
            site_id="bench.pkg",
            stream_type="EEG",
            stream_name=pkg_name,
            resolve_timeout_s=0.4,
        )
    finally:
        stop_pkg.set()
        pkg_feeder.join(timeout=120)
    assert pkg_cap.target.runtime_version == "unknown"

    # Duration & missing pylsl refusal guards on record_lsl_session
    with pytest.raises(ValueError, match="duration must be"):
        record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=True,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="bad.dur",
            duration_s=0.0,
            unit_serial_sha256=unit_serial_digest("X"),
            firmware_version="v1",
            site_id="bench.x",
        )
    monkeypatch.setattr(bench_session, "HAS_PYLSL", False)
    with pytest.raises(RuntimeError, match="pylsl is required"):
        record_lsl_session(
            DeviceType.LSL_STREAM,
            synthetic=True,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id="bad.lsl",
            duration_s=0.2,
            unit_serial_sha256=unit_serial_digest("X"),
            firmware_version="v1",
            site_id="bench.x",
        )
