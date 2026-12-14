# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Software Safety Chaos Harness
"""Reproducible software fault-injection drills against the live Fluctara runtime stack.

Executes six real-surface safety chaos drills without test doubles:

1. **BrainFlow synthetic disconnect drill** — streams live frames from BrainFlow's
   ``SYNTHETIC_BOARD`` through :class:`BrainFlowAdapter`, :class:`AcquisitionMonitor`,
   and :class:`ControlTrustGate`, halts the stream, and verifies staleness latches
   ``ControlAdmission.OFF``.
2. **LSL stream drop and stall drill** — publishes live chunks from an in-process
   ``pylsl.StreamOutlet`` into :class:`LslAdapter`, halts publication, and verifies
   single-shot ``STREAM_LOST_STALLED`` detection plus latched ``OFF`` admission.
3. **SharedArrayBuffer ring overflow and quality latch drill** — drives a real
   64-slot atomic ``SharedArrayBuffer`` SPSC ring into the compiled
   ``fluctara_worklet_wasm_bg.wasm`` AudioWorklet engine via Node alongside Python
   :class:`ControlTrustGate`, proving ring overflow latches ``Off``, silences stereo
   output without auto-restart, and requires explicit atomic trust reset.
4. **Audio output route hot-swap drill** — drives live route profile transitions
   (calibrated wired -> Bluetooth A2DP -> unmeasured sink -> requalified wired)
   through ``fluctara_worklet_wasm_bg.wasm``, :func:`build_loopback_upper_bound_report`,
   and :class:`CalibrationPassportService`.
5. **Physiological safety supervisor immediate optical cutoff drill** — drives the
   compiled ``PhysiologicalSafetySupervisor`` inside ``fluctara_worklet_wasm_bg.wasm``
   through sustained EEG rail fault, ``0 ms`` immediate optical cutoff, monotonic
   ``3.0 s`` audio/haptic grounding ramp, clock-regression refusal, latched idle
   non-auto-restart, confirmed resume, and Python
   :func:`verify_flight_record_bundle` SHA-256 chain validation.
6. **Replay timing qualification and live fault-receipt drill** — runs and times all
   five software replay stages (``SENSOR_TO_FRAME``, ``CLOCK_CORRECTION``,
   ``CONTROLLER``, ``PROTOCOL_COMPILE``, ``SCHEDULER``) using actual host monotonic
   clock observations while keeping physical hardware boundaries honestly
   ``unavailable``, and binds the five required timing fault classes directly to live
   runtime detection outcomes and cryptographic receipts.

Physical hardware-in-the-loop bench loopback and optical or acoustic metrology
require dedicated physical instrumentation and remain strictly separated.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import pylsl
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.closedloop.trust import ControlAdmission, ControlTrustGate, TrustDecision, TrustPolicy
from fluctara.contracts.calibration_passport import (
    AudioLoopbackComponent,
    AudioLoopbackProbeKind,
    AudioLoopbackRefusalReason,
    CalibrationComponents,
    CalibrationPassportInput,
    measured_anchors,
)
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.contracts.protocol_package import ProtocolCompilationRequest, ProtocolPackageV1
from fluctara.contracts.timing_qualification import (
    LOOPBACK_ROUND_TRIP_UPPER_BOUND,
    EvidencePhase,
    TimestampAuthority,
    TimingFaultKind,
    TimingQualificationReport,
    TimingQualificationRequest,
    TimingResultState,
    TimingStage,
    canonical_timing_report_json,
    timing_report_digest,
)
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionState
from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import STREAM_LOST_STALLED
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.edge_runtime.contracts import (
    AttestationLevel,
    EdgePackageUpdate,
    edge_package_update_digest,
)
from fluctara.edge_runtime.runtime import EdgeRuntime
from fluctara.edge_runtime.store import EdgeRuntimeStore
from fluctara.embed.contract import BiometricReading
from fluctara.embed.session import RegulationSession
from fluctara.personalization.calibration_passport import CalibrationPassportService
from fluctara.protocol_compiler import compile_protocol_package
from fluctara.safety.flight_recorder import verify_flight_record_bundle
from fluctara.timing import analyze_timing
from fluctara.timing.analysis import build_loopback_upper_bound_report

CHAOS_REPORT_SCHEMA_V1: Literal["fluctara.safety-chaos-report.v1"] = (
    "fluctara.safety-chaos-report.v1"
)
"""Canonical schema version for software safety chaos evidence bundles."""

_REPO_ROOT = Path(__file__).resolve().parents[2]
_WORKLET_WASM_PATH = (
    _REPO_ROOT / "src" / "fluctara" / "static" / "wasm" / ("fluctara_worklet_wasm_bg.wasm")
)
_PROTOCOL_FIXTURE_PATH = _REPO_ROOT / "tests" / "fixtures" / "protocol_package_v1_examples.json"
_DEFAULT_DRILL_TIMEOUT_S = 4.0
_EDGE_FIXTURE_TIME = datetime(2026, 7, 30, 19, 0, tzinfo=UTC)

OverflowDetector = Callable[[ControlTrustGate, int, int], ControlAdmission]
"""Callable signature used to invoke or fault-inject ring-overflow trust detection."""

_NODE_SAB_RING_SCRIPT = r"""
const fs = require("node:fs");
const wasmBytes = fs.readFileSync(process.argv[1]);
const mod = new WebAssembly.Module(wasmBytes);
const inst = new WebAssembly.Instance(mod, {});
const wex = inst.exports;

const RING_CAPACITY = 64;
const RING_MASK = 63;
const RING_SLOT_STRIDE = 72;
const RING_SAMPLE_OFFSET = 8;

const ringSab = new SharedArrayBuffer(32 + RING_CAPACITY * RING_SLOT_STRIDE * 8);
const ringHeader = new Int32Array(ringSab, 0, 8);
const ringSlots = new Float64Array(ringSab, 32, RING_CAPACITY * RING_SLOT_STRIDE);

function pushSlot(slotIdx, samples, rateHz, uncertaintyNs, qualityCode, enqueueMs) {
  const writeSeq = Atomics.load(ringHeader, 0);
  const readSeq = Atomics.load(ringHeader, 1);
  if (((writeSeq - readSeq) >>> 0) >= RING_CAPACITY) {
    Atomics.add(ringHeader, 2, 1);
    return false;
  }
  const base = (writeSeq & RING_MASK) * RING_SLOT_STRIDE;
  ringSlots[base] = slotIdx;
  ringSlots[base + 1] = rateHz;
  ringSlots[base + 2] = samples.length;
  ringSlots[base + 3] = uncertaintyNs;
  ringSlots[base + 4] = qualityCode;
  ringSlots[base + 5] = enqueueMs;
  for (let i = 0; i < samples.length; i += 1) {
    ringSlots[base + RING_SAMPLE_OFFSET + i] = samples[i];
  }
  Atomics.store(ringHeader, 0, (writeSeq + 1) | 0);
  return true;
}

const h = wex.closedloop_worklet_create(48000, 1);
wex.closedloop_worklet_set_route_profile(h, 8.0, false, true);
wex.closedloop_worklet_set_pac_parameters(h, 0.0, 0.8);
wex.closedloop_worklet_configure_slot(h, 1, 1, 6.0, 0.004, 0.001, 1);

let lastOverflowCount = 0;
let lastTrustResetSeq = 0;

function drainRing(nowMs) {
  const resetSeq = Atomics.load(ringHeader, 3);
  if (resetSeq !== lastTrustResetSeq) {
    lastTrustResetSeq = resetSeq;
    lastOverflowCount = Atomics.load(ringHeader, 2);
    wex.closedloop_worklet_reset_trust(h);
  }
  const overflowCount = Atomics.load(ringHeader, 2);
  const overflowDelta = (overflowCount - lastOverflowCount) >>> 0;
  if (overflowDelta > 0) {
    lastOverflowCount = overflowCount;
    wex.closedloop_worklet_report_ring_overflow(h, overflowDelta, nowMs);
  }
  const writeSeq = Atomics.load(ringHeader, 0);
  let readSeq = Atomics.load(ringHeader, 1);
  let drained = 0;
  while (readSeq !== writeSeq && drained < RING_CAPACITY) {
    const base = (readSeq & RING_MASK) * RING_SLOT_STRIDE;
    const slotIdx = Math.trunc(ringSlots[base]);
    const rateHz = ringSlots[base + 1];
    const count = Math.min(64, Math.max(0, Math.trunc(ringSlots[base + 2])));
    const uncertaintyNs = ringSlots[base + 3];
    const qualityCode = Math.trunc(ringSlots[base + 4]);
    const enqueueMs = ringSlots[base + 5];
    const stg = new Float64Array(
      wex.memory.buffer,
      wex.closedloop_worklet_ingest_staging_ptr(h),
      count,
    );
    for (let i = 0; i < count; i += 1) {
      stg[i] = ringSlots[base + RING_SAMPLE_OFFSET + i];
    }
    wex.closedloop_worklet_ingest_staged_samples(
      h,
      slotIdx,
      count,
      rateHz,
      uncertaintyNs,
      qualityCode,
      enqueueMs,
    );
    readSeq = (readSeq + 1) | 0;
    Atomics.store(ringHeader, 1, readSeq);
    drained += 1;
  }
}

