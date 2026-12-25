# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Evaluation Tests
"""Evaluation of synthetic Cyton test-signal sessions recorded through the real path.

Each session is built as BrainFlow Cyton blocks (24 rows, 10 samples per block,
one block every 40 ms at 250 Hz), recorded with the real recorder sink and
replayed through the real adapter. EEG rows 1-8 carry a square wave of period
256 samples, i.e. 250 / 256 = 0.9765625 Hz = fCLK / 2^21 at 2.048 MHz, with
levels -1875 / +1875 uV. Expected values below follow from that by hand.
"""

from __future__ import annotations

import hashlib
from importlib.metadata import version

import numpy as np
import pytest
from brainflow.board_shim import BoardShim

from fluctara.contracts.conformance import AdapterConformanceReceipt
from fluctara.contracts.device_bench import (
    BenchTarget,
    BenchVerdict,
    CaptureAuthority,
    CheckOutcome,
    DeviceBenchRecord,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    LslCapturedChannel,
    LslStreamCapture,
    PayloadEncoding,
    canonical_device_bench_json,
    parse_device_bench_contract,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink, lsl_chunk_sink
from fluctara.devices.bench.evaluate import evaluate_capture
from fluctara.devices.bench.procedures import procedure_for
from fluctara.devices.bench.replay import (
    ReplayResult,
    replay_brainflow_capture,
    replay_conformance_receipt,
    replay_lsl_capture,
)
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceInfo, DeviceTransport, DeviceType
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    exact_sampling_rate,
    signal_frame_channels,
)
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
BLOCK_SAMPLES = 10
NOMINAL_BLOCK_NS = 40_000_000  # 10 samples at 250 Hz


def _target(device_type: str = "openbci_cyton", transport: str = "brainflow_local") -> BenchTarget:
    return BenchTarget(
        device_type=device_type,
        transport=transport,
        adapter_id="fluctara.brainflow",
        adapter_version="9be8ffe1",
        unit_serial_sha256="sha256:" + hashlib.sha256(b"evaluation-unit").hexdigest(),
        firmware_version="v3.1.2",
        host_os="linux",
        host_os_version="6.8.0",
        runtime_id="brainflow",
        runtime_version="5.23.0",
        application_version="0.3.0",
        site_id="bench.unit-test",
    )


def _seal(
    recorder: CaptureRecorder, procedure_id: str, target: BenchTarget
) -> DeviceSessionCapture:
    return recorder.seal(
        capture_id="unit.evaluation.capture",
        target=target,
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id=procedure_id,
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
    )


def _cyton_session(
    *,
    seconds: int = 12,
    blocks: int | None = None,
    block_ns: int = NOMINAL_BLOCK_NS,
    flat_row: int | None = None,
    with_counters: bool = True,
) -> tuple[DeviceSessionCapture, ReplayResult]:
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=0 if with_counters else None)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=0)
    count = blocks if blocks is not None else seconds * 250 // BLOCK_SAMPLES
    for block_index in range(count):
        block = np.zeros((24, BLOCK_SAMPLES))
        for column in range(BLOCK_SAMPLES):
            sample = block_index * BLOCK_SAMPLES + column
            block[0, column] = sample % 256
            level = -1875.0 if sample % 256 < 128 else 1875.0
            for row in range(1, 9):
                block[row, column] = 0.0 if row == flat_row else level
            block[22, column] = 1_796_334_000.0 + sample / 250
        sink("default", block, (block_index + 1) * block_ns)
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=(count + 1) * block_ns)
    draft = _seal(recorder, "bench.eeg.cyton.test_signal", _target())
    for frame in replay_brainflow_capture(draft, CYTON).frames:
        recorder.add_frame(frame)
    capture = _seal(recorder, "bench.eeg.cyton.test_signal", _target())
    return capture, replay_brainflow_capture(capture, CYTON)


