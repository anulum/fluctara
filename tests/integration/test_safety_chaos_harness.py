# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Software Safety Chaos Harness Integration Tests
"""Verify BrainFlow, LSL, SAB WASM ring, hot-swap, safety cutoff, and replay chaos drills."""

from __future__ import annotations

import hashlib
import json
import os
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from tools.hil_metrology.chaos_harness import (
    CHAOS_REPORT_SCHEMA_V1,
    drill_audio_route_hot_swap,
    drill_brainflow_synthetic_drop,
    drill_lsl_stream_drop,
    drill_replay_timing_qualification,
    drill_sab_ring_overflow_and_quality_latch,
    drill_safety_supervisor_immediate_optical_cutoff,
    main,
    run_safety_chaos_suite,
)

from fluctara.closedloop.trust import ControlAdmission, ControlTrustGate
from fluctara.contracts.timing_qualification import TimingResultState, TimingStage

SCHEMA_PATH = Path("schemas/fluctara.timing-qualification.v1.schema.json")


def _broken_overflow_detector(
    _gate: ControlTrustGate,
    _dropped_slots: int,
    _now_ns: int,
) -> ControlAdmission:
    """Return ADMIT without latching OFF to model a broken overflow fault handler."""
    return ControlAdmission.ADMIT


def _canonical_sha256(payload: dict[str, Any]) -> str:
    """Recompute the canonical SHA-256 hex digest of a chaos report body."""
    body = {k: v for k, v in payload.items() if k != "report_sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def test_brainflow_and_lsl_transport_drop_drills_latch_off_and_restore_env() -> None:
    """Real BrainFlow and LSL disconnects latch OFF, emit receipts, and restore env state."""
    saved_env = os.environ.get("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS")
    try:
        os.environ["FLUCTARA_LOCAL_HARDWARE_TRANSPORTS"] = "0"
        bf_res = drill_brainflow_synthetic_drop()
        assert bf_res.passed is True, bf_res.detail
        assert bf_res.metrics["admitted_frames"] >= 2
        assert bf_res.metrics["after_drop_admission"] == "off"
        assert bf_res.metrics["latched_off"] is True
        assert str(bf_res.metrics["detection_ref"]).startswith("receipt.brainflow.")
        assert os.environ.get("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS") == "0"

        os.environ.pop("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS", None)
        lsl_res = drill_lsl_stream_drop(stall_timeout_s=0.25)
        assert lsl_res.passed is True, lsl_res.detail
        assert lsl_res.metrics["admitted_frames"] >= 2
        assert lsl_res.metrics["loss_reasons"] == ["stalled"]
        assert lsl_res.metrics["adapter_connected_after_stall"] is False
        assert lsl_res.metrics["latched_off"] is True
        assert str(lsl_res.metrics["detection_ref"]).startswith("receipt.lsl.stall.")
        assert "FLUCTARA_LOCAL_HARDWARE_TRANSPORTS" not in os.environ
    finally:
        os.environ.update(
            {"FLUCTARA_LOCAL_HARDWARE_TRANSPORTS": saved_env} if saved_env is not None else {}
        )
        os.environ.pop("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS", None) if saved_env is None else None


def test_sab_ring_overflow_and_quality_latch_drill_silences_wasm_until_atomic_reset() -> None:
    """Real SharedArrayBuffer ring overflow silences WASM output until atomic trust reset."""
    res = drill_sab_ring_overflow_and_quality_latch()
    assert res.passed is True, res.detail
    assert res.metrics["sab_pre_overflow_admitted"] is True
    assert float(res.metrics["sab_pre_overflow_peak_pcm"]) > 0.0
    assert res.metrics["sab_dropped_slots"] == 4
    assert res.metrics["sab_post_overflow_trust_code"] == 2
    assert float(res.metrics["sab_post_overflow_peak_pcm"]) == 0.0
    assert res.metrics["sab_clean_while_latched_trust_code"] == 2
    assert res.metrics["sab_post_atomic_reset_trust_code"] == 0
    assert res.metrics["python_single_fault_admission"] == "hold"
    assert res.metrics["python_burst_latched_admission"] == "off"
    assert res.metrics["python_ring_overflow_admission"] == "off"
    assert str(res.metrics["loss_detection_ref"]).startswith("receipt.sab.loss.")
    assert str(res.metrics["buffering_detection_ref"]).startswith("receipt.quality.buffering.")


def test_audio_route_hot_swap_drill_refuses_a2dp_and_unmeasured_sinks() -> None:
    """Mid-session audio route hot-swaps refuse A2DP and unmeasured sinks until requalified."""
    res = drill_audio_route_hot_swap()
    assert res.passed is True, res.detail
    assert res.metrics["wired_initial_refusal_code"] == 0
    assert float(res.metrics["wired_initial_peak_pcm"]) > 0.0
    assert int(res.metrics["a2dp_hot_swap_refusal_code"]) != 0
    assert float(res.metrics["a2dp_hot_swap_peak_pcm"]) == 0.0
    assert res.metrics["a2dp_loopback_actuator_state"] == "exceeds_budget"
    assert res.metrics["unmeasured_hot_swap_refusal_code"] == 4
    assert float(res.metrics["unmeasured_hot_swap_peak_pcm"]) == 0.0
    assert res.metrics["requalified_wired_refusal_code"] == 0
    assert float(res.metrics["requalified_wired_peak_pcm"]) > 0.0
    assert res.metrics["passport_revisions"] == [1, 2]
    assert res.metrics["calibrated_anchors"] is False
    assert str(res.metrics["drift_detection_ref"]).startswith("receipt.route.drift.")


def test_safety_supervisor_drill_enforces_zero_ms_optical_cutoff_and_verified_flight_chain() -> (
    None
):
    """Verify 0 ms optical cutoff on trip, monotonic 3 s audio ramp, and flight-chain validity."""
    res = drill_safety_supervisor_immediate_optical_cutoff()
    assert res.passed is True, res.detail
    assert float(res.metrics["baseline_optical_scale"]) == 1.0
    assert float(res.metrics["baseline_audio_scale"]) == 1.0
    assert float(res.metrics["trip_frame_optical_scale"]) == 0.0
    assert 0.0 < float(res.metrics["trip_frame_audio_scale"]) <= 1.0
    ramp_scales = [float(x) for x in res.metrics["grounding_ramp_audio_scales"]]
    assert len(ramp_scales) == 4
    assert ramp_scales == sorted(ramp_scales, reverse=True)
    assert ramp_scales[0] > ramp_scales[-1] == 0.0
    assert res.metrics["early_resume_code"] == 0
    assert res.metrics["clock_regression_confirm_code"] == 2
    assert res.metrics["clock_regression_stop_code"] == 0
    assert float(res.metrics["clean_tick_while_latched_optical"]) == 0.0
    assert float(res.metrics["clean_tick_while_latched_audio"]) == 0.0
    assert res.metrics["post_ramp_confirmed_resume_code"] == 1
    assert res.metrics["flight_bundle_verified"] is True
    assert len(str(res.metrics["flight_head_hash"])) == 64
    assert str(res.metrics["clock_reset_detection_ref"]).startswith("receipt.supervisor.clock.")


def test_replay_timing_qualification_measures_real_stages_and_validates_partner_schema() -> None:
    """Replay timing report preserves real host clock ticks and validates Draft 2020-12 schema."""
    res, report = drill_replay_timing_qualification()
    assert res.passed is True, res.detail
    assert res.metrics["replay_stages_within_budget"] is True
    assert res.metrics["hardware_stages_unavailable"] is True
    assert len(str(res.metrics["compiled_ir_sha256"])) == 64
    assert res.metrics["edge_store_integrity_verified"] is True

    stage_bounds = res.metrics["measured_stage_tick_bounds"]
    prev_end = 0
    for stage_name in (
        TimingStage.SENSOR_TO_FRAME.value,
        TimingStage.CLOCK_CORRECTION.value,
        TimingStage.CONTROLLER.value,
        TimingStage.PROTOCOL_COMPILE.value,
        TimingStage.SCHEDULER.value,
    ):
        start_ns, end_ns = stage_bounds[stage_name]
        assert start_ns >= prev_end
        assert end_ns > start_ns
        prev_end = end_ns

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        report.model_dump(mode="json", by_alias=True)
    )