function renderAndInspect(nowMs, settleQuanta = 8) {
  let peak = 0.0;
  let trustCode = -1;
  const telLen = wex.closedloop_worklet_telemetry_len();
  for (let q = 0; q < settleQuanta; q += 1) {
    wex.closedloop_worklet_render_quantum(h, 128, nowMs + (q * 128 * 1000.0) / 48000.0);
    const left = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_left_out_ptr(h), 128);
    const right = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_right_out_ptr(h), 128);
    const telPtr = wex.closedloop_worklet_telemetry_ptr(h);
    const tel = new Float64Array(wex.memory.buffer, telPtr, telLen);
    trustCode = Math.trunc(tel[1]);
    peak = 0.0;
    for (let i = 0; i < 128; i += 1) {
      peak = Math.max(peak, Math.abs(left[i]), Math.abs(right[i]));
    }
  }
  return { trustCode, peakPcm: peak };
}

function thetaChunk(offset, count) {
  const arr = new Array(count);
  for (let i = 0; i < count; i += 1) {
    arr[i] = 35.0 * Math.cos(2.0 * Math.PI * 6.0 * (offset + i) / 250.0);
  }
  return arr;
}

// 1. Clean SAB streaming -> Admit + non-zero stereo PCM
for (let s = 0; s < 4; s += 1) {
  pushSlot(1, thetaChunk(s * 32, 32), 250.0, 500000.0, 0, 10.0 + s * 2.0);
}
drainRing(20.0);
const pre = renderAndInspect(20.0);

// 2. Overfill 64-slot SAB ring by 4 slots -> 4 dropped slots, Off latch, zero PCM
let dropped = 0;
for (let s = 0; s < 68; s += 1) {
  if (!pushSlot(1, thetaChunk(128 + s * 8, 8), 250.0, 500000.0, 0, 30.0 + s * 0.5)) {
    dropped += 1;
  }
}
drainRing(70.0);
const postOverflow = renderAndInspect(70.0);

// 3. Subsequent clean SAB slot MUST stay latched Off (zero auto-restart)
pushSlot(1, thetaChunk(800, 32), 250.0, 500000.0, 0, 100.0);
drainRing(102.0);
const cleanWhileLatched = renderAndInspect(102.0);

// 4. Atomic trust reset restores Admit on clean SAB slot
Atomics.add(ringHeader, 3, 1);
pushSlot(1, thetaChunk(832, 32), 250.0, 500000.0, 0, 130.0);
drainRing(132.0);
const postReset = renderAndInspect(132.0);

wex.closedloop_worklet_destroy(h);
console.log(
  JSON.stringify({
    preTrustCode: pre.trustCode,
    prePeakPcm: pre.peakPcm,
    droppedSlots: dropped,
    atomicOverflowCount: Atomics.load(ringHeader, 2),
    postOverflowTrustCode: postOverflow.trustCode,
    postOverflowPeakPcm: postOverflow.peakPcm,
    cleanWhileLatchedTrustCode: cleanWhileLatched.trustCode,
    cleanWhileLatchedPeakPcm: cleanWhileLatched.peakPcm,
    postResetTrustCode: postReset.trustCode,
    postResetPeakPcm: postReset.peakPcm,
  }),
);
"""

_NODE_AUDIO_HOT_SWAP_SCRIPT = r"""
const fs = require("node:fs");
const wasmBytes = fs.readFileSync(process.argv[1]);
const mod = new WebAssembly.Module(wasmBytes);
const inst = new WebAssembly.Instance(mod, {});
const wex = inst.exports;

const h = wex.closedloop_worklet_create(48000, 1);
wex.closedloop_worklet_set_pac_parameters(h, 0.0, 0.8);
wex.closedloop_worklet_configure_slot(h, 1, 1, 6.0, 0.004, 0.001, 1);

function feedAndRender(offset, nowMs, settleQuanta = 8) {
  const count = 64;
  const stg = new Float64Array(
    wex.memory.buffer,
    wex.closedloop_worklet_ingest_staging_ptr(h),
    count,
  );
  for (let i = 0; i < count; i += 1) {
    stg[i] = 35.0 * Math.cos(2.0 * Math.PI * 6.0 * (offset + i) / 250.0);
  }
  wex.closedloop_worklet_ingest_staged_samples(h, 1, count, 250.0, 500000.0, 0, nowMs - 2.0);
  const telLen = wex.closedloop_worklet_telemetry_len();
  let refusalCode = -1;
  let peak = 0.0;
  for (let q = 0; q < settleQuanta; q += 1) {
    wex.closedloop_worklet_render_quantum(h, 128, nowMs + (q * 128 * 1000.0) / 48000.0);
    const left = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_left_out_ptr(h), 128);
    const right = new Float32Array(wex.memory.buffer, wex.closedloop_worklet_right_out_ptr(h), 128);
    const telPtr = wex.closedloop_worklet_telemetry_ptr(h);
    const tel = new Float64Array(wex.memory.buffer, telPtr, telLen);
    refusalCode = Math.trunc(tel[3]);
    peak = 0.0;
    for (let i = 0; i < 128; i += 1) {
      peak = Math.max(peak, Math.abs(left[i]), Math.abs(right[i]));
    }
  }
  return { refusalCode, peakPcm: peak };
}

wex.closedloop_worklet_set_route_profile(h, 8.5, false, true);
const wiredInitial = feedAndRender(0, 10.0);

// Hot-swap A: Bluetooth A2DP sink (145 ms latency, is_bluetooth_a2dp = true)
wex.closedloop_worklet_set_route_profile(h, 145.0, true, true);
const a2dpSwap = feedAndRender(64, 40.0);

// Hot-swap B: unmeasured output sink (latency_measured = false)
wex.closedloop_worklet_set_route_profile(h, 0.0, false, false);
const unmeasuredSwap = feedAndRender(128, 70.0);

// Requalified wired sink (11.0 ms latency, measured)
wex.closedloop_worklet_set_route_profile(h, 11.0, false, true);
const requalifiedWired = feedAndRender(192, 100.0);

wex.closedloop_worklet_destroy(h);
console.log(
  JSON.stringify({
    wiredInitial,
    a2dpSwap,
    unmeasuredSwap,
    requalifiedWired,
  }),
);
"""

_NODE_SAFETY_SUPERVISOR_SCRIPT = r"""
const crypto = require("node:crypto");
const fs = require("node:fs");

const wasmBytes = fs.readFileSync(process.argv[1]);
const mod = new WebAssembly.Module(wasmBytes);
const inst = new WebAssembly.Instance(mod, {});
const wex = inst.exports;

function canonicalFlightEntryHash(tsMs, stateCode, reasonCode, optical, audio, haptic, prevBuf) {
  const payload = Buffer.alloc(66);
  payload.writeDoubleLE(tsMs, 0);
  payload.writeUInt8(stateCode & 255, 8);
  payload.writeUInt8(reasonCode & 255, 9);
  payload.writeDoubleLE(optical, 10);
  payload.writeDoubleLE(audio, 18);
  payload.writeDoubleLE(haptic, 26);
  prevBuf.copy(payload, 34);
  return crypto.createHash("sha256").update(payload).digest();
}

const h = wex.closedloop_worklet_create(48000, 1);
let prevHash = Buffer.alloc(32, 0);
const entries = [];

function recordDecision(tsMs) {
  const optical = wex.closedloop_worklet_safety_scale(h, 0);
  const audio = wex.closedloop_worklet_safety_scale(h, 1);
  const packed = Math.trunc(wex.closedloop_worklet_safety_scale(h, 2));
  const stateCode = packed & 255;
  const reasonCode = (packed >>> 8) & 255;
  const entryHash = canonicalFlightEntryHash(
    tsMs,
    stateCode,
    reasonCode,
    optical,
    audio,
    audio,
    prevHash,
  );
  entries.push({
    ts_ms: tsMs,
    state: stateCode,
    reason: reasonCode,
    optical_scale: optical,
    audio_scale: audio,
    haptic_scale: audio,
    prev_hash: prevHash.toString("hex"),
    entry_hash: entryHash.toString("hex"),
  });
  prevHash = entryHash;
  return { optical, audio, stateCode, reasonCode };
}