def _evaluate(capture: DeviceSessionCapture, replay: ReplayResult | None) -> DeviceBenchRecord:
    return evaluate_capture(
        capture,
        info=DEVICE_CATALOG[DeviceType(capture.target.device_type)],
        replay=replay,
        receipt=None if replay is None else replay_conformance_receipt(capture, replay),
        record_id="unit.evaluation.record",
        operator_id="bench.operator.unit",
        evaluator_version="9be8ffe1",
        evaluated_at_utc_us=1_796_334_600_000_000,
        limitations=("Synthetic unit-test session; never hardware evidence.",),
    )


def _receipt(capture: DeviceSessionCapture, replay: ReplayResult) -> AdapterConformanceReceipt:
    return replay_conformance_receipt(capture, replay)


def _checks(record: DeviceBenchRecord) -> dict[str, tuple[CheckOutcome, int | None]]:
    return {
        check.check_id: (check.outcome, None if check.measured is None else check.measured.value)
        for check in record.checks
    }


def test_an_ideal_test_signal_session_passes_every_required_check() -> None:
    """An ideal test signal session passes every required check."""
    capture, replay = _cyton_session()
    record = _evaluate(capture, replay)
    checks = _checks(record)
    assert checks["declared_rate_hz"] == (CheckOutcome.PASS, 250)
    assert checks["rate_error_abs_ppb"] == (CheckOutcome.PASS, 0)
    assert checks["test_signal_frequency_error_abs_ppb"] == (CheckOutcome.PASS, 0)
    assert checks["flatline_channels"] == (CheckOutcome.PASS, 0)
    # Half peak-to-peak (1875 - (-1875)) / 2 = 1875 uV, in nano-units of uV.
    assert checks["test_signal_amplitude_uv"] == (CheckOutcome.MEASURED_ONLY, 1_875_000)
    assert checks["lost_samples"] == (CheckOutcome.MEASURED_ONLY, 0)
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.MEASURED_ONLY, 0)
    assert record.replay_passed is True
    # Every required check passes, but a synthetic capture can never pass.
    assert record.verdict is BenchVerdict.INCOMPLETE
    assert (record.acceptance_policy_id, record.acceptance_policy_version) == (
        "fluctara.bench.acceptance",
        1,
    )
    assert parse_device_bench_contract(canonical_device_bench_json(record)) == record


def test_a_clock_three_percent_fast_fails_the_cited_rate_limit() -> None:
    # Blocks every 38.8 ms instead of 40 ms: error = 40 / 38.8 - 1 = 0.0309278...
    # -> 30_927_835 ppb > 25_000_000 (ADS1299 +-2.5 %). Each interval deviates by -1.2 ms.
    """A clock three percent fast fails the cited rate limit."""
    capture, replay = _cyton_session(block_ns=38_800_000)
    record = _evaluate(capture, replay)
    checks = _checks(record)
    assert checks["rate_error_abs_ppb"] == (CheckOutcome.FAIL, 30_927_835)
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.MEASURED_ONLY, 1_200_000)
    assert record.verdict is BenchVerdict.FAIL


def test_one_flat_channel_fails_the_flatline_check() -> None:
    """One flat channel fails the flatline check."""
    capture, replay = _cyton_session(flat_row=3)
    record = _evaluate(capture, replay)
    assert _checks(record)["flatline_channels"] == (CheckOutcome.FAIL, 1)
    assert record.verdict is BenchVerdict.FAIL


def test_without_a_replay_the_frame_checks_are_not_measured() -> None:
    """Without a replay the frame checks are not measured."""
    capture, _ = _cyton_session()
    record = _evaluate(capture, None)
    checks = _checks(record)
    for check_id in (
        "declared_rate_hz",
        "rate_error_abs_ppb",
        "test_signal_frequency_error_abs_ppb",
        "flatline_channels",
    ):
        assert checks[check_id] == (CheckOutcome.NOT_MEASURED, None)
    assert (record.replay_receipt_sha256, record.replay_passed) == (None, None)
    assert record.verdict is BenchVerdict.INCOMPLETE


