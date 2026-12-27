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

import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from types import CodeType
from typing import Any

import pylsl
import pytest

from fluctara.cli import main as cli_main
from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    BenchVerdict,
    CaptureAuthority,
    CapturedPacket,
    CheckOutcome,
    DeviceBenchRecord,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.contracts.frames import EventFrame, SignalFrame, TimeRole
from fluctara.devices.bench.capture import CaptureRecorder
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.lsl_codec import REPLAY_HOST_BASE_NS, decode_lsl_chunk_payload
from fluctara.devices.bench.replay import replay_conformance_receipt, replay_lsl_capture
from fluctara.devices.bench.session import LSL_SYNTHETIC_RUNTIME_ID, record_lsl_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import SignalFrameFactory, signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
)
from tests.integration.lsl_bench_outlet import record_from_outlet
from tests.unit._device_events import at_entry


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

    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=120.0)
    adapter.connect()
    frames: list[SignalFrame] = []
    chunks: list[tuple[list[list[float]], list[float], LslChunkClockState | None, int]] = []
    got = threading.Event()

    def _on_frame(frame: SignalFrame) -> None:
        frames.append(frame)
        if adapter.samples_received >= 4:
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
        assert outlet.wait_for_consumers(120)
        outlet.push_chunk([[1.5e-5, 2.5e-3]] * 4)
        assert got.wait(120)
    finally:
        adapter.disconnect()

    assert adapter.samples_received == 4
    assert sum(len(timestamps) for _, timestamps, _, _ in chunks) == 4
    assert sum(len(signal_frame_channels(frame)[0]) for frame in frames) == 4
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

    adapter = LslMarkersAdapter(stream_type="Markers", name=name, resolve_timeout=120.0)
    adapter.connect()
    events: list[EventFrame] = []
    got = threading.Event()

    def _on_event(ev: EventFrame) -> None:
        events.append(ev)
        if len(events) >= 2:
            got.set()

    try:
        adapter.start_stream(_on_event)
        assert outlet.wait_for_consumers(120)
        # A quiet interval must not stall an irregular marker stream.
        time.sleep(0.08)
        assert adapter.lost_reason is None
        outlet.push_sample(["trial_start"])
        time.sleep(0.05)
        outlet.push_sample(["stimulus_40hz"])
        assert got.wait(120)
    finally:
        adapter.disconnect()

    assert [ev.fields["marker"].value for ev in events[:2]] == ["trial_start", "stimulus_40hz"]
    assert all(ev.event_type == "lsl.marker" for ev in events[:2])
    assert all(ev.time.role is TimeRole.EXPERIMENT_CORRECTED for ev in events[:2])


@pytest.fixture(scope="module")
def capture() -> DeviceSessionCapture:
    """Seal one real synthetic session for the replay and refusal checks."""
    return record_lsl_session(
        DeviceType.LSL_STREAM,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="integ.lsl.bench.0001",
        # The OS can coalesce several writes into a single inlet read.
        duration_s=2.0,
        unit_serial_sha256=unit_serial_digest("LSL-SYNTH-001"),
        firmware_version="v1.0.0",
        site_id="bench.integ",
        stream_type="EEG",
        resolve_timeout_s=120.0,
    )


def test_synthetic_capture_replays_exactly(capture: DeviceSessionCapture) -> None:
    """Every recorded frame and the conformance receipt must reproduce."""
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


def test_cancelled_lsl_packet_stays_out_of_the_seal(capture: DeviceSessionCapture) -> None:
    """Feed the real recording through the hooks and cancel before the final frame."""
    info = DEVICE_CATALOG[DeviceType.LSL_STREAM]
    replay = replay_lsl_capture(capture, info)
    recorder = CaptureRecorder(
        payload_encoding=capture.payload_encoding, start_ns=REPLAY_HOST_BASE_NS
    )
    on_frame, on_chunk = recorder.lsl_recording_sinks(channel=capture.packets[0].channel)
    for packet, frame in zip(capture.packets, replay.frames, strict=True):
        data = decode_lsl_chunk_payload(packet.payload())
        on_chunk(
            data.raw_channel_major,
            data.timestamps,
            data.replay_clock_state(),
            REPLAY_HOST_BASE_NS + packet.host_receive_ns,
        )
        if packet.index < len(capture.packets) - 1:
            on_frame(frame)

    sealed = recorder.seal(
        capture_id=capture.capture_id,
        target=capture.target,
        tier=capture.tier,
        authority=capture.authority,
        procedure_id=capture.procedure_id,
        procedure_version=capture.procedure_version,
        started_at_utc_us=capture.started_at_utc_us,
        lsl_stream=capture.lsl_stream,
    )
    assert sealed.packets == capture.packets[:-1]
    assert sealed.decoded_frame_sha256 == capture.decoded_frame_sha256[:-1]
    assert replay_lsl_capture(sealed, info).matches