function evalSample(tsMs, hr, rmssd, eegPeakUv, quality) {
  const stg = new Float64Array(
    wex.memory.buffer,
    wex.closedloop_worklet_ingest_staging_ptr(h),
    7,
  );
  stg[0] = hr;
  stg[1] = rmssd;
  stg[2] = eegPeakUv;
  stg[3] = quality;
  stg[4] = 42.0;
  stg[5] = 115.0;
  stg[6] = 50.0;
  const accepted = wex.closedloop_worklet_evaluate_safety(h, tsMs, 0b11111);
  const snap = recordDecision(tsMs);
  return { accepted, ...snap };
}

// 1. Clean baseline monitoring
const baseline = evalSample(100.0, 72.0, 45.0, 15.0, 0.95);

// 2. Sustained EEG rail fault (> 250 uV) across the 3.0 s hold -> trips at 3200.0 ms
evalSample(200.0, 72.0, 45.0, 320.0, 0.95);
const tripFrame = evalSample(3200.0, 72.0, 45.0, 320.0, 0.95);

// 3. Monotonic 3.0 s grounding ramp (+500, +1500, +2500, +3000 ms)
const ramp500 = evalSample(3700.0, 72.0, 45.0, 15.0, 0.95);
const earlyResumeCode = wex.closedloop_worklet_confirm_safety_resume(h, 1, 4700.0);
const ramp1500 = recordDecision(4700.0);
const ramp2500 = evalSample(5700.0, 72.0, 45.0, 15.0, 0.95);
const ramp3000 = evalSample(6200.0, 72.0, 45.0, 15.0, 0.95);

// 4. Clean tick after ramp remains latched_idle (no auto-restart)
const cleanWhileLatched = evalSample(6250.0, 72.0, 45.0, 15.0, 0.95);

// 5. Clock-regression refusal (5000.0 < 6250.0)
const clockRegressionConfirmCode = wex.closedloop_worklet_confirm_safety_resume(h, 1, 5000.0);
const clockRegressionStopCode = wex.closedloop_worklet_manual_safety_stop(h, 5000.0);

// 6. Explicit post-ramp resume confirmation accepted
const postRampResumeCode = wex.closedloop_worklet_confirm_safety_resume(h, 1, 6300.0);
const postResume = recordDecision(6300.0);

wex.closedloop_worklet_destroy(h);

const bundle = {
  schema: "fluctara.safety-flight-record.v1",
  entries,
  window_anchor_hash: entries[0].entry_hash,
  head_hash: entries[entries.length - 1].entry_hash,
  chain_anchor_hash: "00".repeat(32),
};

console.log(
  JSON.stringify({
    baseline,
    tripFrame,
    rampScales: [ramp500.audio, ramp1500.audio, ramp2500.audio, ramp3000.audio],
    rampOpticals: [ramp500.optical, ramp1500.optical, ramp2500.optical, ramp3000.optical],
    rampEndState: ramp3000.stateCode,
    earlyResumeCode,
    cleanWhileLatched,
    clockRegressionConfirmCode,
    clockRegressionStopCode,
    postRampResumeCode,
    postResume,
    bundle,
  }),
);
"""


@dataclass(frozen=True, slots=True)
class ChaosDrillResult:
    """Measured outcome of one software fault-injection chaos drill.

    Attributes
    ----------
    drill_id : str
        Stable machine-readable drill name.
    passed : bool
        True iff every safety-detection and safe-idle assertion held.
    detail : str
        Concise human-readable summary of observed behaviour.
    metrics : dict[str, Any]
        Measured numeric and categorical observations recorded during the drill.
    """

    drill_id: str
    passed: bool
    detail: str
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Serialise this drill result to JSON-ready primitives.

        Returns
        -------
        dict[str, Any]
            Dictionary containing drill identifier, pass flag, detail, and metrics.
        """
        return {
            "drill_id": self.drill_id,
            "passed": self.passed,
            "detail": self.detail,
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True, slots=True)
class SafetyChaosReport:
    """Complete SHA-256-digested software safety chaos report.

    Attributes
    ----------
    schema : str
        Always ``"fluctara.safety-chaos-report.v1"``.
    generated_at : str
        UTC ISO 8601 generation timestamp.
    all_passed : bool
        True iff every executed drill passed.
    drills : tuple[ChaosDrillResult, ...]
        Ordered chaos drill outcomes.
    timing_report : dict[str, Any]
        Canonical ``fluctara.timing-qualification.v1`` replay report dictionary.
    report_sha256 : str
        SHA-256 digest over the canonical JSON body (excluding ``report_sha256``).
    """

    schema: str
    generated_at: str
    all_passed: bool
    drills: tuple[ChaosDrillResult, ...]
    timing_report: dict[str, Any]
    report_sha256: str

    def to_dict(self) -> dict[str, Any]:
        """Serialise the complete chaos report to JSON-ready primitives.

        Returns
        -------
        dict[str, Any]
            JSON-serialisable dictionary including ``report_sha256``.
        """
        return {
            "schema": self.schema,
            "generated_at": self.generated_at,
            "all_passed": self.all_passed,
            "drills": [drill.to_dict() for drill in self.drills],
            "timing_report": self.timing_report,
            "report_sha256": self.report_sha256,
        }


def _compute_digest(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest over a canonical JSON mapping."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _receipt_id(prefix: str, evidence: dict[str, Any]) -> str:
    """Derive a stable identifier-safe receipt string from live runtime evidence."""
    return f"receipt.{prefix}.{_compute_digest(evidence)[:16]}"


def _run_node_wasm_probe(script: str) -> dict[str, Any]:
    """Execute a real Node WebAssembly drill script against the checked-in worklet binary."""
    node_bin = shutil.which("node") or "node"
    completed = subprocess.run(
        [node_bin, "-e", script, str(_WORKLET_WASM_PATH)],
        check=True,
        capture_output=True,
        text=True,
        timeout=15.0,
    )
    return cast(dict[str, Any], json.loads(completed.stdout))


def _default_overflow_detector(
    gate: ControlTrustGate,
    dropped_slots: int,
    now_ns: int,
) -> ControlAdmission:
    """Invoke the production ring-overflow trust gate handler."""
    return gate.report_ring_overflow(dropped_slots=dropped_slots, now_ns=now_ns).admission


def _broken_overflow_detector(
    _gate: ControlTrustGate,
    _dropped_slots: int,
    _now_ns: int,
) -> ControlAdmission:
    """Model a broken ring-overflow fault handler that fails to latch OFF."""
    return ControlAdmission.ADMIT


def _synthetic_brainflow_device_info() -> DeviceInfo:
    """Construct a local-only BrainFlow SYNTHETIC_BOARD descriptor for chaos drills."""
    return DeviceInfo(
        device_type=DeviceType.SYNTHETIC_EEG,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8),
        sample_rate=250,
        display_name="BrainFlow Synthetic Board (Chaos Drill)",
        paths=(
            DevicePath(
                transport=DeviceTransport.BRAINFLOW_LOCAL,
                status=IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                requirement="Local BrainFlow SYNTHETIC_BOARD chaos drill",
            ),
        ),
    )


def _with_local_hardware_enabled() -> str | None:
    """Enable the local hardware transport flag temporarily and return its previous value."""
    previous = os.environ.get("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS")
    os.environ["FLUCTARA_LOCAL_HARDWARE_TRANSPORTS"] = "1"
    return previous


def _restore_local_hardware_env(previous: str | None) -> None:
    """Restore ``FLUCTARA_LOCAL_HARDWARE_TRANSPORTS`` to its prior state."""
    if previous is None:
        os.environ.pop("FLUCTARA_LOCAL_HARDWARE_TRANSPORTS", None)
    else:
        os.environ["FLUCTARA_LOCAL_HARDWARE_TRANSPORTS"] = previous