def test_an_unreferenced_lsl_record_replays_and_stays_incomplete() -> None:
    """An LSL capture replays cleanly, yet stays incomplete without a cited reference."""
    stream = LslStreamCapture(
        name="LabEEG",
        source_id="lab-eeg-1",
        stream_type="EEG",
        rate_numerator_hz=250,
        rate_denominator=1,
        channels=(
            LslCapturedChannel(
                channel_id="fp1",
                label="Fp1",
                measure_id="eeg.potential",
                unit_ucum="uV",
                scale_exponent=0,
            ),
        ),
    )
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.LSL_CHUNK_F64LE, start_ns=0)
    sink = lsl_chunk_sink(recorder, channel="lsl:eeg", start_ns=0)
    for idx in range(3):
        sink([[1.0 + idx, 2.0 + idx]], [], None, (idx + 1) * 8_000_000)
    draft = recorder.seal(
        capture_id="unit.evaluation.lsl",
        target=_target("lsl_stream", "lsl_local"),
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.signal_path.unreferenced",
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
        lsl_stream=stream,
    )
    info = DEVICE_CATALOG[DeviceType.LSL_STREAM]
    for frame in replay_lsl_capture(draft, info).frames:
        recorder.add_frame(frame)
    capture = recorder.seal(
        capture_id="unit.evaluation.lsl",
        target=_target("lsl_stream", "lsl_local"),
        tier=EvidenceTier.SIGNAL_PATH,
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id="bench.signal_path.unreferenced",
        procedure_version=1,
        started_at_utc_us=1_796_334_000_000_000,
        lsl_stream=stream,
    )
    replay = replay_lsl_capture(capture, info)
    assert replay.matches is True
    record = _evaluate(capture, replay)
    assert record.replay_passed is True
    assert _checks(record)["signal_path_reference"] == (CheckOutcome.NOT_MEASURED, None)
    assert record.verdict is BenchVerdict.INCOMPLETE


def _evaluate_with(
    capture: DeviceSessionCapture,
    *,
    info: DeviceInfo,
    replay: ReplayResult | None,
    receipt: AdapterConformanceReceipt | None,
) -> DeviceBenchRecord:
    return evaluate_capture(
        capture,
        info=info,
        replay=replay,
        receipt=receipt,
        record_id="unit.evaluation.record",
        operator_id="bench.operator.unit",
        evaluator_version="9be8ffe1",
        evaluated_at_utc_us=1_796_334_600_000_000,
        limitations=("Synthetic unit-test session; never hardware evidence.",),
    )


def test_evaluation_refuses_mismatched_inputs() -> None:
    """Evaluation refuses mismatched inputs."""
    capture, replay = _cyton_session(seconds=1)
    receipt = replay_conformance_receipt(capture, replay)
    with pytest.raises(ValueError, match="does not match"):
        _evaluate_with(
            capture, info=DEVICE_CATALOG[DeviceType.MUSE_2], replay=replay, receipt=receipt
        )
    with pytest.raises(ValueError, match="replay and its receipt"):
        _evaluate_with(capture, info=CYTON, replay=replay, receipt=None)
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    recorder.add_packet(channel="brainflow:default", payload=b"\x00" * 192, arrival_ns=1)
    wrong_procedure = _seal(recorder, "bench.signal_path.unreferenced", _target())
    with pytest.raises(ValueError, match="capture procedure"):
        _evaluate_with(wrong_procedure, info=CYTON, replay=None, receipt=None)


def _with_frames(replay: ReplayResult, frames: list[SignalFrame]) -> ReplayResult:
    return ReplayResult(
        frames=tuple(frames), digests=replay.digests, mismatched_indices=replay.mismatched_indices
    )