def test_broken_fault_handlers_fail_closed_and_cli_module_writes_verified_bundle(
    tmp_path: Path,
) -> None:
    """Broken fault handlers fail closed, and CLI plus __main__ write digested report bundles."""
    failed_res, failed_report = drill_replay_timing_qualification(
        overflow_detector=_broken_overflow_detector
    )
    assert failed_res.passed is False
    scheduler_stage = next(
        stage for stage in failed_report.stages if stage.stage is TimingStage.SCHEDULER
    )
    assert scheduler_stage.state is TimingResultState.EXCEEDS_BUDGET
    assert scheduler_stage.undetected_faults == 1

    failed_suite = run_safety_chaos_suite(overflow_detector=_broken_overflow_detector)
    assert failed_suite.all_passed is False

    failed_out = tmp_path / "failed_chaos.json"
    assert main(["--simulate-broken-overflow-latch", "--output", str(failed_out)]) == 1
    failed_loaded = json.loads(failed_out.read_text(encoding="utf-8"))
    assert failed_loaded["all_passed"] is False
    assert failed_loaded["report_sha256"] == _canonical_sha256(failed_loaded)

    out_file = tmp_path / "chaos_evidence.json"
    assert main(["--output", str(out_file)]) == 0
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["schema"] == CHAOS_REPORT_SCHEMA_V1
    assert loaded["all_passed"] is True
    assert len(loaded["drills"]) == 6
    assert loaded["report_sha256"] == _canonical_sha256(loaded)

    main_out = tmp_path / "main_module.json"
    saved_argv = list(sys.argv)
    try:
        sys.argv = ["chaos_harness.py", "--output", str(main_out)]
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(
                str(Path("tools/hil_metrology/chaos_harness.py")),
                run_name="__main__",
            )
        assert exc_info.value.code == 0
    finally:
        sys.argv = saved_argv
    assert main_out.is_file()