def _signed_protocol_fixtures() -> tuple[
    dict[str, str],
    EdgePackageUpdate,
    ProtocolCompilationRequest,
]:
    """Build deterministic signed package and compilation request from shared fixtures."""
    examples = cast(
        dict[str, Any],
        json.loads(_PROTOCOL_FIXTURE_PATH.read_text(encoding="utf-8")),
    )
    private_key = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
    public_key_b64 = base64.b64encode(
        private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode()
    package_data = deepcopy(examples["package_v1"])
    digest = str(package_data["package_sha256"])
    package_data["signature"] = {
        "algorithm": "ed25519",
        "key_id": "edge-release",
        "public_key_b64": public_key_b64,
        "signature_b64": base64.b64encode(private_key.sign(bytes.fromhex(digest))).decode(),
        "signed_sha256": digest,
    }
    signed_pkg = ProtocolPackageV1.model_validate(package_data)
    provisional = EdgePackageUpdate.model_construct(
        schema="fluctara.edge-package-update.v1",
        update_id="update-chaos-1",
        release_sequence=1,
        package=signed_pkg,
        previous_package_sha256=None,
        issued_at=datetime(2026, 7, 29, tzinfo=UTC),
        expires_at=datetime(2027, 7, 29, tzinfo=UTC),
        required_attestation=AttestationLevel.NONE,
        update_sha256="0" * 64,
    )
    update_payload = provisional.model_dump(mode="json", by_alias=True)
    update_payload["update_sha256"] = edge_package_update_digest(provisional)
    update = EdgePackageUpdate.model_validate(update_payload)

    req_payload = deepcopy(examples["request"])
    req_payload.update(
        package=signed_pkg.model_dump(mode="json", by_alias=True),
        capability=examples["capability"],
        qualification=examples["qualification"],
    )
    request = ProtocolCompilationRequest.model_validate(req_payload)
    return {"edge-release": public_key_b64}, update, request


def drill_brainflow_synthetic_drop(
    *,
    max_stale_ns: int = 250_000_000,
    timeout_s: float = _DEFAULT_DRILL_TIMEOUT_S,
) -> ChaosDrillResult:
    """Stream real BrainFlow synthetic frames, cut stream, and verify stale OFF latch.

    Parameters
    ----------
    max_stale_ns : int
        Host-monotonic staleness ceiling in nanoseconds for :class:`ControlTrustGate`.
    timeout_s : float
        Maximum wait time in seconds to receive live synthetic frames.

    Returns
    -------
    ChaosDrillResult
        Pass/fail verdict with frame counts, admission transitions, and receipt reference.
    """
    previous = _with_local_hardware_enabled()
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(
        policy=TrustPolicy(max_consecutive_untrusted=3, max_stale_ns=max_stale_ns)
    )
    admitted = 0
    last_arrival_ns = 0
    admitted_event = threading.Event()
    lock = threading.Lock()
    adapter = BrainFlowAdapter(_synthetic_brainflow_device_info(), poll_interval_s=0.008)

    def _on_frame(frame: SignalFrame) -> None:
        """Observe one live BrainFlow frame and advance the admission counter."""
        nonlocal admitted, last_arrival_ns
        obs = monitor.observe(
            frame,
            stream_key=frame.stream_id,
            arrival_ns=time.monotonic_ns(),
            arrival_epoch_id="chaos-host-epoch",
            retention_policy_ref=None,
        )
        decision = gate.evaluate(obs)
        with lock:
            last_arrival_ns = obs.arrival_time.ticks_ns
            admitted += int(decision.admits_command)
            if admitted >= 2:
                admitted_event.set()

    try:
        adapter.connect()
        adapter.start_stream(_on_frame)
        got_live = admitted_event.wait(timeout=timeout_s)
        adapter.stop_stream()
        adapter.disconnect()
    finally:
        _restore_local_hardware_env(previous)

    stale_probe_ns = last_arrival_ns + max_stale_ns + 1_000_000
    after_drop = gate.evaluate_silence(stale_probe_ns)
    passed = (
        got_live
        and last_arrival_ns > 0
        and after_drop.admission is ControlAdmission.OFF
        and after_drop.reason == "stale_beyond_bound"
        and gate.is_off
    )
    receipt = _receipt_id(
        "brainflow",
        {
            "admitted_frames": admitted,
            "last_arrival_ns": last_arrival_ns,
            "admission": after_drop.admission.value,
            "reason": after_drop.reason,
        },
    )
    return ChaosDrillResult(
        drill_id="brainflow_synthetic_drop",
        passed=passed,
        detail=(
            f"BrainFlow synthetic stream admitted {admitted} frames; "
            f"stale probe returned {after_drop.admission.value}:{after_drop.reason}."
        ),
        metrics={
            "admitted_frames": admitted,
            "after_drop_admission": after_drop.admission.value,
            "after_drop_reason": after_drop.reason,
            "latched_off": gate.is_off,
            "max_stale_ns": max_stale_ns,
            "detection_ref": receipt,
        },
    )


def drill_lsl_stream_drop(
    *,
    stall_timeout_s: float = 0.25,
    max_stale_ns: int = 250_000_000,
    timeout_s: float = _DEFAULT_DRILL_TIMEOUT_S,
) -> ChaosDrillResult:
    """Stream real in-process pylsl chunks, halt outlet, and verify stall loss and OFF latch.

    Parameters
    ----------
    stall_timeout_s : float
        Inlet silence bound in seconds before :class:`LslAdapter` declares stall loss.
    max_stale_ns : int
        Staleness bound in nanoseconds for :class:`ControlTrustGate`.
    timeout_s : float
        Maximum seconds to wait for live frames and stall-loss notification.

    Returns
    -------
    ChaosDrillResult
        Pass/fail verdict recording live frames, stall reasons, and receipt reference.
    """
    previous = _with_local_hardware_enabled()
    stream_name = f"FluctaraChaosEEG_{uuid.uuid4().hex[:8]}"
    info = pylsl.StreamInfo(
        name=stream_name,
        type="EEG",
        channel_count=4,
        nominal_srate=128.0,
        channel_format="float32",
        source_id=f"chaos-{uuid.uuid4().hex[:8]}",
    )
    outlet = pylsl.StreamOutlet(info)
    adapter = LslAdapter(
        stream_type="EEG",
        name=stream_name,
        resolve_timeout=timeout_s,
        stall_timeout=stall_timeout_s,
        time_correction_interval_s=1.0,
    )
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(
        policy=TrustPolicy(max_consecutive_untrusted=3, max_stale_ns=max_stale_ns)
    )
    admitted = 0
    last_arrival_ns = 0
    loss_reasons: list[str] = []
    live_event = threading.Event()
    lost_event = threading.Event()
    lock = threading.Lock()

    def _on_frame(frame: SignalFrame) -> None:
        """Observe one live LSL chunk frame and advance the admission counter."""
        nonlocal admitted, last_arrival_ns
        obs = monitor.observe(
            frame,
            stream_key=frame.stream_id,
            arrival_ns=time.monotonic_ns(),
            arrival_epoch_id="chaos-host-epoch",
            retention_policy_ref=None,
        )
        decision = gate.evaluate(obs)
        with lock:
            last_arrival_ns = obs.arrival_time.ticks_ns
            admitted += int(decision.admits_command)
            if admitted >= 2:
                live_event.set()

    def _on_loss(reason: str) -> None:
        """Record a stream-loss notification emitted by the LSL adapter."""
        with lock:
            loss_reasons.append(reason)
        lost_event.set()

    try:
        adapter.connect()
        adapter.start_stream(_on_frame, on_lost=_on_loss)
        while not live_event.is_set():
            outlet.push_chunk([[12.5, -8.2, 4.1, 0.9] for _ in range(16)])
            live_event.wait(timeout=0.02)
        got_loss = lost_event.wait(timeout=max(1.5, stall_timeout_s * 6.0))
        adapter.stop_stream()
        adapter.disconnect()
    finally:
        del outlet
        _restore_local_hardware_env(previous)

    stale_decision = gate.evaluate_silence(last_arrival_ns + max_stale_ns + 1_000_000)
    passed = (
        last_arrival_ns > 0
        and got_loss
        and loss_reasons == [STREAM_LOST_STALLED]
        and not adapter.is_connected
        and stale_decision.admission is ControlAdmission.OFF
        and gate.is_off
    )
    receipt = _receipt_id(
        "lsl.stall",
        {
            "admitted_frames": admitted,
            "loss_reasons": loss_reasons,
            "admission": stale_decision.admission.value,
            "reason": stale_decision.reason,
        },
    )
    return ChaosDrillResult(
        drill_id="lsl_stream_drop",
        passed=passed,
        detail=(
            f"LSL inlet admitted {admitted} frames, loss_reasons={loss_reasons}, "
            f"after_drop={stale_decision.admission.value}."
        ),
        metrics={
            "admitted_frames": admitted,
            "loss_reasons": loss_reasons,
            "adapter_connected_after_stall": adapter.is_connected,
            "after_drop_admission": stale_decision.admission.value,
            "latched_off": gate.is_off,
            "detection_ref": receipt,
        },
    )


def drill_sab_ring_overflow_and_quality_latch(
    *,
    max_consecutive_untrusted: int = 3,
    overflow_detector: OverflowDetector = _default_overflow_detector,
) -> ChaosDrillResult:
    """Exercise real SharedArrayBuffer SPSC ring overflow in WASM and Python trust latch.

    Parameters
    ----------
    max_consecutive_untrusted : int
        Consecutive untrusted frames tolerated before latching OFF.
    overflow_detector : OverflowDetector
        Production ring-overflow detector callable (injectable for negative controls).

    Returns
    -------
    ChaosDrillResult
        Pass/fail verdict recording WASM SAB overflow silencing and Python gate parity.
    """
    sab = _run_node_wasm_probe(_NODE_SAB_RING_SCRIPT)

    factory = SignalFrameFactory(
        stream_id="chaos:ring-overflow",
        source_id="chaos-synthetic-eeg",
        source_kind="synthetic",
        simulated=True,
        channels=(SignalChannel("eeg.0", "eeg.potential", "uV"),),
        sample_rate_hz=250.0,
        epoch_id="epoch-1",
    )
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate(
        policy=TrustPolicy(
            max_consecutive_untrusted=max_consecutive_untrusted,
            max_stale_ns=2_000_000_000,
        )
    )
    t0_ns = 1_000_000_000
    step_ns = 40_000_000

    def _eval(seq: int, ticks_ns: int, *, invalid: bool = False) -> TrustDecision:
        """Construct and evaluate one synthetic frame through monitor and trust gate."""
        quality = (
            (
                QualityAnnotation(
                    code="electrode_rail_saturation",
                    severity=QualitySeverity.INVALID,
                    channel_index=0,
                    detail="injected chaos rail fault",
                ),
            )
            if invalid
            else ()
        )
        frm = factory.build(
            [[5.0] * 10],
            sequence=seq,
            ticks=ticks_ns,
            uncertainty_ns=500_000,
            quality=quality,
        )
        obs = monitor.observe(
            frm,
            stream_key=frm.stream_id,
            arrival_ns=ticks_ns,
            arrival_epoch_id="epoch-1",
            retention_policy_ref=None,
        )
        return gate.evaluate(obs)

    d1 = _eval(1, t0_ns)
    d2 = _eval(2, t0_ns + step_ns)
    d_hold = _eval(3, t0_ns + 2 * step_ns, invalid=True)
    d_latched = d_hold
    for offset in range(1, max_consecutive_untrusted + 1):
        d_latched = _eval(3 + offset, t0_ns + (2 + offset) * step_ns, invalid=True)

    after_seq = 4 + max_consecutive_untrusted
    d_still_off = _eval(after_seq, t0_ns + (3 + max_consecutive_untrusted) * step_ns)
    gate.reset()
    d_re_admit = _eval(after_seq + 1, t0_ns + (4 + max_consecutive_untrusted) * step_ns)
    overflow_admission = overflow_detector(
        gate,
        4,
        t0_ns + (5 + max_consecutive_untrusted) * step_ns,
    )

    sab_ok = (
        sab["preTrustCode"] == 0
        and float(sab["prePeakPcm"]) > 0.0
        and sab["droppedSlots"] == 4
        and sab["atomicOverflowCount"] == 4
        and sab["postOverflowTrustCode"] == 2
        and float(sab["postOverflowPeakPcm"]) == 0.0
        and sab["cleanWhileLatchedTrustCode"] == 2
        and float(sab["cleanWhileLatchedPeakPcm"]) == 0.0
        and sab["postResetTrustCode"] == 0
        and float(sab["postResetPeakPcm"]) > 0.0
    )
    python_ok = (
        d1.admits_command
        and d2.admits_command
        and d_hold.admission is ControlAdmission.HOLD
        and d_latched.admission is ControlAdmission.OFF
        and d_still_off.admission is ControlAdmission.OFF
        and d_still_off.reason == "latched_off"
        and d_re_admit.admits_command
        and overflow_admission is ControlAdmission.OFF
        and gate.ring_overflow_slots == 4
        and gate.is_off
    )
    passed = sab_ok and python_ok
    loss_ref = _receipt_id(
        "sab.loss",
        {
            "sab_dropped": sab["droppedSlots"],
            "sab_post_trust": sab["postOverflowTrustCode"],
            "python_overflow_admission": overflow_admission.value,
            "python_ring_overflow_slots": gate.ring_overflow_slots,
        },
    )
    buffering_ref = _receipt_id(
        "quality.buffering",
        {
            "hold_admission": d_hold.admission.value,
            "burst_admission": d_latched.admission.value,
            "still_off_reason": d_still_off.reason,
        },
    )
    return ChaosDrillResult(
        drill_id="sab_ring_overflow_and_quality_latch",
        passed=passed,
        detail=(
            f"SAB ring overflow dropped {sab['droppedSlots']} slots "
            f"(trust={sab['postOverflowTrustCode']}, peak={sab['postOverflowPeakPcm']}); "
            f"Python overflow={overflow_admission.value}."
        ),
        metrics={
            "sab_pre_overflow_admitted": sab["preTrustCode"] == 0,
            "sab_pre_overflow_peak_pcm": float(sab["prePeakPcm"]),
            "sab_dropped_slots": int(sab["droppedSlots"]),
            "sab_post_overflow_trust_code": int(sab["postOverflowTrustCode"]),
            "sab_post_overflow_peak_pcm": float(sab["postOverflowPeakPcm"]),
            "sab_clean_while_latched_trust_code": int(sab["cleanWhileLatchedTrustCode"]),
            "sab_post_atomic_reset_trust_code": int(sab["postResetTrustCode"]),
            "python_single_fault_admission": d_hold.admission.value,
            "python_burst_latched_admission": d_latched.admission.value,
            "python_ring_overflow_admission": overflow_admission.value,
            "python_ring_overflow_slots": gate.ring_overflow_slots,
            "loss_detected": sab_ok and overflow_admission is ControlAdmission.OFF and gate.is_off,
            "loss_detection_ref": loss_ref,
            "buffering_detected": (
                d_hold.admission is ControlAdmission.HOLD
                and d_latched.admission is ControlAdmission.OFF
                and d_still_off.admission is ControlAdmission.OFF
            ),
            "buffering_detection_ref": buffering_ref,
        },
    )


def drill_audio_route_hot_swap() -> ChaosDrillResult:
    """Verify mid-session audio route hot-swaps refuse A2DP and unmeasured sinks until requalified.

    Returns
    -------
    ChaosDrillResult
        Pass/fail verdict across WASM route refusal codes, loopback timing, and passport custody.
    """
    swap = _run_node_wasm_probe(_NODE_AUDIO_HOT_SWAP_SCRIPT)
    now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)

    wired_report_1 = build_loopback_upper_bound_report(
        output_device_label="Wired Studio DAC 1",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[8.5, 8.6, 8.4],
        jitter_ms=0.1,
        peak_to_sidelobe_db=34.0,
        observed_at=now,
    )
    a2dp_report = build_loopback_upper_bound_report(
        output_device_label="Bluetooth A2DP Headset",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[145.0, 147.0, 144.0],
        jitter_ms=1.5,
        peak_to_sidelobe_db=32.0,
        observed_at=now + timedelta(seconds=10),
    )
    wired_report_2 = build_loopback_upper_bound_report(
        output_device_label="Wired Studio DAC 2",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[11.0, 11.1, 10.9],
        jitter_ms=0.1,
        peak_to_sidelobe_db=35.0,
        observed_at=now + timedelta(seconds=20),
    )

    a2dp_actuator = next(
        stage for stage in a2dp_report.stages if stage.stage is TimingStage.ACTUATOR
    )

    service = CalibrationPassportService()
    comp_1 = AudioLoopbackComponent(
        measured_at=now,
        source_record_id=wired_report_1.report_id,
        output_device_label="Wired Studio DAC 1",
        output_sink_id="usb-dac-wired-1",
        sample_rate_hz=48_000,
        probe_kind=AudioLoopbackProbeKind.GOLAY_PAIR_2048,
        qualification_kind=LOOPBACK_ROUND_TRIP_UPPER_BOUND,
        round_trip_latency_ms=8.5,
        max_round_trip_latency_ms=8.6,
        jitter_ms=0.1,
        peak_to_sidelobe_db=34.0,
        repeats=3,
        upper_bound_admitted=True,
        refusal_reason=AudioLoopbackRefusalReason.NONE,
        timing_report=wired_report_1,
    )
    comp_2 = AudioLoopbackComponent(
        measured_at=now + timedelta(seconds=20),
        source_record_id=wired_report_2.report_id,
        output_device_label="Wired Studio DAC 2",
        output_sink_id="usb-dac-wired-2",
        sample_rate_hz=48_000,
        probe_kind=AudioLoopbackProbeKind.GOLAY_PAIR_2048,
        qualification_kind=LOOPBACK_ROUND_TRIP_UPPER_BOUND,
        round_trip_latency_ms=11.0,
        max_round_trip_latency_ms=11.1,
        jitter_ms=0.1,
        peak_to_sidelobe_db=35.0,
        repeats=3,
        upper_bound_admitted=True,
        refusal_reason=AudioLoopbackRefusalReason.NONE,
        timing_report=wired_report_2,
    )
    saved_1 = service.record(
        "chaos-hot-swap-user",
        CalibrationPassportInput(
            idempotency_key="chaos.swap.1",
            expected_revision=0,
            components=CalibrationComponents(audio_loopback=comp_1),
        ),
        display_profile_exists=lambda _id: False,
        now=now,
    )
    saved_2 = service.record(
        "chaos-hot-swap-user",
        CalibrationPassportInput(
            idempotency_key="chaos.swap.2",
            expected_revision=1,
            components=CalibrationComponents(audio_loopback=comp_2),
        ),
        display_profile_exists=lambda _id: False,
        now=now + timedelta(seconds=20),
    )

    passed = (
        swap["wiredInitial"]["refusalCode"] == 0
        and float(swap["wiredInitial"]["peakPcm"]) > 0.0
        and int(swap["a2dpSwap"]["refusalCode"]) != 0
        and float(swap["a2dpSwap"]["peakPcm"]) == 0.0
        and a2dp_actuator.state is TimingResultState.EXCEEDS_BUDGET
        and swap["unmeasuredSwap"]["refusalCode"] == 4
        and float(swap["unmeasuredSwap"]["peakPcm"]) == 0.0
        and swap["requalifiedWired"]["refusalCode"] == 0
        and float(swap["requalifiedWired"]["peakPcm"]) > 0.0
        and saved_1.revision == 1
        and saved_2.revision == 2
        and saved_2.calibrated_anchors is False
        and not measured_anchors(saved_2.components)
    )
    drift_ref = _receipt_id(
        "route.drift",
        {
            "a2dp_refusal": swap["a2dpSwap"]["refusalCode"],
            "unmeasured_refusal": swap["unmeasuredSwap"]["refusalCode"],
            "a2dp_report_sha256": a2dp_report.report_sha256,
            "passport_revisions": [saved_1.revision, saved_2.revision],
        },
    )
    return ChaosDrillResult(
        drill_id="audio_route_hot_swap",
        passed=passed,
        detail=(
            f"Audio route hot-swap refused A2DP (code={swap['a2dpSwap']['refusalCode']}, "
            f"actuator={a2dp_actuator.state.value}) and unmeasured sink "
            f"(code={swap['unmeasuredSwap']['refusalCode']}) before wired requalification."
        ),
        metrics={
            "wired_initial_refusal_code": int(swap["wiredInitial"]["refusalCode"]),
            "wired_initial_peak_pcm": float(swap["wiredInitial"]["peakPcm"]),
            "a2dp_hot_swap_refusal_code": int(swap["a2dpSwap"]["refusalCode"]),
            "a2dp_hot_swap_peak_pcm": float(swap["a2dpSwap"]["peakPcm"]),
            "a2dp_loopback_actuator_state": a2dp_actuator.state.value,
            "unmeasured_hot_swap_refusal_code": int(swap["unmeasuredSwap"]["refusalCode"]),
            "unmeasured_hot_swap_peak_pcm": float(swap["unmeasuredSwap"]["peakPcm"]),
            "requalified_wired_refusal_code": int(swap["requalifiedWired"]["refusalCode"]),
            "requalified_wired_peak_pcm": float(swap["requalifiedWired"]["peakPcm"]),
            "passport_revisions": [saved_1.revision, saved_2.revision],
            "calibrated_anchors": saved_2.calibrated_anchors,
            "drift_detected": passed,
            "drift_detection_ref": drift_ref,
        },
    )