def _refactored_frames(
    replay: ReplayResult, *, rate_hz: float, measure_id: str = "eeg.potential"
) -> list[SignalFrame]:
    """Rebuild each replayed frame's EEG values under another rate or measure."""
    factory = SignalFrameFactory(
        stream_id=replay.frames[0].stream_id,
        source_id="brainflow:openbci_cyton",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel(channel_id=f"eeg.channel.{row}", measure_id=measure_id, unit_ucum="uV")
            for row in range(1, 9)
        ],
        sample_rate_hz=rate_hz,
        epoch_id="unit-refactored",
        simulated=False,
    )
    return [
        factory.build(
            [signal_frame_channels(frame)[index] for index in range(8)],
            ticks=index_frame + 1,
            sequence=frame.time.sequence or 0,
        )
        for index_frame, frame in enumerate(replay.frames)
    ]


def test_a_fractional_declared_rate_cannot_meet_an_integer_rate_check() -> None:
    # 250.5 Hz has denominator 2: the integer-Hz rate check stays unmeasured.
    """A fractional declared rate cannot meet an integer rate check."""
    capture, replay = _cyton_session(seconds=2)
    frames = _refactored_frames(replay, rate_hz=250.5)
    record = _evaluate_with(
        capture, info=CYTON, replay=_with_frames(replay, frames), receipt=_receipt(capture, replay)
    )
    assert _checks(record)["declared_rate_hz"] == (CheckOutcome.NOT_MEASURED, None)


def test_frames_without_eeg_channels_cannot_pass_the_flat_channel_check() -> None:
    """Frames without EEG channels cannot pass the flat channel check."""
    capture, replay = _cyton_session(seconds=2)
    frames = _refactored_frames(replay, rate_hz=250, measure_id="imu.acceleration")
    record = _evaluate_with(
        capture, info=CYTON, replay=_with_frames(replay, frames), receipt=_receipt(capture, replay)
    )
    assert _checks(record)["flatline_channels"] == (CheckOutcome.NOT_MEASURED, None)
    assert record.verdict is BenchVerdict.INCOMPLETE


def test_a_session_shorter_than_two_test_signal_periods_leaves_them_unmeasured() -> None:
    # One second holds a single rising edge (at sample 128), so no frequency exists.
    """A session shorter than two test signal periods leaves them unmeasured."""
    capture, replay = _cyton_session(seconds=1)
    checks = _checks(_evaluate(capture, replay))
    assert checks["test_signal_frequency_error_abs_ppb"] == (CheckOutcome.NOT_MEASURED, None)
    assert checks["test_signal_amplitude_uv"] == (CheckOutcome.NOT_MEASURED, None)
    assert checks["flatline_channels"] == (CheckOutcome.PASS, 0)


def test_a_single_block_has_no_rate_or_jitter() -> None:
    """A single block has no rate or jitter."""
    capture, replay = _cyton_session(blocks=1)
    checks = _checks(_evaluate(capture, replay))
    assert checks["rate_error_abs_ppb"] == (CheckOutcome.NOT_MEASURED, None)
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.NOT_MEASURED, None)


def test_blocks_arriving_at_one_instant_give_no_rate() -> None:
    """Blocks arriving at one instant give no rate."""
    capture, replay = _cyton_session(seconds=2, block_ns=0)
    checks = _checks(_evaluate(capture, replay))
    assert checks["rate_error_abs_ppb"] == (CheckOutcome.NOT_MEASURED, None)
    assert checks["lost_samples"] == (CheckOutcome.MEASURED_ONLY, 0)


def test_a_session_recorded_without_counters_leaves_rate_and_loss_unmeasured() -> None:
    """A session recorded without counters leaves rate and loss unmeasured."""
    capture, replay = _cyton_session(seconds=2, with_counters=False)
    checks = _checks(_evaluate(capture, replay))
    assert checks["rate_error_abs_ppb"] == (CheckOutcome.NOT_MEASURED, None)
    assert checks["lost_samples"] == (CheckOutcome.NOT_MEASURED, None)


