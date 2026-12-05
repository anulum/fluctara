# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Guided Acoustic Round-Trip Loopback Qualification Tests
"""Golay/MLS loopback DSP accuracy, timing-report parity, and passport custody tests."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import fluctara_engine
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from fluctara.contracts.calibration_passport import (
    AudioLoopbackComponent,
    AudioLoopbackProbeKind,
    AudioLoopbackRefusalReason,
    CalibrationComponents,
    CalibrationPassportInput,
    measured_anchors,
)
from fluctara.contracts.timing_qualification import (
    LOOPBACK_ROUND_TRIP_UPPER_BOUND,
    EvidencePhase,
    TimingResultState,
    TimingStage,
    canonical_timing_report_json,
    parse_timing_report,
)
from fluctara.personalization.calibration_passport import (
    CalibrationPassportConflictError,
    CalibrationPassportService,
)
from fluctara.timing.analysis import TimingAnalysisError, build_loopback_upper_bound_report

NOW = datetime(2026, 11, 27, 8, 0, 0, tzinfo=UTC)
EXPIRES = NOW + timedelta(days=30)
NOW_ISO = "2026-11-27T08:00:00Z"
EXPIRES_ISO = "2026-12-27T08:00:00Z"


def _xorshift_gaussian(state: list[int]) -> float:
    """Deterministic Box-Muller Gaussian matching the Rust loopback fixture generator."""

    def next_u() -> float:
        x = state[0] & 0xFFFF_FFFF_FFFF_FFFF
        x ^= (x >> 12) & 0xFFFF_FFFF_FFFF_FFFF
        x ^= (x << 25) & 0xFFFF_FFFF_FFFF_FFFF
        x ^= (x >> 27) & 0xFFFF_FFFF_FFFF_FFFF
        state[0] = x
        v = (x * 0x2545_F491_4F6C_DD1D) & 0xFFFF_FFFF_FFFF_FFFF
        return (v >> 11) * (1.0 / (1 << 53))

    u1 = max(next_u(), 1e-12)
    u2 = next_u()
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def _simulate_capture(
    plan: Mapping[str, Any],
    per_run_delays_ms: list[float],
    *,
    gain: float = 0.8,
    noise_std: float = 0.02,
    seed: int = 0xA11CE,
) -> list[float]:
    """Synthesise a fractionally delayed and noisy acoustic loopback capture."""

    fs = float(plan["sample_rate_hz"])
    total = int(plan["total_capture_samples"])
    samples = plan["samples"]
    seq_len = 2048 if plan["probe_kind"] == "golay_pair_2048" else 2047
    state = [seed]
    recorded = [noise_std * _xorshift_gaussian(state) for _ in range(total)]

    for run_idx, offsets in enumerate(plan["run_offsets"]):
        delay_ms = per_run_delays_ms[run_idx % len(per_run_delays_ms)]
        delay_samples = delay_ms * 1e-3 * fs
        whole = math.floor(delay_samples)
        frac = delay_samples - whole

        def inject(start: int, w: int = whole, f: float = frac) -> None:
            for k in range(seq_len):
                src = float(samples[start + k]) * gain
                idx0 = start + k + w
                if idx0 < total:
                    recorded[idx0] += src * (1.0 - f)
                if idx0 + 1 < total:
                    recorded[idx0 + 1] += src * f

        inject(int(offsets["offset_a"]))
        if offsets["offset_b"] is not None:
            inject(int(offsets["offset_b"]))
    return recorded


def _component_from_capture(
    recorded: list[float],
    *,
    device_label: str = "Wired Studio Headphones",
    output_sink_id: str | None = None,
    sample_rate_hz: int = 48_000,
    probe_kind: str = "golay_pair_2048",
    repeats: int = 3,
    observed_at: datetime = NOW,
) -> AudioLoopbackComponent:
    """Analyse a capture through PyO3 and validate the resulting passport component."""

    obs_iso = observed_at.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    exp_iso = (observed_at.astimezone(UTC).replace(microsecond=0) + timedelta(days=30)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    res = fluctara_engine.py_analyze_loopback_capture(
        recorded,
        sample_rate_hz=sample_rate_hz,
        probe_kind=probe_kind,
        amplitude=0.1,
        repeats=repeats,
    )
    report_json = fluctara_engine.py_build_loopback_timing_report_json(
        recorded,
        device_label,
        obs_iso,
        exp_iso,
        sample_rate_hz=sample_rate_hz,
        probe_kind=probe_kind,
        amplitude=0.1,
        repeats=repeats,
    )
    report = parse_timing_report(report_json)
    return AudioLoopbackComponent(
        measured_at=observed_at,
        source_record_id=report.report_id,
        output_device_label=device_label,
        output_sink_id=output_sink_id,
        sample_rate_hz=sample_rate_hz,
        probe_kind=AudioLoopbackProbeKind(probe_kind),
        qualification_kind=LOOPBACK_ROUND_TRIP_UPPER_BOUND,
        round_trip_latency_ms=res["round_trip_latency_ms"],
        max_round_trip_latency_ms=res["max_round_trip_latency_ms"],
        jitter_ms=res["jitter_ms"],
        peak_to_sidelobe_db=res["min_pslr_db"],
        repeats=repeats,
        upper_bound_admitted=res["upper_bound_admitted"],
        refusal_reason=AudioLoopbackRefusalReason(res["refusal_reason"]),
        timing_report=report,
    )


def test_golay_and_mls_probes_obey_minus_20_dbfs_ceiling() -> None:
    """Both Golay-2048 and MLS-2047 probes stay strictly within -20 dBFS and ~3 s."""

    a, b = fluctara_engine.py_generate_golay_pair(2048)
    assert len(a) == len(b) == 2048
    mls = fluctara_engine.py_generate_mls_11()
    assert len(mls) == 2047

    for probe_kind in ("golay_pair_2048", "mls_2047"):
        plan = fluctara_engine.py_build_loopback_probe(48_000, probe_kind, 0.1, 3)
        assert max(abs(x) for x in plan["samples"]) <= 0.10001
        assert plan["total_capture_samples"] == 144_000
        assert abs(plan["duration_s"] - 3.0) < 1e-6

    with pytest.raises(ValueError, match="amplitude"):
        fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.25, 3)
    with pytest.raises(ValueError, match="probe_kind"):
        fluctara_engine.py_build_loopback_probe(48_000, "chirp", 0.1, 3)
    with pytest.raises(ValueError, match="power of two"):
        fluctara_engine.py_generate_golay_pair(1000)


@pytest.mark.parametrize(
    ("delays_ms", "gain", "noise_std", "expected_admitted", "expected_reason", "expected_ms"),
    [
        ([14.48, 14.50, 14.52], 0.8, 0.03, True, "none", 14.5),
        ([37.96, 38.00, 38.04], -0.7, 0.03, True, "none", 38.0),
        ([39.98, 39.98, 39.98], 0.8, 0.0, False, "round_trip_exceeded_40ms", 39.98),
        ([184.9, 185.0, 185.1], 0.8, 0.02, False, "round_trip_exceeded_40ms", 185.0),
        ([14.5, 14.5, 14.5], 0.0, 0.05, False, "insufficient_snr", None),
        ([10.0, 22.0, 34.0], 0.8, 0.01, False, "excessive_jitter", 22.0),
    ],
)
def test_golay_loopback_accuracy_refusals_and_rust_python_report_parity(
    delays_ms: list[float],
    gain: float,
    noise_std: float,
    expected_admitted: bool,
    expected_reason: str,
    expected_ms: float | None,
) -> None:
    """Golay captures hit < 0.5 ms accuracy and match Rust/Python reports byte-for-byte."""

    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    recorded = _simulate_capture(plan, delays_ms, gain=gain, noise_std=noise_std)
    res = fluctara_engine.py_analyze_loopback_capture(recorded, 48_000, "golay_pair_2048", 0.1, 3)

    assert res["upper_bound_admitted"] is expected_admitted
    assert res["refusal_reason"] == expected_reason
    if expected_ms is not None:
        assert abs(res["round_trip_latency_ms"] - expected_ms) < 0.5

    rust_json = fluctara_engine.py_build_loopback_timing_report_json(
        recorded,
        "Wired Studio Headphones",
        NOW_ISO,
        EXPIRES_ISO,
        sample_rate_hz=48_000,
        probe_kind="golay_pair_2048",
        amplitude=0.1,
        repeats=3,
        environment_tag="browser-audio-loopback",
    )
    rust_report = parse_timing_report(rust_json)
    py_report = build_loopback_upper_bound_report(
        output_device_label="Wired Studio Headphones",
        sample_rate_hz=48_000,
        per_run_latencies_ms=res["per_run_latencies_ms"],
        jitter_ms=res["jitter_ms"],
        peak_to_sidelobe_db=res["min_pslr_db"],
        probe_kind="golay_pair_2048",
        observed_at=NOW,
        expires_at=EXPIRES,
        environment_tag="browser-audio-loopback",
    )
    assert rust_report.report_id == py_report.report_id
    assert rust_report.exact_setup_ref == py_report.exact_setup_ref
    assert rust_report.report_sha256 == py_report.report_sha256
    assert canonical_timing_report_json(rust_report) == canonical_timing_report_json(py_report)

    actuator = next(s for s in py_report.stages if s.stage is TimingStage.ACTUATOR)
    assert py_report.phase is EvidencePhase.LOOPBACK
    if expected_admitted:
        assert actuator.state is TimingResultState.WITHIN_BUDGET
        assert py_report.total.state is TimingResultState.INSUFFICIENT_EVIDENCE
    else:
        assert actuator.state is TimingResultState.EXCEEDS_BUDGET
        assert py_report.total.state is TimingResultState.EXCEEDS_BUDGET


def test_rust_report_builder_takes_probe_settings_only_as_known_keywords() -> None:
    """The native report builder refuses positional or unknown probe settings with TypeError."""

    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    recorded = _simulate_capture(plan, [7.0, 7.0, 7.0], gain=0.5, noise_std=0.0)
    defaults_json = fluctara_engine.py_build_loopback_timing_report_json(
        recorded, "Wired Studio Headphones", NOW_ISO, EXPIRES_ISO
    )
    explicit_json = fluctara_engine.py_build_loopback_timing_report_json(
        recorded,
        "Wired Studio Headphones",
        NOW_ISO,
        EXPIRES_ISO,
        sample_rate_hz=48_000,
        probe_kind="golay_pair_2048",
        amplitude=0.1,
        repeats=3,
        environment_tag="browser-audio-loopback",
    )
    assert defaults_json == explicit_json

    # These calls break the typed signature on purpose, so they use the binding untyped.
    build_untyped: Callable[..., object] = fluctara_engine.py_build_loopback_timing_report_json
    with pytest.raises(TypeError, match="positional"):
        build_untyped(recorded, "Wired Studio Headphones", NOW_ISO, EXPIRES_ISO, 48_000)
    with pytest.raises(TypeError, match="unexpected keyword argument 'sample_rate'"):
        build_untyped(recorded, "Wired Studio Headphones", NOW_ISO, EXPIRES_ISO, sample_rate=48_000)
    with pytest.raises(TypeError):
        build_untyped(recorded, "Wired Studio Headphones", NOW_ISO, EXPIRES_ISO, repeats="three")


def test_mls_2047_loopback_parity_and_default_expiry() -> None:
    """MLS-2047 captures verify sub-0.5 ms accuracy and default 30-day expiry."""

    plan = fluctara_engine.py_build_loopback_probe(48_000, "mls_2047", 0.1, 3)
    recorded = _simulate_capture(plan, [14.5, 14.5, 14.5], gain=0.8, noise_std=0.02, seed=0x55AA)
    res = fluctara_engine.py_analyze_loopback_capture(recorded, 48_000, "mls_2047", 0.1, 3)
    assert res["upper_bound_admitted"] is True
    assert abs(res["round_trip_latency_ms"] - 14.5) < 0.5

    py_report = build_loopback_upper_bound_report(
        output_device_label="USB DAC Headphones",
        sample_rate_hz=48_000,
        per_run_latencies_ms=res["per_run_latencies_ms"],
        jitter_ms=res["jitter_ms"],
        peak_to_sidelobe_db=res["min_pslr_db"],
        probe_kind="mls_2047",
        observed_at=NOW,
    )
    assert py_report.expires_at == EXPIRES


def test_build_loopback_upper_bound_report_rejects_invalid_inputs() -> None:
    """Helper rejects empty labels, bad probe kind, out-of-range rates, naive/inverted times."""

    valid: dict[str, Any] = {
        "output_device_label": "Studio",
        "sample_rate_hz": 48_000,
        "per_run_latencies_ms": [14.5],
        "jitter_ms": 0.1,
        "peak_to_sidelobe_db": 35.0,
        "probe_kind": "golay_pair_2048",
        "observed_at": NOW,
        "expires_at": EXPIRES,
        "environment_tag": "browser-audio-loopback",
    }
    cases: list[tuple[dict[str, Any], str]] = [
        ({"output_device_label": "   "}, "output_device_label"),
        ({"environment_tag": "  "}, "environment_tag"),
        ({"probe_kind": "chirp"}, "probe_kind"),
        ({"sample_rate_hz": 8_000}, "sample_rate_hz"),
        ({"per_run_latencies_ms": []}, "per_run_latencies_ms"),
        ({"per_run_latencies_ms": [-1.0]}, "finite and non-negative"),
        ({"jitter_ms": float("nan")}, "jitter_ms"),
        ({"peak_to_sidelobe_db": -2.0}, "peak_to_sidelobe_db"),
        ({"observed_at": datetime(2026, 11, 27, 8, 0)}, "observed_at"),
        ({"expires_at": datetime(2026, 12, 27, 8, 0)}, "expires_at"),
        ({"expires_at": NOW}, "strictly follow"),
    ]
    for override, match in cases:
        with pytest.raises(TimingAnalysisError, match=match):
            build_loopback_upper_bound_report(**(valid | override))


def test_audio_loopback_component_refuses_spoofing_and_mismatches() -> None:
    """Contract refuses spoofed 185 ms A2DP, low SNR, jitter, and mismatched reports."""

    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    ok_comp = _component_from_capture(_simulate_capture(plan, [14.5, 14.5, 14.5]))
    a2dp_comp = _component_from_capture(_simulate_capture(plan, [185.0, 185.0, 185.0]))
    snr_comp = _component_from_capture(_simulate_capture(plan, [14.5], gain=0.0, noise_std=0.05))
    jitter_comp = _component_from_capture(_simulate_capture(plan, [10.0, 22.0, 34.0]))

    assert ok_comp.upper_bound_admitted is True
    assert a2dp_comp.upper_bound_admitted is False
    assert snr_comp.upper_bound_admitted is False
    assert jitter_comp.upper_bound_admitted is False

    base_ok = ok_comp.model_dump(mode="json", by_alias=True)
    base_a2dp = a2dp_comp.model_dump(mode="json", by_alias=True)
    base_snr = snr_comp.model_dump(mode="json", by_alias=True)
    base_jitter = jitter_comp.model_dump(mode="json", by_alias=True)

    # Spoofing admission on 185 ms A2DP fails closed.
    with pytest.raises(ValidationError, match="contradicts"):
        AudioLoopbackComponent.model_validate(base_a2dp | {"upper_bound_admitted": True})
    with pytest.raises(ValidationError, match="contradicts"):
        AudioLoopbackComponent.model_validate(base_a2dp | {"refusal_reason": "none"})
    # Concrete optional output_sink_id is preserved; blank or oversized IDs fail closed.
    pinned = AudioLoopbackComponent.model_validate(
        base_ok | {"output_sink_id": "  usb-dac-wired-1  "}
    )
    assert pinned.output_sink_id == "usb-dac-wired-1"
    unpinned = AudioLoopbackComponent.model_validate(base_ok | {"output_sink_id": None})
    assert unpinned.output_sink_id is None
    with pytest.raises(ValidationError, match="output_sink_id"):
        AudioLoopbackComponent.model_validate(base_ok | {"output_sink_id": "   "})
    with pytest.raises(ValidationError):
        AudioLoopbackComponent.model_validate(base_ok | {"output_sink_id": "x" * 129})

    # Blank label
    with pytest.raises(ValidationError, match="non-empty"):
        AudioLoopbackComponent.model_validate(base_ok | {"output_device_label": "   "})
    # max < median
    with pytest.raises(ValidationError, match="below median"):
        AudioLoopbackComponent.model_validate(
            base_ok | {"round_trip_latency_ms": 20.0, "max_round_trip_latency_ms": 15.0}
        )
    # Wrong setup ref (e.g. swapping device label without matching timing report)
    with pytest.raises(ValidationError, match="exact_setup_ref"):
        AudioLoopbackComponent.model_validate(base_ok | {"output_device_label": "Other Device"})
    # Wrong repeat count vs trace_count
    with pytest.raises(ValidationError, match="trace_count"):
        AudioLoopbackComponent.model_validate(base_ok | {"repeats": 2})
    # Pairing low-SNR metrics with a passing timing report is refused.
    with pytest.raises(ValidationError, match="low-SNR"):
        AudioLoopbackComponent.model_validate(
            base_snr | {"timing_report": base_ok["timing_report"]}
        )
    # Pairing over-40 ms metrics with a passing timing report is refused.
    with pytest.raises(ValidationError, match="over-40ms"):
        AudioLoopbackComponent.model_validate(
            base_a2dp | {"timing_report": base_ok["timing_report"]}
        )
    # Pairing high-jitter metrics with a passing timing report is refused.
    with pytest.raises(ValidationError, match="high-jitter"):
        AudioLoopbackComponent.model_validate(
            base_jitter | {"timing_report": base_ok["timing_report"]}
        )
    # Pairing admitted metrics with a failing timing report is refused.
    with pytest.raises(ValidationError, match="within_budget"):
        AudioLoopbackComponent.model_validate(
            base_ok | {"timing_report": base_a2dp["timing_report"]}
        )
    # Pairing admitted metrics whose max latency disagrees with the timing report is refused.
    with pytest.raises(ValidationError, match="disagrees"):
        AudioLoopbackComponent.model_validate(base_ok | {"max_round_trip_latency_ms": 25.0})

    # Wrong phase / budget_id / measure_qualification_id on timing_report
    other_report = build_loopback_upper_bound_report(
        output_device_label="Wired Studio Headphones",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[14.5, 14.5, 14.5],
        jitter_ms=0.0,
        peak_to_sidelobe_db=50.0,
        observed_at=NOW,
    )
    from fluctara.contracts.timing_qualification import timing_report_digest

    def resign(updates: dict[str, Any]) -> dict[str, Any]:
        draft = other_report.model_copy(update=updates)
        raw = draft.model_dump(mode="json", by_alias=True)
        raw["report_sha256"] = timing_report_digest(draft)
        return raw

    wrong_phase = resign({"phase": EvidencePhase.REPLAY})
    with pytest.raises(ValidationError, match="EvidencePhase.LOOPBACK"):
        AudioLoopbackComponent.model_validate(base_ok | {"timing_report": wrong_phase})

    wrong_budget = resign(
        {"budget": other_report.budget.model_copy(update={"budget_id": "custom.budget.v1"})}
    )
    with pytest.raises(ValidationError, match="budget_id"):
        AudioLoopbackComponent.model_validate(base_ok | {"timing_report": wrong_budget})

    wrong_measure = resign({"measure_qualification_id": "other.measure.v1"})
    with pytest.raises(ValidationError, match="measure_qualification_id"):
        AudioLoopbackComponent.model_validate(base_ok | {"timing_report": wrong_measure})


def test_calibration_passport_custody_persists_loopback_without_setting_calibrated_anchors() -> (
    None
):
    """User-attested loopback persists in CalibrationPassport and never sets calibrated_anchors."""

    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    comp = _component_from_capture(
        _simulate_capture(plan, [14.5, 14.5, 14.5]),
        output_sink_id="usb-dac-wired-1",
    )

    service = CalibrationPassportService()
    saved = service.record(
        "alice",
        CalibrationPassportInput(
            idempotency_key="loopback.1",
            expected_revision=0,
            components=CalibrationComponents(audio_loopback=comp),
        ),
        display_profile_exists=lambda _id: False,
        now=NOW,
    )
    assert saved.revision == 1
    assert saved.calibrated_anchors is False
    assert not measured_anchors(saved.components)
    assert saved.components.audio_loopback is not None
    assert saved.components.audio_loopback.upper_bound_admitted is True
    assert saved.components.audio_loopback.provenance == "user_attested_loopback"

    # A timing_report observed_at too far in the future is rejected even if measured_at is valid.
    future_comp = _component_from_capture(
        _simulate_capture(plan, [14.5, 14.5, 14.5]),
        observed_at=NOW + timedelta(minutes=15),
    )
    future_with_past_measured = future_comp.model_copy(update={"measured_at": NOW})
    with pytest.raises(CalibrationPassportConflictError, match="observed_at is in the future"):
        service.record(
            "alice",
            CalibrationPassportInput(
                idempotency_key="loopback.2",
                expected_revision=1,
                components=CalibrationComponents(audio_loopback=future_with_past_measured),
            ),
            display_profile_exists=lambda _id: False,
            now=NOW,
        )


def test_calibration_passport_http_route_round_trips_audio_loopback(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST and GET /api/v1/calibration/passport round-trip user-attested audio_loopback."""

    from fluctara.api.v1.calibration_passport import _service
    from fluctara.api.v1.privacy import reset_rights_store
    from fluctara.platform.auth import create_token
    from fluctara.server import _AUTH_SECRET, create_app

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "loopback-route-test-key")
    reset_rights_store()
    app = create_app()
    svc = CalibrationPassportService()
    app.dependency_overrides[_service] = lambda: svc

    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('alice-loopback', _AUTH_SECRET)}"
    granted = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-PERSONALISE", "granted": True}
    )
    assert granted.status_code == 200, granted.text
    plan = fluctara_engine.py_build_loopback_probe(48_000, "golay_pair_2048", 0.1, 3)
    comp = _component_from_capture(
        _simulate_capture(plan, [14.5, 14.5, 14.5]),
        observed_at=datetime.now(UTC).replace(microsecond=0),
    )
    payload = {
        "idempotency_key": "http.loopback.1",
        "expected_revision": 0,
        "components": {"audio_loopback": comp.model_dump(mode="json", by_alias=True)},
    }
    resp = client.post("/api/v1/calibration/passport", json=payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["calibrated_anchors"] is False
    assert body["components"]["audio_loopback"]["upper_bound_admitted"] is True
    assert body["components"]["audio_loopback"]["provenance"] == "user_attested_loopback"

    got = client.get("/api/v1/calibration/passport")
    assert got.status_code == 200
    assert json.loads(json.dumps(got.json()["passport"])) == body