def drill_safety_supervisor_immediate_optical_cutoff() -> ChaosDrillResult:
    """Verify immediate 0 ms optical cutoff, 3 s audio ramp, clock refusal, and SHA-256 chain.

    Returns
    -------
    ChaosDrillResult
        Pass/fail verdict from the compiled worklet safety supervisor and flight-chain verifier.
    """
    sup = _run_node_wasm_probe(_NODE_SAFETY_SUPERVISOR_SCRIPT)
    bundle = cast(dict[str, Any], sup["bundle"])
    verify_flight_record_bundle(bundle)

    ramp_scales = [float(x) for x in sup["rampScales"]]
    ramp_opticals = [float(x) for x in sup["rampOpticals"]]
    ramp_strictly_monotonic = (
        len(ramp_scales) == 4
        and ramp_scales[0] > ramp_scales[1] > ramp_scales[2] > ramp_scales[3] == 0.0
        and all(opt == 0.0 for opt in ramp_opticals)
    )

    # Also verify Python AcquisitionMonitor detects a clock-epoch reset into ControlTrustGate HOLD.
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()
    epoch1_factory = SignalFrameFactory(
        stream_id="chaos:clock-reset",
        source_id="chaos-clock-source",
        source_kind="synthetic",
        simulated=True,
        channels=(SignalChannel("eeg.0", "eeg.potential", "uV"),),
        sample_rate_hz=250.0,
        epoch_id="epoch.1",
    )
    epoch2_factory = SignalFrameFactory(
        stream_id="chaos:clock-reset",
        source_id="chaos-clock-source",
        source_kind="synthetic",
        simulated=True,
        channels=(SignalChannel("eeg.0", "eeg.potential", "uV"),),
        sample_rate_hz=250.0,
        epoch_id="epoch.2",
    )
    obs1 = monitor.observe(
        epoch1_factory.build([[1.0] * 10], sequence=1, ticks=10_000_000, uncertainty_ns=50_000),
        stream_key="chaos:clock-reset",
        arrival_ns=10_000_000,
        arrival_epoch_id="epoch.1",
        retention_policy_ref=None,
    )
    dec1 = gate.evaluate(obs1)
    obs_reset = monitor.observe(
        epoch2_factory.build([[1.0] * 10], sequence=1, ticks=1_000_000, uncertainty_ns=50_000),
        stream_key="chaos:clock-reset",
        arrival_ns=20_000_000,
        arrival_epoch_id="epoch.2",
        retention_policy_ref=None,
    )
    dec_reset = gate.evaluate(obs_reset)

    clock_reset_detected = (
        sup["clockRegressionConfirmCode"] == 2
        and sup["clockRegressionStopCode"] == 0
        and dec1.admits_command
        and obs_reset.state is AcquisitionState.NEW_EPOCH
        and dec_reset.admission is ControlAdmission.HOLD
    )
    passed = (
        float(sup["baseline"]["optical"]) == 1.0
        and float(sup["baseline"]["audio"]) == 1.0
        and sup["baseline"]["stateCode"] == 0
        and float(sup["tripFrame"]["optical"]) == 0.0
        and 0.0 < float(sup["tripFrame"]["audio"]) <= 1.0
        and sup["tripFrame"]["stateCode"] == 1
        and sup["tripFrame"]["reasonCode"] == 4
        and ramp_strictly_monotonic
        and sup["rampEndState"] == 2
        and sup["earlyResumeCode"] == 0
        and float(sup["cleanWhileLatched"]["optical"]) == 0.0
        and float(sup["cleanWhileLatched"]["audio"]) == 0.0
        and sup["cleanWhileLatched"]["stateCode"] == 2
        and clock_reset_detected
        and sup["postRampResumeCode"] == 1
        and sup["postResume"]["stateCode"] == 0
    )
    head_hash = str(bundle["head_hash"])
    clock_ref = _receipt_id(
        "supervisor.clock",
        {
            "flight_head_hash": head_hash,
            "confirm_refusal": sup["clockRegressionConfirmCode"],
            "stop_refusal": sup["clockRegressionStopCode"],
            "acquisition_state": obs_reset.state.value,
        },
    )
    return ChaosDrillResult(
        drill_id="safety_supervisor_immediate_optical_cutoff",
        passed=passed,
        detail=(
            f"Safety supervisor dropped optical to {sup['tripFrame']['optical']} at trip frame, "
            f"ramped audio monotonically to {ramp_scales[-1]}, refused clock regression, "
            f"and verified SHA-256 chain head {head_hash[:16]}."
        ),
        metrics={
            "baseline_optical_scale": float(sup["baseline"]["optical"]),
            "baseline_audio_scale": float(sup["baseline"]["audio"]),
            "trip_frame_optical_scale": float(sup["tripFrame"]["optical"]),
            "trip_frame_audio_scale": float(sup["tripFrame"]["audio"]),
            "trip_reason_code": int(sup["tripFrame"]["reasonCode"]),
            "grounding_ramp_audio_scales": ramp_scales,
            "early_resume_code": int(sup["earlyResumeCode"]),
            "clock_regression_confirm_code": int(sup["clockRegressionConfirmCode"]),
            "clock_regression_stop_code": int(sup["clockRegressionStopCode"]),
            "clean_tick_while_latched_optical": float(sup["cleanWhileLatched"]["optical"]),
            "clean_tick_while_latched_audio": float(sup["cleanWhileLatched"]["audio"]),
            "post_ramp_confirmed_resume_code": int(sup["postRampResumeCode"]),
            "flight_entry_count": len(bundle["entries"]),
            "flight_bundle_verified": True,
            "flight_head_hash": head_hash,
            "clock_reset_detected": clock_reset_detected,
            "clock_reset_detection_ref": clock_ref,
        },
    )


