# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Timing Truth Analysis
"""Deterministic analysis of complete sensor-to-receipt timing traces."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from fluctara.contracts.frames import TimeOrigin, TimePoint, TimeRole
from fluctara.contracts.timing_qualification import (
    LOOPBACK_MAX_LATENCY_NS,
    LOOPBACK_MAX_UNCERTAINTY_NS,
    LOOPBACK_MIN_PSLR_DB,
    LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID,
    LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID,
    MAX_WIRE_INTEGER,
    TIMING_QUALIFICATION_SCHEMA_V1,
    EvidencePhase,
    StageTimingResult,
    TimestampAuthority,
    TimingBudget,
    TimingFaultKind,
    TimingObservation,
    TimingQualificationReport,
    TimingQualificationRequest,
    TimingResultState,
    TimingStage,
    TimingThreshold,
    TotalTimingResult,
    loopback_alignment_uncertainty_ms,
    loopback_exact_setup_ref,
    timing_observation_latency_ns,
    timing_report_digest,
)

_PHASE_LAST_AUTHORITATIVE_STAGE = {
    EvidencePhase.REPLAY: TimingStage.SCHEDULER,
    EvidencePhase.LOOPBACK: TimingStage.ACTUATOR,
    EvidencePhase.INSTRUMENTED: TimingStage.DELIVERY_RECEIPT,
}


class TimingAnalysisError(ValueError):
    """Raw timing evidence cannot produce a truthful bounded report."""


def _nearest_rank_p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def _unique(items: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))


def _phase_is_authoritative(phase: EvidencePhase, stage: TimingStage) -> bool:
    stages = list(TimingStage)
    return stages.index(stage) <= stages.index(_PHASE_LAST_AUTHORITATIVE_STAGE[phase])


def _stage_result(
    *,
    phase: EvidencePhase,
    stage: TimingStage,
    threshold: TimingThreshold,
    trace_count: int,
    observations: list[TimingObservation],
    detected_faults: int,
    undetected_faults: int,
) -> StageTimingResult:
    available = [
        item for item in observations if item.authority is not TimestampAuthority.UNAVAILABLE
    ]
    latencies = [
        latency
        for item in available
        if (latency := timing_observation_latency_ns(item)) is not None
    ]
    uncertainties = [
        item.started_at.uncertainty_ns + item.completed_at.uncertainty_ns
        for item in available
        if item.started_at is not None and item.completed_at is not None
    ]
    drift = [abs(item.drift_ppb) for item in available if item.drift_ppb is not None]
    unavailable_count = trace_count - len(available)
    measured_count = sum(item.authority is TimestampAuthority.MEASURED for item in observations)
    inferred_count = sum(item.authority is TimestampAuthority.INFERRED for item in observations)
    maximum_latency = max(latencies, default=None)
    maximum_uncertainty = max(uncertainties, default=None)
    maximum_drift = max(drift, default=None)
    maximum_stall = max((item.stall_ns for item in observations), default=0)
    maximum_buffering = max((item.buffering_ns for item in observations), default=0)
    loss_fraction = unavailable_count / trace_count

    failures: list[str] = []
    if maximum_latency is not None and maximum_latency > threshold.maximum_latency_ns:
        failures.append("maximum latency exceeds the prespecified stage threshold")
    if maximum_uncertainty is not None and maximum_uncertainty > threshold.maximum_uncertainty_ns:
        failures.append("maximum uncertainty exceeds the prespecified stage threshold")
    if maximum_drift is not None and maximum_drift > threshold.maximum_absolute_drift_ppb:
        failures.append("absolute clock drift exceeds the prespecified stage threshold")
    if maximum_stall > threshold.maximum_stall_ns:
        failures.append("stall duration exceeds the prespecified stage threshold")
    if maximum_buffering > threshold.maximum_buffering_ns:
        failures.append("buffering duration exceeds the prespecified stage threshold")
    if loss_fraction > threshold.maximum_loss_fraction:
        failures.append("trace loss exceeds the prespecified stage threshold")
    if undetected_faults:
        failures.append("one or more injected timing faults were not detected")

    limitations: list[str] = []
    authoritative = _phase_is_authoritative(phase, stage)
    if not authoritative:
        limitations.append(f"{phase.value} evidence does not observe this physical boundary")
    if len(available) < threshold.minimum_observations:
        limitations.append("available observations do not meet the prespecified minimum")
    if unavailable_count:
        limitations.append("one or more traces lack an available stage interval")

    if failures and authoritative:
        state = TimingResultState.EXCEEDS_BUDGET
        limitations = failures + limitations
    elif failures:
        state = TimingResultState.INSUFFICIENT_EVIDENCE
        limitations = [
            "non-authoritative observations cannot establish a threshold failure",
            *limitations,
        ]
    elif limitations:
        state = TimingResultState.INSUFFICIENT_EVIDENCE
    else:
        state = TimingResultState.WITHIN_BUDGET
    return StageTimingResult(
        stage=stage,
        state=state,
        observation_count=trace_count,
        measured_count=measured_count,
        inferred_count=inferred_count,
        unavailable_count=unavailable_count,
        maximum_latency_ns=maximum_latency,
        p95_latency_ns=_nearest_rank_p95(latencies),
        maximum_uncertainty_ns=maximum_uncertainty,
        maximum_absolute_drift_ppb=maximum_drift,
        maximum_stall_ns=maximum_stall,
        maximum_buffering_ns=maximum_buffering,
        loss_fraction=loss_fraction,
        detected_faults=detected_faults,
        undetected_faults=undetected_faults,
        limitations=_unique(limitations),
    )


def _bounded_sum(values: list[int], label: str) -> int:
    result = sum(values)
    if result > MAX_WIRE_INTEGER:
        raise TimingAnalysisError(f"{label} exceeds the safe wire range")
    return result


def _total_result(
    request: TimingQualificationRequest,
    stages: tuple[StageTimingResult, ...],
) -> TotalTimingResult:
    latency_values = [item.maximum_latency_ns for item in stages]
    p95_values = [item.p95_latency_ns for item in stages]
    uncertainty_values = [item.maximum_uncertainty_ns for item in stages]
    maximum_latency = (
        _bounded_sum([item for item in latency_values if item is not None], "total latency")
        if all(item is not None for item in latency_values)
        else None
    )
    p95_latency = (
        _bounded_sum([item for item in p95_values if item is not None], "total p95 latency")
        if all(item is not None for item in p95_values)
        else None
    )
    maximum_uncertainty = (
        _bounded_sum(
            [item for item in uncertainty_values if item is not None],
            "total uncertainty",
        )
        if all(item is not None for item in uncertainty_values)
        else None
    )

    failures: list[str] = []
    if any(item.state is TimingResultState.EXCEEDS_BUDGET for item in stages):
        failures.append("one or more timing stages exceed their prespecified budget")
    if maximum_latency is not None and maximum_latency > request.budget.maximum_total_latency_ns:
        failures.append("conservative end-to-end latency exceeds its prespecified budget")
    if (
        maximum_uncertainty is not None
        and maximum_uncertainty > request.budget.maximum_total_uncertainty_ns
    ):
        failures.append("conservative end-to-end uncertainty exceeds its prespecified budget")
    undetected = sum(item.undetected_faults for item in stages)
    if undetected:
        failures.append("one or more injected timing faults were not detected")

    limitations: list[str] = []
    if request.phase is not EvidencePhase.INSTRUMENTED:
        limitations.append(
            f"{request.phase.value} evidence cannot qualify physical end-to-end delivery"
        )
    if any(item.state is TimingResultState.INSUFFICIENT_EVIDENCE for item in stages):
        limitations.append("one or more timing stages have insufficient evidence")
    injected_kinds = {item.kind for item in request.fault_injections}
    missing_kinds = set(TimingFaultKind) - injected_kinds
    if missing_kinds:
        limitations.append(
            "fault-injection coverage is incomplete: "
            + ", ".join(item.value for item in TimingFaultKind if item in missing_kinds)
        )

    if failures:
        state = TimingResultState.EXCEEDS_BUDGET
        limitations = failures + limitations
    elif limitations:
        state = TimingResultState.INSUFFICIENT_EVIDENCE
    else:
        state = TimingResultState.WITHIN_BUDGET
    return TotalTimingResult(
        state=state,
        maximum_latency_ns=maximum_latency,
        p95_latency_ns=p95_latency,
        maximum_uncertainty_ns=maximum_uncertainty,
        limitations=_unique(limitations),
    )


def _derived_report_id(request: TimingQualificationRequest) -> str:
    payload = request.model_dump(mode="json", exclude={"report_id"})
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"timing-report.{hashlib.sha256(encoded).hexdigest()[:32]}"


def analyze_timing(request: TimingQualificationRequest) -> TimingQualificationReport:
    """Derive a digest-bound timing report from raw, explicitly sourced evidence."""
    trace_ids = sorted({item.trace_id for item in request.observations})
    observations_by_stage: dict[TimingStage, list[TimingObservation]] = defaultdict(list)
    for item in request.observations:
        observations_by_stage[item.stage].append(item)
    detected_by_stage: dict[TimingStage, int] = defaultdict(int)
    undetected_by_stage: dict[TimingStage, int] = defaultdict(int)
    for injection in request.fault_injections:
        target = detected_by_stage if injection.detected else undetected_by_stage
        target[injection.stage] += 1

    stages = tuple(
        _stage_result(
            phase=request.phase,
            stage=stage,
            threshold=threshold,
            trace_count=len(trace_ids),
            observations=observations_by_stage[stage],
            detected_faults=detected_by_stage[stage],
            undetected_faults=undetected_by_stage[stage],
        )
        for stage, threshold in zip(TimingStage, request.budget.thresholds, strict=True)
    )
    total = _total_result(request, stages)
    draft = TimingQualificationReport.model_construct(
        schema_id=TIMING_QUALIFICATION_SCHEMA_V1,
        report_id=request.report_id or _derived_report_id(request),
        measure_qualification_id=request.measure_qualification_id,
        base_revision=request.base_revision,
        base_revision_sha256=request.base_revision_sha256,
        exact_setup_ref=request.exact_setup_ref,
        phase=request.phase,
        budget=request.budget,
        stages=stages,
        total=total,
        trace_count=len(trace_ids),
        analysis_code_sha256=request.analysis_code_sha256,
        environment_sha256=request.environment_sha256,
        observed_at=request.observed_at,
        expires_at=request.expires_at,
        report_sha256="0" * 64,
    )
    report = draft.model_copy(update={"report_sha256": timing_report_digest(draft)})
    return TimingQualificationReport.model_validate(report.model_dump(by_alias=True))


_LOOPBACK_BASE_REVISION_SHA256 = hashlib.sha256(
    b"fluctara.audio.loopback.round-trip-upper-bound.v1"
).hexdigest()
_LOOPBACK_ANALYSIS_CODE_SHA256 = hashlib.sha256(b"fluctara-signal::loopback_qual::v1").hexdigest()
_LOOPBACK_DEFAULT_EXPIRY = timedelta(days=30)


def build_loopback_upper_bound_report(
    *,
    output_device_label: str,
    sample_rate_hz: int,
    per_run_latencies_ms: Sequence[float],
    jitter_ms: float,
    peak_to_sidelobe_db: float,
    probe_kind: str = "golay_pair_2048",
    observed_at: datetime,
    expires_at: datetime | None = None,
    environment_tag: str = "browser-audio-loopback",
) -> TimingQualificationReport:
    """Build a canonical digest-verified loopback timing report as a conservative upper bound.

    Acoustic loopback observes combined round-trip (output + input) latency rather than
    isolated one-way output delivery. The report therefore uses ``EvidencePhase.LOOPBACK``,
    records measured round-trip intervals on ``TimingStage.ACTUATOR`` only when the
    peak-to-sidelobe ratio meets ``LOOPBACK_MIN_PSLR_DB``, leaves upstream and physical
    receipt stages explicitly ``UNAVAILABLE``, and matches Rust
    ``build_loopback_timing_report_json`` byte-for-byte.

    Parameters
    ----------
    output_device_label : str
        Human-readable label of the tested headphones or output sink (1..=64 chars).
    sample_rate_hz : int
        Sample rate in hertz (`16_000..=192_000`).
    per_run_latencies_ms : Sequence[float]
        Measured round-trip latency in milliseconds for each probe repeat.
    jitter_ms : float
        Sample standard deviation across probe repeats in milliseconds.
    peak_to_sidelobe_db : float
        Conservative minimum peak-to-sidelobe ratio across repeats in decibels.
    probe_kind : str
        Probe family identifier (``"golay_pair_2048"`` or ``"mls_2047"``).
    observed_at : datetime
        Timezone-aware UTC measurement instant (truncated to whole seconds for wire parity).
    expires_at : datetime | None
        Optional timezone-aware UTC expiry instant; defaults to ``observed_at + 30 days``.
    environment_tag : str
        Short non-empty tag identifying the runtime environment.

    Returns
    -------
    TimingQualificationReport
        Verified ``fluctara.timing-qualification.v1`` report bound by ``report_sha256``.

    Raises
    ------
    TimingAnalysisError
        If metadata, probe kind, timestamps, or latency inputs are invalid.
    """
    trimmed_label = output_device_label.strip()
    if not trimmed_label or len(trimmed_label) > 64:
        raise TimingAnalysisError("output_device_label must be 1..=64 non-empty characters")
    trimmed_env = environment_tag.strip()
    if not trimmed_env or len(trimmed_env) > 128:
        raise TimingAnalysisError("environment_tag must be 1..=128 non-empty characters")
    if probe_kind not in {"golay_pair_2048", "mls_2047"}:
        raise TimingAnalysisError(f"unsupported loopback probe_kind {probe_kind!r}")
    if not 16_000 <= sample_rate_hz <= 192_000:
        raise TimingAnalysisError("sample_rate_hz must be in 16000..=192000")
    if not per_run_latencies_ms or len(per_run_latencies_ms) > 5:
        raise TimingAnalysisError("per_run_latencies_ms must contain 1..=5 repeats")
    if any(not math.isfinite(val) or val < 0.0 for val in per_run_latencies_ms):
        raise TimingAnalysisError("per_run_latencies_ms values must be finite and non-negative")
    if not math.isfinite(jitter_ms) or jitter_ms < 0.0:
        raise TimingAnalysisError("jitter_ms must be finite and non-negative")
    if not math.isfinite(peak_to_sidelobe_db) or peak_to_sidelobe_db < 0.0:
        raise TimingAnalysisError("peak_to_sidelobe_db must be finite and non-negative")
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise TimingAnalysisError("observed_at requires a UTC offset")

    obs_utc = observed_at.astimezone(UTC).replace(microsecond=0)
    if expires_at is None:
        exp_utc = obs_utc + _LOOPBACK_DEFAULT_EXPIRY
    else:
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise TimingAnalysisError("expires_at requires a UTC offset")
        exp_utc = expires_at.astimezone(UTC).replace(microsecond=0)
    if exp_utc <= obs_utc:
        raise TimingAnalysisError("expires_at must strictly follow observed_at")

    exact_setup_ref = loopback_exact_setup_ref(trimmed_label, sample_rate_hz, probe_kind)
    environment_sha256 = hashlib.sha256(trimmed_env.encode()).hexdigest()
    snr_ok = peak_to_sidelobe_db >= LOOPBACK_MIN_PSLR_DB
    alignment_uncertainty_ms = loopback_alignment_uncertainty_ms(sample_rate_hz)
    latencies_ns = (
        [
            math.ceil((max(0.0, ms) + alignment_uncertainty_ms) * 1_000_000.0)
            for ms in per_run_latencies_ms
        ]
        if snr_ok
        else []
    )
    uncertainty_ns = math.ceil(max(0.0, jitter_ms, alignment_uncertainty_ms) * 1_000_000.0)

    obs_iso = obs_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    exp_iso = exp_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    snr_flag = "true" if snr_ok else "false"
    id_preimage = (
        f"{exact_setup_ref}\0{obs_iso}\0{exp_iso}\0{environment_sha256}\0"
        f"{snr_flag}\0{uncertainty_ns}\0" + ",".join(str(v) for v in latencies_ns)
    )
    report_id = f"timing-report.loopback.{hashlib.sha256(id_preimage.encode()).hexdigest()[:24]}"

    thresholds = tuple(
        TimingThreshold(
            stage=stage,
            maximum_latency_ns=LOOPBACK_MAX_LATENCY_NS,
            maximum_uncertainty_ns=LOOPBACK_MAX_UNCERTAINTY_NS,
            maximum_absolute_drift_ppb=0,
            maximum_stall_ns=0,
            maximum_buffering_ns=0,
            maximum_loss_fraction=0.0 if stage is TimingStage.ACTUATOR else 1.0,
            minimum_observations=1,
        )
        for stage in TimingStage
    )
    budget = TimingBudget(
        budget_id=LOOPBACK_ROUND_TRIP_UPPER_BOUND_BUDGET_ID,
        thresholds=thresholds,
        maximum_total_latency_ns=LOOPBACK_MAX_LATENCY_NS,
        maximum_total_uncertainty_ns=LOOPBACK_MAX_UNCERTAINTY_NS,
    )

    domain_id = f"audio.loopback:{sample_rate_hz}hz"
    epoch_id = f"loopback.{obs_iso}"
    observations: list[TimingObservation] = []
    for run_idx in range(len(per_run_latencies_ms)):
        trace_id = f"loopback.run.{run_idx + 1}"
        for stage in TimingStage:
            if stage is TimingStage.ACTUATOR and snr_ok:
                latency_ns = latencies_ns[run_idx]
                observations.append(
                    TimingObservation(
                        trace_id=trace_id,
                        stage=stage,
                        authority=TimestampAuthority.MEASURED,
                        started_at=TimePoint(
                            schema="fluctara.scientific-time.v1",
                            role=TimeRole.HOST_RECEIVE,
                            origin=TimeOrigin.HOST_OBSERVED,
                            domain_id=domain_id,
                            epoch_id=epoch_id,
                            ticks=0,
                            sequence=run_idx,
                            uncertainty_ns=0,
                        ),
                        completed_at=TimePoint(
                            schema="fluctara.scientific-time.v1",
                            role=TimeRole.HOST_RECEIVE,
                            origin=TimeOrigin.HOST_OBSERVED,
                            domain_id=domain_id,
                            epoch_id=epoch_id,
                            ticks=latency_ns,
                            sequence=run_idx,
                            uncertainty_ns=uncertainty_ns,
                        ),
                        tick_period_numerator_ns=1,
                        tick_period_denominator=1,
                    )
                )
            elif stage is TimingStage.ACTUATOR:
                observations.append(
                    TimingObservation(
                        trace_id=trace_id,
                        stage=stage,
                        authority=TimestampAuthority.UNAVAILABLE,
                        unavailable_reason=(
                            "acoustic loopback peak-to-sidelobe ratio fell below the 18 dB ceiling"
                        ),
                    )
                )
            elif stage in {TimingStage.PHYSICAL_OUTPUT, TimingStage.DELIVERY_RECEIPT}:
                observations.append(
                    TimingObservation(
                        trace_id=trace_id,
                        stage=stage,
                        authority=TimestampAuthority.UNAVAILABLE,
                        unavailable_reason=(
                            "user-attested acoustic loopback measures round-trip output+input "
                            "as a conservative upper bound; physical delivery receipt requires "
                            "hardware instrumentation"
                        ),
                    )
                )
            else:
                observations.append(
                    TimingObservation(
                        trace_id=trace_id,
                        stage=stage,
                        authority=TimestampAuthority.UNAVAILABLE,
                        unavailable_reason=(
                            "user-attested acoustic loopback observes combined audio output "
                            "and input path only"
                        ),
                    )
                )

    request = TimingQualificationRequest(
        report_id=report_id,
        measure_qualification_id=LOOPBACK_ROUND_TRIP_UPPER_BOUND_MEASURE_ID,
        base_revision=1,
        base_revision_sha256=_LOOPBACK_BASE_REVISION_SHA256,
        exact_setup_ref=exact_setup_ref,
        phase=EvidencePhase.LOOPBACK,
        budget=budget,
        observations=tuple(observations),
        fault_injections=(),
        analysis_code_sha256=_LOOPBACK_ANALYSIS_CODE_SHA256,
        environment_sha256=environment_sha256,
        observed_at=obs_utc,
        expires_at=exp_utc,
    )
    return analyze_timing(request)