def test_lsl_replay_rejects_wrong_device_and_encoding(capture: DeviceSessionCapture) -> None:
    """Reject mismatched catalogue entries and captures from a different transport."""
    with pytest.raises(ValueError, match="does not match"):
        replay_lsl_capture(capture, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])

    wrong_enc = DeviceSessionCapture.model_validate(
        json.loads(Path("tests/fixtures/device_session_capture_v1.json").read_text("utf-8"))
    )
    with pytest.raises(ValueError, match="do not replay through LSL"):
        replay_lsl_capture(wrong_enc, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])


def _reseal(document: dict[str, Any]) -> DeviceSessionCapture:
    """Recompute the seal so replay checks the modified stream rather than a stale digest."""
    document["capture_sha256"] = ZERO_DIGEST
    payload = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    document["capture_sha256"] = "sha256:" + hashlib.sha256(payload.encode()).hexdigest()
    return DeviceSessionCapture.model_validate(document)


def test_lsl_replay_rejects_wrong_channel(capture: DeviceSessionCapture) -> None:
    """An LSL payload cannot claim to come from a BrainFlow channel."""
    document = capture.model_dump(mode="json", by_alias=True)
    document["packets"][0]["channel"] = "brainflow:default"
    with pytest.raises(ValueError, match="expected an lsl: channel"):
        replay_lsl_capture(_reseal(document), DEVICE_CATALOG[DeviceType.LSL_STREAM])


def test_lsl_replay_rejects_wrong_channel_count(capture: DeviceSessionCapture) -> None:
    """A one-channel descriptor cannot describe the two-channel recording."""
    document = capture.model_dump(mode="json", by_alias=True)
    document["lsl_stream"]["channels"] = document["lsl_stream"]["channels"][:1]
    with pytest.raises(ValueError, match="declares 1"):
        replay_lsl_capture(_reseal(document), DEVICE_CATALOG[DeviceType.LSL_STREAM])