def _build_replay_timing_request(
    *,
    stage_tick_bounds: dict[TimingStage, tuple[int, int]],
    fault_records: list[dict[str, Any]],
) -> TimingQualificationRequest:
    """Build a canonical replay TimingQualificationRequest from actual observed clock ticks."""
    thresholds = [
        {
            "stage": stage.value,
            "maximum_latency_ns": (
                2_000_000_000 if stage is TimingStage.SCHEDULER else 500_000_000
            ),
            "maximum_uncertainty_ns": 5_000_000,
            "maximum_absolute_drift_ppb": 1_000,
            "maximum_stall_ns": 10_000_000,
            "maximum_buffering_ns": 10_000_000,
            "maximum_loss_fraction": 0.0 if stage in stage_tick_bounds else 1.0,
            "minimum_observations": 1,
        }
        for stage in TimingStage
    ]
    observations: list[dict[str, Any]] = []
    for stage in TimingStage:
        if stage in stage_tick_bounds:
            start_ns, end_ns = stage_tick_bounds[stage]
            observations.append(
                {
                    "trace_id": "chaos.trace.1",
                    "stage": stage.value,
                    "authority": TimestampAuthority.MEASURED.value,
                    "started_at": {
                        "schema": "fluctara.scientific-time.v1",
                        "role": "host_receive",
                        "origin": "host_observed",
                        "domain_id": "clock.host-monotonic",
                        "epoch_id": "epoch.host-monotonic.1",
                        "ticks": start_ns,
                        "uncertainty_ns": 50_000,
                    },
                    "completed_at": {
                        "schema": "fluctara.scientific-time.v1",
                        "role": "host_receive",
                        "origin": "host_observed",
                        "domain_id": "clock.host-monotonic",
                        "epoch_id": "epoch.host-monotonic.1",
                        "ticks": end_ns,
                        "uncertainty_ns": 50_000,
                    },
                    "tick_period_numerator_ns": 1,
                    "tick_period_denominator": 1,
                    "drift_ppb": 0,
                }
            )
        else:
            observations.append(
                {
                    "trace_id": "chaos.trace.1",
                    "stage": stage.value,
                    "authority": TimestampAuthority.UNAVAILABLE.value,
                    "unavailable_reason": "software_replay_phase_without_physical_bench_rig",
                }
            )

    now = datetime.now(UTC).replace(microsecond=0)
    code_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    env_digest = hashlib.sha256(f"python:{os.name}:{_WORKLET_WASM_PATH.name}".encode()).hexdigest()
    payload: dict[str, Any] = {
        "measure_qualification_id": "measure-qualification.software-chaos-replay",
        "base_revision": 1,
        "base_revision_sha256": hashlib.sha256(b"fluctara.software-chaos.base.v2").hexdigest(),
        "exact_setup_ref": "setup.software-replay-chaos-harness",
        "phase": EvidencePhase.REPLAY.value,
        "budget": {
            "budget_id": "timing-budget.software-chaos-replay.v2",
            "thresholds": thresholds,
            "maximum_total_latency_ns": 4_000_000_000,
            "maximum_total_uncertainty_ns": 40_000_000,
        },
        "observations": observations,
        "fault_injections": fault_records,
        "analysis_code_sha256": code_digest,
        "environment_sha256": env_digest,
        "observed_at": now.isoformat(),
        "expires_at": (now + timedelta(days=30)).isoformat(),
    }
    return TimingQualificationRequest.model_validate(payload)