def test_an_unreferenced_path_measures_only_its_informational_checks() -> None:
    # Muse 2 over BrainFlow: no sourced reference, so the record stays incomplete,
    # while arrival jitter is still measured from the replay.
    """An unreferenced path measures only its informational checks."""
    muse = DEVICE_CATALOG[DeviceType.MUSE_2]
    rows = int(BoardShim.get_num_rows(muse.board_id))
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=None)
    for block_index in range(4):
        sink("default", np.full((rows, 12), float(block_index)), (block_index + 1) * 46_875_000)
    target = _target("muse_2", "brainflow_local")
    draft = _seal(recorder, "bench.signal_path.unreferenced", target)
    for frame in replay_brainflow_capture(draft, muse).frames:
        recorder.add_frame(frame)
    capture = _seal(recorder, "bench.signal_path.unreferenced", target)
    replay = replay_brainflow_capture(capture, muse)
    record = _evaluate_with(
        capture, info=muse, replay=replay, receipt=replay_conformance_receipt(capture, replay)
    )
    checks = _checks(record)
    assert checks["signal_path_reference"] == (CheckOutcome.NOT_MEASURED, None)
    # 12 samples at 256 Hz take 46_875_000 ns, exactly the block spacing: no deviation.
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.MEASURED_ONLY, 0)
    assert record.verdict is BenchVerdict.INCOMPLETE


def _preset_capture(
    device: DeviceType, labels: tuple[str, ...]
) -> tuple[DeviceSessionCapture, ReplayResult]:
    info = DEVICE_CATALOG[device]
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=0)
    adapter = BrainFlowAdapter(info)
    streams = {stream.layout.preset_label: stream for stream in adapter.replay_streams()}
    for i, label in enumerate(labels, 1):
        stream = streams[label]
        rows = BoardShim.get_num_rows(info.board_id, stream.layout.preset)
        block = np.zeros((rows, 4))
        block[1] = [i, i + 0.25, i + 0.5, i + 0.75]
        arrival = i * NOMINAL_BLOCK_NS
        sink(label, block, arrival)
        recorder.add_frame(adapter.build_frame(stream, block, arrival))
    recorder.add_lifecycle(
        LifecycleKind.DISCONNECTED, arrival_ns=(len(labels) + 1) * NOMINAL_BLOCK_NS
    )
    procedure = procedure_for(
        device, DeviceTransport.BRAINFLOW_LOCAL, EvidenceTier.SIGNAL_PATH
    ).procedure_id
    target = _target(device.value).model_copy(update={"runtime_version": version("brainflow")})
    capture = _seal(recorder, procedure, target)
    return capture, replay_brainflow_capture(capture, info)


@pytest.mark.parametrize(
    "device",
    [
        DeviceType.MENTALAB_EXPLORE_4,
        DeviceType.MENTALAB_EXPLORE_8,
        DeviceType.MENTALAB_EXPLORE_PLUS_8,
        DeviceType.MENTALAB_EXPLORE_PLUS_32,
    ],
)
@pytest.mark.parametrize("missing", [None, "default", "auxiliary", "ancillary"])
def test_explore_bench_checks_each_declared_rate(device: DeviceType, missing: str | None) -> None:
    """Interleaved packets retain their own samples and sequence even with one preset absent."""
    cycle = ("auxiliary", "default", "ancillary")
    labels = tuple(label for label in cycle * 2 if label != missing)
    capture, replay = _preset_capture(device, labels)
    assert capture.procedure_id == "bench.eeg.mentalab.signal_path"
    assert replay.matches
    measures = {
        "default": "eeg.potential",
        "auxiliary": "imu.acceleration",
        "ancillary": "device.temperature",
    }
    for i, (label, frame) in enumerate(zip(labels, replay.frames, strict=True), 1):
        assert frame.channels[0].measure_id == measures[label]
        assert frame.time.sequence == labels[:i].count(label)
        assert signal_frame_channels(frame)[0] == [i, i + 0.25, i + 0.5, i + 0.75]
    record = _evaluate(capture, replay)
    checks = _checks(record)
    for label, rate in (("default", 250), ("auxiliary", 20), ("ancillary", 1)):
        expected = (
            (CheckOutcome.NOT_MEASURED, None) if label == missing else (CheckOutcome.PASS, rate)
        )
        assert checks[f"{label}_rate_hz"] == expected
    assert record.verdict is BenchVerdict.INCOMPLETE