def test_lsl_bench_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI can verify synthetic evidence without qualifying a device."""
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


def _assert_replayed_quality(
    packet: CapturedPacket, frame: SignalFrame, units: list[tuple[str, int]]
) -> None:
    """The recorded clock anchor determines whether an extra time warning is required."""
    raw = decode_lsl_chunk_payload(packet.payload())
    assert raw.timestamps
    warnings = [(q.code, q.channel_index) for q in frame.quality]
    if raw.has_clock_sync:
        assert frame.time.role is TimeRole.EXPERIMENT_CORRECTED
        assert warnings == units
    else:
        assert frame.time.role is TimeRole.HOST_RECEIVE
        assert warnings == [("lsl_source_clock_unverified", None), *units]


def test_external_lsl_source_without_units() -> None:
    """Retain the missing-unit warning after replaying an external outlet."""
    name = f"fluctara-live-bench-{uuid.uuid4().hex}"
    stream = pylsl.StreamInfo(name, "EEG", 1, 256.0, "float32", f"{name}-src")
    live_cap = record_from_outlet(stream, [[1.0]] * 8, case="live")
    assert live_cap.authority is CaptureAuthority.LIVE_HARDWARE
    live_replay = replay_lsl_capture(live_cap, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert live_replay.matches is True
    _assert_replayed_quality(
        live_cap.packets[0], live_replay.frames[0], [(LSL_UNIT_NOT_DECLARED_QUALITY_CODE, 0)]
    )
    assert signal_frame_channels(live_replay.frames[0])[0][0] == 1.0


def test_external_lsl_source_with_mixed_units() -> None:
    """Convert volts and keep the original values for omitted or unknown units."""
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
    mixed_cap = record_from_outlet(mixed_info, [[1.2e-5, 25.0, 4096.0]] * 8, case="mixed")
    mixed_replay = replay_lsl_capture(mixed_cap, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert mixed_replay.matches is True
    first_mixed = mixed_replay.frames[0]
    assert [c.unit_ucum for c in first_mixed.channels] == ["uV", "uV", "1"]
    _assert_replayed_quality(
        mixed_cap.packets[0],
        first_mixed,
        [(LSL_UNIT_NOT_DECLARED_QUALITY_CODE, 1), (LSL_UNIT_UNRECOGNISED_QUALITY_CODE, 2)],
    )
    mixed_vals = signal_frame_channels(first_mixed)
    assert mixed_vals[0][0] == pytest.approx(12.0, rel=1e-4)
    assert mixed_vals[1][0] == pytest.approx(25.0, rel=1e-4)
    assert mixed_vals[2][0] == pytest.approx(4096.0, rel=1e-4)


def test_silent_lsl_source_closes_once_before_the_recording_limit() -> None:
    """The normal stall timeout seals the original samples and emits one disconnect."""
    name = f"fluctara-loss-bench-{uuid.uuid4().hex}"
    stream = pylsl.StreamInfo(name, "EEG", 1, 256.0, "float32", f"{name}-src")
    limit_s = 120.0
    values = [2.0, 3.0, 5.0, 7.0]
    recording = record_from_outlet(
        stream, [[v] for v in values], case="loss", duration_s=limit_s, once=True
    )
    connected, disconnected = recording.lifecycle
    assert connected.event is LifecycleKind.CONNECTED
    assert disconnected.event is LifecycleKind.DISCONNECTED
    assert int(disconnected.host_receive_ns) - int(connected.host_receive_ns) < limit_s * 1e9
    assert recording.packets
    replay = replay_lsl_capture(recording, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert replay.matches
    assert [v for frame in replay.frames for v in signal_frame_channels(frame)[0]] == values


def _record_until_shutdown() -> DeviceSessionCapture:
    """Record from a real synthetic source while observing the recording boundary."""
    return record_lsl_session(
        DeviceType.LSL_STREAM,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="bench.lsl.close",
        duration_s=4.0,
        unit_serial_sha256=unit_serial_digest("LSL-STOP-001"),
        firmware_version="v1",
        site_id="bench.close",
        resolve_timeout_s=120.0,
    )


def test_ending_a_recording_during_packet_storage_keeps_the_frame() -> None:
    """Let the worker finish an accepted write even after the inlet stops waiting for it."""
    caller = threading.get_ident()
    closing = threading.Event()
    writes: list[bool] = []

    def observe(code: CodeType) -> None:
        # The inlet closes after the bounded join. This keeps the accepted
        # write in progress past that join without replacing the recorder.
        if code is CaptureRecorder.add_packet.__code__:
            writes.append(closing.wait(120))
        elif threading.get_ident() == caller:
            closing.set()

    try:
        with at_entry(
            observe,
            CaptureRecorder.add_packet.__code__,
            pylsl.StreamInlet.close_stream.__code__,
            include_workers=True,
        ):
            recording = _record_until_shutdown()
    finally:
        closing.set()
    assert writes == [True]
    assert len(recording.packets) == len(recording.decoded_frame_sha256) == 1
    result = replay_lsl_capture(recording, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert result.matches
    assert result.digests == recording.decoded_frame_sha256


def test_frame_completed_after_disconnect_stays_out_of_recording() -> None:
    """The second frame is still being built at disconnect and must stay out of the seal."""
    sealing = threading.Event()
    workers: list[threading.Thread] = []
    writes: list[bool] = []

    def observe(code: CodeType) -> None:
        if code is SignalFrameFactory.build.__code__:
            workers.append(threading.current_thread())
            if len(workers) == 2:
                assert sealing.wait(120)
        elif code is CaptureRecorder.add_packet.__code__:
            writes.append(sealing.is_set())
        else:
            # Wait for the delayed frame before taking the snapshot. This
            # exposes any writes that make it through after disconnection.
            sealing.set()
            if len(workers) == 2:
                workers[-1].join(timeout=120)

    try:
        with at_entry(
            observe,
            SignalFrameFactory.build.__code__,
            CaptureRecorder.add_packet.__code__,
            CaptureRecorder.seal.__code__,
            include_workers=True,
        ):
            recording = _record_until_shutdown()
    finally:
        sealing.set()
    assert len(workers) == 2
    assert not workers[-1].is_alive()
    assert writes == [False]
    assert len(recording.packets) == len(recording.decoded_frame_sha256) == 1
    assert replay_lsl_capture(recording, DEVICE_CATALOG[DeviceType.LSL_STREAM]).matches


def test_lsl_recording_rejects_zero_duration() -> None:
    """Reject an empty capture window before starting an outlet."""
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