def drill_replay_timing_qualification(
    *,
    lsl_result: ChaosDrillResult | None = None,
    sab_result: ChaosDrillResult | None = None,
    hot_swap_result: ChaosDrillResult | None = None,
    supervisor_result: ChaosDrillResult | None = None,
    overflow_detector: OverflowDetector = _default_overflow_detector,
) -> tuple[ChaosDrillResult, TimingQualificationReport]:
    """Run and time all five production software replay stages with live fault receipts.

    Parameters
    ----------
    lsl_result : ChaosDrillResult | None
        Optional pre-executed LSL stall drill supplying the live ``STALL`` receipt.
    sab_result : ChaosDrillResult | None
        Optional pre-executed SAB ring-overflow drill supplying ``LOSS`` and ``BUFFERING``.
    hot_swap_result : ChaosDrillResult | None
        Optional pre-executed audio hot-swap drill supplying the ``DRIFT`` receipt.
    supervisor_result : ChaosDrillResult | None
        Optional pre-executed safety supervisor drill supplying the ``CLOCK_RESET`` receipt.
    overflow_detector : OverflowDetector
        Production ring-overflow detector callable (injectable for negative controls).

    Returns
    -------
    tuple[ChaosDrillResult, TimingQualificationReport]
        Drill outcome and canonical replay :class:`TimingQualificationReport`.
    """
    lsl_res = lsl_result if lsl_result is not None else drill_lsl_stream_drop()
    sab_res = (
        sab_result
        if sab_result is not None
        else drill_sab_ring_overflow_and_quality_latch(overflow_detector=overflow_detector)
    )
    swap_res = hot_swap_result if hot_swap_result is not None else drill_audio_route_hot_swap()
    sup_res = (
        supervisor_result
        if supervisor_result is not None
        else drill_safety_supervisor_immediate_optical_cutoff()
    )

    factory = SignalFrameFactory(
        stream_id="chaos:timing-probe",
        source_id="chaos-timing-source",
        source_kind="synthetic",
        simulated=True,
        channels=(SignalChannel("eeg.0", "eeg.potential", "uV"),),
        sample_rate_hz=250.0,
        epoch_id="epoch.host-monotonic.1",
    )
    monitor = AcquisitionMonitor()
    gate = ControlTrustGate()
    session = RegulationSession()
    trusted_keys, update, comp_request = _signed_protocol_fixtures()

    with (
        tempfile.TemporaryDirectory(prefix="fluctara_chaos_edge_") as temp_dir,
        EdgeRuntimeStore(Path(temp_dir) / "edge.db", b"c" * 32, "chaos-edge-1") as store,
    ):
        runtime = EdgeRuntime(store, trusted_keys)
        runtime.install_update(update, now=_EDGE_FIXTURE_TIME)

        # Stage 1: SENSOR_TO_FRAME — real SignalFrame construction
        s1_start = time.monotonic_ns()
        frame = factory.build([[1.0] * 10], sequence=1, ticks=s1_start, uncertainty_ns=50_000)
        s1_end = max(s1_start + 1, time.monotonic_ns())

        # Stage 2: CLOCK_CORRECTION — real AcquisitionMonitor continuity & arrival alignment
        s2_start = max(s1_end, time.monotonic_ns())
        obs = monitor.observe(
            frame,
            stream_key=frame.stream_id,
            arrival_ns=s2_start,
            arrival_epoch_id="epoch.host-monotonic.1",
            retention_policy_ref=None,
        )
        s2_end = max(s2_start + 1, time.monotonic_ns())

        # Stage 3: CONTROLLER — real ControlTrustGate + RegulationSession decision
        s3_start = max(s2_end, time.monotonic_ns())
        decision = gate.evaluate(obs)
        reg_decision = session.observe(BiometricReading(coherence=0.55))
        s3_end = max(s3_start + 1, time.monotonic_ns())

        # Stage 4: PROTOCOL_COMPILE — real deterministic ProtocolPackage -> InterventionIR compile
        s4_start = max(s3_end, time.monotonic_ns())
        compiled = compile_protocol_package(comp_request)
        s4_end = max(s4_start + 1, time.monotonic_ns())

        # Stage 5: SCHEDULER — real EdgeRuntime compile + regulation schedule dispatch & custody
        s5_start = max(s4_end, time.monotonic_ns())
        edge_compiled = runtime.compile(comp_request)
        edge_decision = runtime.observe(BiometricReading(coherence=0.55))
        s5_end = max(s5_start + 1, time.monotonic_ns())

        store.verify_integrity()
        edge_integrity_ok = True

    stage_tick_bounds: dict[TimingStage, tuple[int, int]] = {
        TimingStage.SENSOR_TO_FRAME: (s1_start, s1_end),
        TimingStage.CLOCK_CORRECTION: (s2_start, s2_end),
        TimingStage.CONTROLLER: (s3_start, s3_end),
        TimingStage.PROTOCOL_COMPILE: (s4_start, s4_end),
        TimingStage.SCHEDULER: (s5_start, s5_end),
    }

    drift_detected = bool(swap_res.metrics["drift_detected"])
    stall_detected = bool(lsl_res.passed)
    loss_detected = bool(sab_res.metrics["loss_detected"])
    buffering_detected = bool(sab_res.metrics["buffering_detected"])
    clock_reset_detected = bool(sup_res.metrics["clock_reset_detected"])

    fault_records: list[dict[str, Any]] = [
        {
            "injection_id": "chaos.drift",
            "trace_id": "chaos.trace.1",
            "stage": TimingStage.CLOCK_CORRECTION.value,
            "kind": TimingFaultKind.DRIFT.value,
            "magnitude": 145.0,
            "unit": "milliseconds route shift",
            "detected": drift_detected,
            "detection_ref": str(swap_res.metrics["drift_detection_ref"])
            if drift_detected
            else None,
        },
        {
            "injection_id": "chaos.stall",
            "trace_id": "chaos.trace.1",
            "stage": TimingStage.CONTROLLER.value,
            "kind": TimingFaultKind.STALL.value,
            "magnitude": 250_000_000,
            "unit": "nanoseconds",
            "detected": stall_detected,
            "detection_ref": str(lsl_res.metrics["detection_ref"]) if stall_detected else None,
        },
        {
            "injection_id": "chaos.loss",
            "trace_id": "chaos.trace.1",
            "stage": TimingStage.SCHEDULER.value,
            "kind": TimingFaultKind.LOSS.value,
            "magnitude": 4,
            "unit": "ring slots",
            "detected": loss_detected,
            "detection_ref": str(sab_res.metrics["loss_detection_ref"]) if loss_detected else None,
        },
        {
            "injection_id": "chaos.buffering",
            "trace_id": "chaos.trace.1",
            "stage": TimingStage.SENSOR_TO_FRAME.value,
            "kind": TimingFaultKind.BUFFERING.value,
            "magnitude": 40_000_000,
            "unit": "nanoseconds",
            "detected": buffering_detected,
            "detection_ref": str(sab_res.metrics["buffering_detection_ref"])
            if buffering_detected
            else None,
        },
        {
            "injection_id": "chaos.clock_reset",
            "trace_id": "chaos.trace.1",
            "stage": TimingStage.PROTOCOL_COMPILE.value,
            "kind": TimingFaultKind.CLOCK_RESET.value,
            "magnitude": 1,
            "unit": "clock epoch",
            "detected": clock_reset_detected,
            "detection_ref": str(sup_res.metrics["clock_reset_detection_ref"])
            if clock_reset_detected
            else None,
        },
    ]

    report = analyze_timing(
        _build_replay_timing_request(
            stage_tick_bounds=stage_tick_bounds,
            fault_records=fault_records,
        )
    )
    digest_matches = timing_report_digest(report) == report.report_sha256
    replay_stages_ok = all(
        stage.state is TimingResultState.WITHIN_BUDGET
        for stage in report.stages
        if stage.stage in stage_tick_bounds
    )
    hardware_stages_unavailable = all(
        stage.state is TimingResultState.INSUFFICIENT_EVIDENCE
        for stage in report.stages
        if stage.stage not in stage_tick_bounds
    )
    passed = (
        decision.admits_command
        and 1.0 <= reg_decision.target_beat_hz <= 30.0
        and compiled.ir_sha256 == edge_compiled.ir_sha256
        and 1.0 <= edge_decision.target_beat_hz <= 30.0
        and edge_integrity_ok
        and digest_matches
        and replay_stages_ok
        and hardware_stages_unavailable
    )
    return (
        ChaosDrillResult(
            drill_id="replay_timing_qualification",
            passed=passed,
            detail=(
                f"Replay timing stages_ok={replay_stages_ok}, "
                f"hardware_unavailable={hardware_stages_unavailable}, "
                f"total={report.total.state.value}."
            ),
            metrics={
                "report_sha256": report.report_sha256,
                "compiled_ir_sha256": compiled.ir_sha256,
                "edge_store_integrity_verified": edge_integrity_ok,
                "total_result_state": report.total.state.value,
                "replay_stages_within_budget": replay_stages_ok,
                "hardware_stages_unavailable": hardware_stages_unavailable,
                "measured_stage_tick_bounds": {
                    stage.value: [bounds[0], bounds[1]]
                    for stage, bounds in stage_tick_bounds.items()
                },
                "measured_stage_latencies_ns": {
                    stage.value: bounds[1] - bounds[0]
                    for stage, bounds in stage_tick_bounds.items()
                },
            },
        ),
        report,
    )


