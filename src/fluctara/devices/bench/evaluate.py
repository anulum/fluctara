# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Evaluation
"""Evaluate a sealed capture against its bench procedure into a sealed record.

The procedure is resolved from the capture's catalogue path, never taken on
trust from the capture. Each check is measured from the capture, its replayed
frames and the procedure's counter mapping; a check that cannot be measured
from the evidence at hand is recorded as not measured, which keeps a required
check from passing. Outcomes and the verdict are derived by the contract.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction
from statistics import median
from typing import Any

from fluctara.contracts.conformance import AdapterConformanceReceipt
from fluctara.contracts.device_bench import (
    DEVICE_BENCH_RECORD_SCHEMA_V1,
    ZERO_DIGEST,
    BenchCheck,
    CapturedPacket,
    CheckOutcome,
    CitedThreshold,
    DeviceBenchRecord,
    DeviceSessionCapture,
    MeasuredValue,
    derive_check_outcome,
    derive_verdict,
    device_bench_record_digest,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.measure import (
    PacketCounter,
    analyse_counters,
    arrival_jitter,
    flatline_channels,
    quantise,
    rate_error_ppb,
    reconnect_summary,
    square_wave_frequency_hz,
    square_wave_levels,
)
from fluctara.devices.bench.procedures import (
    ACCEPTANCE_POLICY_ID,
    ACCEPTANCE_POLICY_VERSION,
    BenchProcedure,
    CheckSpec,
    procedure_for,
)
from fluctara.devices.bench.replay import BRAINFLOW_CHANNEL_PREFIX, ReplayResult
from fluctara.devices.catalog import DeviceInfo, DeviceTransport, DeviceType
from fluctara.devices.frames import signal_frame_channels

_EEG_MEASURE = "eeg.potential"
_PPB = 1_000_000_000


def evaluate_capture(
    capture: DeviceSessionCapture,
    *,
    info: DeviceInfo,
    replay: ReplayResult | None,
    receipt: AdapterConformanceReceipt | None,
    record_id: str,
    operator_id: str,
    evaluator_version: str,
    evaluated_at_utc_us: int,
    limitations: Sequence[str],
) -> DeviceBenchRecord:
    """Evaluate one capture into a sealed bench record.

    Parameters
    ----------
    capture : DeviceSessionCapture
        The sealed capture.
    info : DeviceInfo
        The catalogue entry of the captured device.
    replay : ReplayResult | None
        The capture's replay; ``None`` when no replay exists for its path yet.
    receipt : AdapterConformanceReceipt | None
        The replay's conformance receipt; given exactly when ``replay`` is.
    record_id : str
        Record identity and provenance.
    operator_id : str
        Record identity and provenance.
    evaluator_version : str
        Record identity and provenance.
    evaluated_at_utc_us : int
        Evaluation time in UTC microseconds since the Unix epoch.
    limitations : Sequence[str]
        Stated limitations, at least one.

    Returns
    -------
    DeviceBenchRecord
        The sealed record.

    Raises
    ------
    ValueError
        When the catalogue entry, the procedure or the replay inputs do not match
        the capture.
    """
    device_type = DeviceType(capture.target.device_type)
    transport = DeviceTransport(capture.target.transport)
    if info.device_type is not device_type:
        raise ValueError("catalogue entry does not match the capture's device")
    bench = procedure_for(device_type, transport, capture.tier)
    if (capture.procedure_id, capture.procedure_version) != (bench.procedure_id, bench.version):
        raise ValueError(
            f"capture procedure {capture.procedure_id} v{capture.procedure_version} is not "
            f"{bench.procedure_id} v{bench.version} for its path"
        )
    if (replay is None) != (receipt is None):
        raise ValueError("pass a replay and its receipt together")
    measured = _measure(capture, bench, replay)
    fields: dict[str, Any] = {
        "record_id": record_id,
        "target": capture.target,
        "tier": capture.tier,
        "capture_authority": capture.authority,
        "procedure_id": bench.procedure_id,
        "procedure_version": bench.version,
        "capture_sha256": capture.capture_sha256,
        "capture_duration_ns": _duration_ns(capture),
        "evaluator_version": evaluator_version,
        "acceptance_policy_id": ACCEPTANCE_POLICY_ID,
        "acceptance_policy_version": ACCEPTANCE_POLICY_VERSION,
        "evaluated_at_utc_us": evaluated_at_utc_us,
        "checks": tuple(_check(spec, measured.get(spec.check_id)) for spec in bench.checks),
        "replay_receipt_sha256": None if receipt is None else receipt.receipt_sha256,
        "replay_passed": None
        if replay is None or receipt is None
        else replay.matches and receipt.passed,
        "limitations": tuple(limitations),
        "operator_id": operator_id,
        "signature": None,
    }
    fields["verdict"] = derive_verdict(capture.authority, fields["checks"], fields["replay_passed"])
    unsealed = DeviceBenchRecord.model_construct(
        schema_id=DEVICE_BENCH_RECORD_SCHEMA_V1, record_sha256=ZERO_DIGEST, **fields
    )
    fields["record_sha256"] = device_bench_record_digest(unsealed)
    return DeviceBenchRecord.model_validate({"schema": DEVICE_BENCH_RECORD_SCHEMA_V1, **fields})


def _check(spec: CheckSpec, value: int | None) -> BenchCheck:
    """Compare a measurement against its cited threshold and record missing values."""
    threshold = (
        None
        if spec.comparator is None or spec.limit is None or spec.source_id is None
        else CitedThreshold(
            comparator=spec.comparator,
            limit=spec.limit,
            scale_exponent=spec.scale_exponent,
            source_id=spec.source_id,
        )
    )
    if value is None:
        return BenchCheck(
            check_id=spec.check_id,
            required=spec.required,
            threshold=threshold,
            outcome=CheckOutcome.NOT_MEASURED,
            detail=spec.description,
        )
    measured = MeasuredValue(
        value=value, scale_exponent=spec.scale_exponent, unit_ucum=spec.unit_ucum
    )
    return BenchCheck(
        check_id=spec.check_id,
        required=spec.required,
        measured=measured,
        threshold=threshold,
        outcome=derive_check_outcome(measured, threshold),
        detail=spec.description,
    )


def _preset_rates(capture: DeviceSessionCapture, replay: ReplayResult) -> dict[str, int]:
    """Read consistent whole-number declared rates, without inferring hardware cadence."""
    rates: dict[str, set[Fraction]] = {}
    for packet, frame in zip(capture.packets, replay.frames, strict=True):
        rate = frame.sampling_rate
        rates.setdefault(packet.channel, set()).add(Fraction(rate.numerator_hz, rate.denominator))
    result = {}
    for label in ("default", "auxiliary", "ancillary"):
        observed = rates.get(BRAINFLOW_CHANNEL_PREFIX + label, set())
        if len(observed) == 1:
            (rate_hz,) = observed
            if rate_hz.denominator == 1:
                result[f"{label}_rate_hz"] = rate_hz.numerator
    return result


def _measure(
    capture: DeviceSessionCapture,
    bench: BenchProcedure,
    replay: ReplayResult | None,
) -> dict[str, int]:
    """Collect lifecycle, timing and signal measurements for the selected bench procedure."""
    values = {"reconnect_recoveries": reconnect_summary(capture.lifecycle).recoveries}
    if replay is None or not replay.frames or len(replay.frames) != len(capture.packets):
        return values
    blocks = zip(capture.packets, replay.frames, strict=True)
    if any(check.check_id == "default_rate_hz" for check in bench.checks):
        values.update(_preset_rates(capture, replay))
        if "default_rate_hz" not in values:
            return values
        pairs = [(p, f) for p, f in blocks if p.channel == BRAINFLOW_CHANNEL_PREFIX + "default"]
    else:
        primary = replay.frames[0].stream_id
        pairs = [(p, f) for p, f in blocks if f.stream_id == primary]
    values.update(_primary_measurements(bench, pairs))
    return values


def _primary_measurements(
    bench: BenchProcedure, pairs: Sequence[tuple[CapturedPacket, SignalFrame]]
) -> dict[str, int]:
    """Measure timing and signal quality on a single selected stream."""
    values: dict[str, int] = {}
    frames = [frame for _, frame in pairs]
    rate = Fraction(frames[0].sampling_rate.numerator_hz, frames[0].sampling_rate.denominator)
    if rate.denominator == 1:
        values["declared_rate_hz"] = rate.numerator
    counters = [
        PacketCounter(
            host_receive_ns=packet.host_receive_ns,
            counter=0 if packet.device_counter is None else packet.device_counter,
            sample_count=frame.sample_count,
        )
        for packet, frame in pairs
    ]
    if len(counters) >= 2:
        values["arrival_jitter_p99_ns"] = arrival_jitter(counters, rate).p99_abs_ns
    if bench.counter is not None and all(packet.device_counter is not None for packet, _ in pairs):
        divided = [
            PacketCounter(
                host_receive_ns=item.host_receive_ns,
                counter=item.counter // bench.counter.divisor,
                sample_count=item.sample_count,
            )
            for item in counters
        ]
        analysis = analyse_counters(
            divided, modulus=bench.counter.modulus, samples_per_count=1, declared_rate=rate
        )
        values["lost_samples"] = analysis.lost_samples
        times = [item.host_receive_ns for item in divided]
        if len(divided) >= 2 and max(times) > min(times):
            values["rate_error_abs_ppb"] = abs(rate_error_ppb(divided, analysis, rate))
    if bench.test_signal_hz is not None:
        values.update(_test_signal(frames, rate, bench.test_signal_hz))
    return values


def _test_signal(
    frames: Sequence[SignalFrame], rate: Fraction, nominal_hz: Fraction
) -> dict[str, int]:
    """Measure worst frequency error and median amplitude across usable test channels."""
    channels: dict[str, list[float]] = {}
    for frame in frames:
        for descriptor, values in zip(frame.channels, signal_frame_channels(frame), strict=True):
            if descriptor.measure_id == _EEG_MEASURE:
                channels.setdefault(descriptor.channel_id, []).extend(float(v) for v in values)
    if not channels:
        return {}
    flat = set(flatline_channels(channels))
    result = {"flatline_channels": len(flat)}
    errors: list[int] = []
    amplitudes: list[float] = []
    for channel_id, values in channels.items():
        if channel_id in flat:
            continue
        try:
            frequency = square_wave_frequency_hz(values, rate)
        except ValueError:
            continue
        errors.append(abs(round((Fraction(frequency) / nominal_hz - 1) * _PPB)))
        low, high = square_wave_levels(values)
        amplitudes.append((high - low) / 2)
    if errors:
        result["test_signal_frequency_error_abs_ppb"] = max(errors)
        result["test_signal_amplitude_uv"] = quantise(median(amplitudes), -3)
    return result


def _duration_ns(capture: DeviceSessionCapture) -> int:
    """Measure the time span of packet and lifecycle arrivals in nanoseconds."""
    times = [packet.host_receive_ns for packet in capture.packets] + [
        event.host_receive_ns for event in capture.lifecycle
    ]
    return max(times) - min(times)