@pytest.mark.parametrize(
    "device",
    [
        DeviceType.MUSE_2016,
        DeviceType.MUSE_2016_BLED,
        DeviceType.MUSE_S_BLED,
        DeviceType.MUSE_2_BLED,
    ],
)
@pytest.mark.parametrize("first", ["auxiliary", "default"])
def test_muse_bench_checks_both_rates_in_either_order(device: DeviceType, first: str) -> None:
    """The first packet can be motion. Neither preset supplies the other's rate."""
    other = "default" if first == "auxiliary" else "auxiliary"
    capture, replay = _preset_capture(device, (first, other, first, other))
    assert replay.matches
    record = _evaluate(capture, replay)
    checks = _checks(record)
    # Each stream arrives every 80 ms. Four EEG samples span 15.625 ms.
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.MEASURED_ONLY, 64_375_000)
    assert checks["default_rate_hz"] == (CheckOutcome.PASS, 256)
    assert checks["auxiliary_rate_hz"] == (CheckOutcome.PASS, 52)
    assert record.verdict is BenchVerdict.INCOMPLETE


@pytest.mark.parametrize("rates", [(52, 53), (52.5, 52.5)])
def test_muse_bench_withholds_missing_inconsistent_and_fractional_rates(
    rates: tuple[float, float],
) -> None:
    """No default samples and no single integer motion rate leave both checks unresolved."""
    device = DeviceType.MUSE_2016
    capture, replay = _preset_capture(device, ("auxiliary", "auxiliary"))
    frames = [
        frame.model_copy(update={"sampling_rate": exact_sampling_rate(rate)})
        for frame, rate in zip(replay.frames, rates, strict=True)
    ]
    record = _evaluate_with(
        capture,
        info=DEVICE_CATALOG[device],
        replay=_with_frames(replay, frames),
        receipt=_receipt(capture, replay),
    )
    checks = _checks(record)
    assert checks["arrival_jitter_p99_ns"] == (CheckOutcome.NOT_MEASURED, None)
    assert (
        checks["default_rate_hz"]
        == checks["auxiliary_rate_hz"]
        == (CheckOutcome.NOT_MEASURED, None)
    )
    assert record.verdict is BenchVerdict.INCOMPLETE


@pytest.mark.parametrize("lost", [0, 1, 3])
def test_enophone_distinguishes_loss_from_counter_wrap(lost: int) -> None:
    """Count gaps across the 16-bit boundary without treating wraparound as loss."""
    info = DEVICE_CATALOG[DeviceType.ENOPHONE]
    recorder = CaptureRecorder(payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=0)
    sink = brainflow_chunk_sink(recorder, counter_row=0)
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=0)
    for index, counter in enumerate((65534, 65535, lost, lost + 1)):
        data = np.zeros((BoardShim.get_num_rows(info.board_id), 1))
        data[0, 0] = counter
        data[1:5, 0] = (-23.5, 11.25, -7.75, 3.125)
        elapsed = index + (lost if index >= 2 else 0)
        data[5, 0] = 1_796_334_000.0 + elapsed / 250
        sink("default", data, (elapsed + 1) * 4_000_000)
    recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=(5 + lost) * 4_000_000)
    procedure = "bench.eeg.enophone.signal_path"
    target = _target("enophone").model_copy(update={"runtime_version": version("brainflow")})
    draft = _seal(recorder, procedure, target)
    for frame in replay_brainflow_capture(draft, info).frames:
        recorder.add_frame(frame)
    capture = _seal(recorder, procedure, target)
    replay = replay_brainflow_capture(capture, info)
    assert replay.matches
    record = _evaluate(capture, replay)
    checks = _checks(record)
    assert checks["declared_rate_hz"] == (CheckOutcome.PASS, 250)
    assert checks["lost_samples"] == (CheckOutcome.MEASURED_ONLY, lost)
    assert checks["signal_path_reference"] == (CheckOutcome.NOT_MEASURED, None)
    assert record.verdict is BenchVerdict.INCOMPLETE