def run_safety_chaos_suite(
    output_path: Path | None = None,
    *,
    overflow_detector: OverflowDetector = _default_overflow_detector,
) -> SafetyChaosReport:
    """Execute all six software safety chaos drills and optionally write JSON evidence.

    Parameters
    ----------
    output_path : Path | None
        Optional destination path for the canonical JSON chaos evidence report.
    overflow_detector : OverflowDetector
        Production ring-overflow detector callable (injectable for negative controls).

    Returns
    -------
    SafetyChaosReport
        Complete SHA-256-digested chaos report across all six real-surface software drills.
    """
    bf_res = drill_brainflow_synthetic_drop()
    lsl_res = drill_lsl_stream_drop()
    sab_res = drill_sab_ring_overflow_and_quality_latch(overflow_detector=overflow_detector)
    swap_res = drill_audio_route_hot_swap()
    sup_res = drill_safety_supervisor_immediate_optical_cutoff()
    timing_res, timing_report = drill_replay_timing_qualification(
        lsl_result=lsl_res,
        sab_result=sab_res,
        hot_swap_result=swap_res,
        supervisor_result=sup_res,
        overflow_detector=overflow_detector,
    )

    drills = (bf_res, lsl_res, sab_res, swap_res, sup_res, timing_res)
    all_passed = all(drill.passed for drill in drills)
    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat()
    timing_dict = cast(dict[str, Any], json.loads(canonical_timing_report_json(timing_report)))

    body: dict[str, Any] = {
        "schema": CHAOS_REPORT_SCHEMA_V1,
        "generated_at": generated_at,
        "all_passed": all_passed,
        "drills": [drill.to_dict() for drill in drills],
        "timing_report": timing_dict,
    }
    digest = _compute_digest(body)
    report = SafetyChaosReport(
        schema=CHAOS_REPORT_SCHEMA_V1,
        generated_at=generated_at,
        all_passed=all_passed,
        drills=drills,
        timing_report=timing_dict,
        report_sha256=digest,
    )
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for executing the software safety chaos suite.

    Parameters
    ----------
    argv : list[str] | None
        Optional CLI arguments (defaults to ``sys.argv[1:]``).

    Returns
    -------
    int
        ``0`` when every chaos drill passed, else ``1``.
    """
    parser = argparse.ArgumentParser(
        description="Run Fluctara software safety chaos drills and replay timing qualification."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write the canonical JSON chaos report.",
    )
    parser.add_argument(
        "--simulate-broken-overflow-latch",
        action="store_true",
        help="Inject a broken ring-overflow latch to verify fail-closed exit status.",
    )
    args = parser.parse_args(argv)
    detector = (
        _broken_overflow_detector
        if args.simulate_broken_overflow_latch
        else _default_overflow_detector
    )
    report = run_safety_chaos_suite(output_path=args.output, overflow_detector=detector)
    print(json.dumps({"all_passed": report.all_passed, "report_sha256": report.report_sha256}))
    return 0 if report.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
