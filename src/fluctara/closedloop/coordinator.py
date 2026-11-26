# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coordinator
"""Closed-loop coordinator — bridges EVS, biometrics, and entrainment engines."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.closedloop.state_metrics import (
    RULE_METRICS,
    arousal_from_heart_rate,
    focus_from_bands,
    stress_from_rmssd,
)
from fluctara.closedloop.trust import ControlTrustGate, TrustDecision
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.acquisition import AcquisitionMonitor
from fluctara.devices.frames import signal_frame_to_device_data
from fluctara.devices.sensor_projector import (
    ChannelProjectionConfig,
    KuramotoObsTuple,
    SensorBusRouter,
)
from fluctara.protocols.breath_pacer import extend_rr_window, valid_rr_chunk, window_coherence

if TYPE_CHECKING:
    from fluctara.scpn.bridge import CompiledKuramotoBridge


@dataclass
class AdaptationEvent:
    """Closed-loop adaptation event stored for session history.

    Parameters
    ----------
    timestamp:
        Unix timestamp for the emitted adaptation event.
    evs_score:
        Latest EVS score if EEG processing emitted one.
    metrics:
        The state estimates the rules read (``stress``, ``coherence``, ``focus``,
        ``arousal``), each 0–1 or ``None`` when its inputs were unavailable.
    outcomes:
        Rule-engine outcomes returned by the configured closed-loop engine.
    action:
        Coordinator action string derived from the highest-priority outcome.
    """

    timestamp: float
    evs_score: float | None
    metrics: dict[str, float | None]
    outcomes: list[dict[str, Any]]
    action: str


class ClosedLoopCoordinator:
    """Polls EVS + biometrics on each data arrival, applies adaptation rules."""

    MAX_HISTORY = 200

    #: EEG samples per channel the band powers are computed over (the biometrics window).
    EEG_WINDOW = 256

    #: Entrainment beat band the adapted frequency is clamped to (Hz).
    MIN_HZ = FrequencyController.MIN_BEAT_HZ
    MAX_HZ = FrequencyController.MAX_BEAT_HZ

    def __init__(self, base_frequency: float = 10.0) -> None:
        self._evs: Any = None
        self._bio: Any = None
        self._loop: Any = None
        self._entrainment: Any = None
        self._running = False
        self._start_time: float | None = None
        self._history: list[dict[str, Any]] = []
        self._frequency_controller = FrequencyController(base_beat_hz=base_frequency)
        self._lock = threading.Lock()
        self._acquisition = AcquisitionMonitor()
        self._trust = ControlTrustGate()
        self._trust_events: list[dict[str, Any]] = []
        self._eeg_rings: list[deque[float]] = []
        # Recent RR intervals, scored for spectral HRV coherence like the breath pacer.
        self._rr_window: deque[float] = deque()
        self._sensor_bus: SensorBusRouter | None = None
        self._artifact_pipeline: Any = None
        self._last_artifact_report: dict[str, Any] | None = None

    def attach_artifact_pipeline(self, pipeline: Any | None) -> None:
        """Attach or detach an online EEG artifact cleaning pipeline.

        When attached (for example ``fluctara_engine.RustArtifactPipeline``), incoming
        EEG blocks (and optional synchronised ``imu_channels``) pass through adaptive
        mains notch filtering, IMU-referenced RLS/NLMS motion cancellation, Online ASR
        (``>= 8`` channels) or channel micro-veto fallback before EVS scoring and
        adaptation-rule evaluation. Blocks flagged with ``block_vetoed`` hold rule
        emission so movement or ocular artefacts never trigger stimulation changes.

        Parameters
        ----------
        pipeline:
            An object implementing ``process_block(eeg_channels, imu_channels=None)``
            and ``reset()``, or ``None`` to detach.
        """
        with self._lock:
            self._artifact_pipeline = pipeline
            self._last_artifact_report = None

    @property
    def last_artifact_report(self) -> dict[str, Any] | None:
        """Return a shallow copy of the latest artifact pipeline report, if any."""
        with self._lock:
            return dict(self._last_artifact_report) if self._last_artifact_report else None

    def _bus(self) -> SensorBusRouter:
        if self._sensor_bus is None:
            self._sensor_bus = SensorBusRouter()
        return self._sensor_bus

    def attach_kuramoto(self, bridge: CompiledKuramotoBridge | None) -> None:
        """Attach or detach a compiled Kuramoto bridge receiving Tier-1 sensor observations."""
        with self._lock:
            self._bus().attach_kuramoto(bridge)

    def configure_sensor_channel(
        self,
        stream_id: str,
        channel_index: int,
        config: ChannelProjectionConfig,
    ) -> None:
        """Bind phase-extraction and optional Kuramoto slot parameters to a sensor channel."""
        with self._lock:
            self._bus().configure_channel(stream_id, channel_index, config)

    def unplug_sensor_stream(self, stream_id: str) -> list[KuramotoObsTuple]:
        """Hot-unplug ``stream_id`` mid-session and zero any bound Kuramoto observation slots."""
        with self._lock:
            return self._bus().unplug_stream(stream_id)

    def sensor_bus_summary(self) -> dict[str, Any]:
        """Return active sensor-bus streams, Tier 1/2 projections, and Tier-3 shrinkage pairs."""
        with self._lock:
            return self._bus().summary()

    def configure(
        self,
        evs: Any = None,
        bio: Any = None,
        loop_engine: Any = None,
        entrainment: Any = None,
        base_frequency: float | None = None,
    ) -> None:
        """Attach engines and optional base frequency to the coordinator."""
        with self._lock:
            if evs is not None:
                self._evs = evs
            if bio is not None:
                self._bio = bio
            if loop_engine is not None:
                self._loop = loop_engine
            if entrainment is not None:
                self._entrainment = entrainment
            if base_frequency is not None:
                self._frequency_controller = FrequencyController(base_beat_hz=base_frequency)

    def start(self) -> None:
        """Start the closed-loop session and reset frequency adaptation state."""
        with self._lock:
            self._running = True
            self._start_time = time.monotonic()
            # Each session adapts outward from the configured base frequency.
            self._frequency_controller.reset()
            self._sync_evs_target()
            # A new session never computes bands from the previous session's samples.
            self._eeg_rings.clear()
            self._rr_window.clear()
            # A new session re-establishes trust; a latched refusal must not
            # survive into a session the operator has deliberately started.
            self._trust.reset()
            self._trust_events.clear()
            if self._sensor_bus is not None:
                self._sensor_bus.reset()
            if self._artifact_pipeline is not None:
                self._artifact_pipeline.reset()
            self._last_artifact_report = None

    def stop(self) -> None:
        """Stop the closed-loop session without clearing recorded events."""
        with self._lock:
            self._running = False
            self._start_time = None

    @property
    def is_running(self) -> bool:
        """Return whether the coordinator is accepting device data."""
        return self._running

    def _hold_if_latched_off(self) -> bool:
        """Refuse legacy mapping commands once the trust gate has latched ``OFF``."""
        with self._lock:
            if not self._trust.is_off:
                return False
            decision = self._trust.evaluate_silence(time.monotonic_ns())
        self._record_trust(decision)
        return True

    def ingest_sensor_frame(self, frame: SignalFrame) -> dict[str, Any]:
        """Judge, project, and optionally adapt on one canonical :class:`SignalFrame`.

        Even when the closed-loop rule session is idle, admitted frames update the
        causal sensor projector and any attached Kuramoto $H_{ik}$ slots so connected
        devices expose live phase, quality, and routing tiers without starting audio
        adaptation.
        """
        admitted, decision = self._judge_frame(frame)
        if not admitted:
            with self._lock:
                if self._sensor_bus is not None:
                    self._sensor_bus.hold_stream(frame.stream_id)
            return {
                "admitted": False,
                "admission": decision.admission.value,
                "reason": decision.reason,
                "projection": None,
                "event": None,
            }
        with self._lock:
            projection = self._bus().project_admitted_frame(frame)
            running = self._running
        event: dict[str, Any] | None = None
        if running:
            projected_data = signal_frame_to_device_data(frame)
            projected_data["sensor_projection"] = projection
            event = self._feed_and_evaluate(projected_data)
        return {
            "admitted": True,
            "admission": decision.admission.value,
            "reason": decision.reason,
            "projection": projection,
            "event": event,
        }

    def on_data(self, device_data: dict[str, Any] | SignalFrame) -> dict[str, Any] | None:
        """Process one device-data packet through EVS, biometrics, and rules.

        A canonical :class:`SignalFrame` carries the provenance needed to judge
        whether it may drive a command at all, so it passes the control-admission
        gate and :class:`SensorBusRouter` first. A refused frame produces no command
        and is recorded as a trust receipt, which is kept apart from the adaptation
        history: a measurement receipt and a command receipt must not be read as one
        record.

        A legacy mapping carries no provenance, so per-frame continuity cannot be
        judged on it; however, once the gate has latched ``OFF``, every command path
        is held until an operator deliberately restarts the session.
        """
        if isinstance(device_data, SignalFrame):
            outcome = self.ingest_sensor_frame(device_data)
            res_event = outcome["event"]
            return res_event if isinstance(res_event, dict) else None
        if self._hold_if_latched_off():
            return None
        return self._feed_and_evaluate(device_data)

    def _ingest_rr_intervals(self, bio: Any, device_data: dict[str, Any]) -> None:
        """Ingest cardiac RR intervals regardless of whether an EEG block was vetoed."""
        if bio is None:
            return
        rr_list = device_data.get("rr_intervals_ms")
        if isinstance(rr_list, list) and rr_list:
            for interval_ms in rr_list:
                bio.add_rr_interval(interval_ms)
        else:
            hr_rr = device_data.get("hr_rr_ms")
            if hr_rr is not None:
                bio.add_rr_interval(hr_rr)

    @property
    def has_artifact_pipeline(self) -> bool:
        """Return whether an online biosignal artefact pipeline is currently attached."""
        with self._lock:
            return self._artifact_pipeline is not None

    def clean_eeg_packet(self, device_data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Run an attached artefact pipeline on ``device_data['eeg_channels']``.

        Returns ``(effective_data, eeg_vetoed)``. Pipeline refusals such as
        ``NonFiniteInput`` or shape mismatches are caught fail-closed as a
        vetoed block (recorded in :attr:`last_artifact_report`) instead of
        raising out of real-time ingestion.
        """
        with self._lock:
            artifact_pipeline = self._artifact_pipeline
        eeg = device_data.get("eeg_channels")
        if not eeg or artifact_pipeline is None:
            return device_data, False
        imu = device_data.get("imu_channels")
        try:
            cleaned_eeg, report = artifact_pipeline.process_block(eeg, imu)
        except ValueError as exc:
            with self._lock:
                self._last_artifact_report = {
                    "mode": "error_veto",
                    "block_vetoed": True,
                    "error": str(exc),
                }
            return device_data, True
        report_dict = dict(report)
        with self._lock:
            self._last_artifact_report = report_dict
        if report_dict.get("block_vetoed"):
            return device_data, True
        return {**device_data, "eeg_channels": cleaned_eeg}, False

    def _feed_and_evaluate(self, device_data: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            if not self._running:
                return None
            evs = self._evs
            bio = self._bio

        effective_data, eeg_vetoed = self.clean_eeg_packet(device_data)
        # Always ingest cardiac RR intervals even when an EEG block is vetoed.
        self._ingest_rr_intervals(bio, effective_data)
        if eeg_vetoed:
            return None

        snapshot = None
        eeg = effective_data.get("eeg_channels")
        if eeg and evs is not None:
            for voltage in eeg[0]:
                result = evs.add_sample(voltage)
                if result is not None:
                    snapshot = result
        return self.evaluate_ingested(effective_data, snapshot)

    def evaluate_ingested(
        self, device_data: dict[str, Any], snapshot: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """Evaluate the adaptation rules for a packet already fed to the attached engines.

        A caller that feeds the same EVS scorer and biometrics analyzer itself (the session
        orchestrator does, because it needs the EVS snapshot to drive its own state) must
        not hand the packet to :meth:`on_data` as well: every sample would be counted twice,
        which corrupts the EVS windows and the RR-interval statistics.

        Parameters
        ----------
        device_data:
            The packet the caller already fed; read here for EEG band powers only.
        snapshot:
            The EVS snapshot that feeding produced, or ``None`` when no window completed.

        Returns
        -------
        dict or None
            The adaptation event when a rule fired, otherwise ``None``.
        """
        if self._hold_if_latched_off():
            return None
        with self._lock:
            if not self._running:
                return None
            bio = self._bio
            loop = self._loop
            elapsed = time.monotonic() - self._start_time if self._start_time else 0.0

        evs_score = None
        if snapshot is not None:
            evs_score = snapshot.get("evs_score", snapshot.get("score"))
        eeg = device_data.get("eeg_channels")

        bands = {}
        hrv = None
        if bio is not None:
            window = self._eeg_window(eeg) if eeg else None
            if window is not None:
                bands = bio.eeg_band_powers(window)
            hrv = bio.analyze_hrv()

        rr_arg = device_data.get("rr_intervals_ms", device_data.get("hr_rr_ms"))
        metrics = self._rule_metrics(rr_arg, bands, hrv)
        outcomes = []
        if loop is not None:
            # An unavailable estimate is NaN, which no threshold comparison passes.
            vector = [math.nan if metrics[name] is None else metrics[name] for name in RULE_METRICS]
            outcomes = loop.evaluate_rules(vector, elapsed)

        if not outcomes:
            return None

        action = self._interpret_outcomes(outcomes)
        event = {
            "timestamp": time.time(),
            "evs_score": evs_score,
            "metrics": metrics,
            "outcomes": outcomes,
            "action": action,
        }

        with self._lock:
            self._history.append(event)
            if len(self._history) > self.MAX_HISTORY:
                self._history = self._history[-self.MAX_HISTORY :]

        return event

    def _eeg_window(self, eeg: list[list[float]]) -> list[float] | None:
        """Add a packet's EEG to the per-channel rings and return a full window, if any.

        Live adapters deliver EEG in small chunks (an LSL inlet polled every 0.1 s at
        256 Hz yields about 25 samples), so a single packet never holds a whole window;
        band powers come from the latest ``EEG_WINDOW`` samples each channel has received.

        Parameters
        ----------
        eeg:
            One list of samples per channel.

        Returns
        -------
        list of float or None
            The latest window of the first channel that has filled one, else ``None``.
        """
        with self._lock:
            while len(self._eeg_rings) < len(eeg):
                self._eeg_rings.append(deque(maxlen=self.EEG_WINDOW))
            for ring, samples in zip(self._eeg_rings, eeg, strict=False):
                ring.extend(samples)
            for ring in self._eeg_rings[: len(eeg)]:
                if len(ring) == self.EEG_WINDOW:
                    return list(ring)
        return None

    def _judge_frame(self, frame: SignalFrame) -> tuple[bool, TrustDecision]:
        """Judge one canonical frame and record the decision as a trust receipt."""
        observation = self._acquisition.observe(
            frame,
            stream_key=frame.stream_id,
            arrival_ns=time.monotonic_ns(),
            arrival_epoch_id="host.monotonic",
            retention_policy_ref=None,
        )
        decision = self._trust.evaluate(observation)
        self._record_trust(decision)
        return decision.admits_command, decision

    def _record_trust(self, decision: TrustDecision) -> None:
        """Append one trust receipt, bounded like the adaptation history."""
        receipt = {
            "timestamp": time.time(),
            "admission": decision.admission.value,
            "reason": decision.reason,
            "state": None if decision.state is None else decision.state.value,
            "consecutive_untrusted": decision.consecutive_untrusted,
            "stale_ns": decision.stale_ns,
        }
        with self._lock:
            self._trust_events.append(receipt)
            if len(self._trust_events) > self.MAX_HISTORY:
                self._trust_events = self._trust_events[-self.MAX_HISTORY :]

    def trust_receipts(self, n: int = 20) -> list[dict[str, Any]]:
        """Return up to ``n`` most recent admission decisions.

        These are measurement-side receipts and are deliberately not merged into
        :meth:`history`, which holds command-side receipts only.
        """
        with self._lock:
            return list(self._trust_events[-n:])

    def status(self) -> dict[str, Any]:
        """Return the current coordinator and frequency-controller status."""
        with self._lock:
            return {
                "running": self._running,
                "has_evs": self._evs is not None,
                "has_bio": self._bio is not None,
                "has_loop": self._loop is not None,
                "has_entrainment": self._entrainment is not None,
                "adaptation_count": len(self._history),
                "target_frequency": round(self._frequency_controller.current_beat_hz, 3),
                "frequency_adjustment_count": len(self._frequency_controller.history),
                "control_admission_off": self._trust.is_off,
                "trust_receipt_count": len(self._trust_events),
                "active_sensor_streams": (
                    0
                    if self._sensor_bus is None
                    else self._sensor_bus.projector.active_stream_count()
                ),
                "has_kuramoto": False
                if self._sensor_bus is None
                else self._sensor_bus.has_kuramoto,
            }

    def history(self, n: int = 20) -> list[dict[str, Any]]:
        """Return up to ``n`` most recent adaptation events."""
        with self._lock:
            return list(self._history[-n:])

    def _rule_metrics(
        self, rr_ms: Any, bands: dict[str, Any], hrv: dict[str, Any] | None
    ) -> dict[str, float | None]:
        """Return the state estimates the adaptation rules read, in their units (0–1).

        The default rules index their input as stress, coherence, focus and arousal
        (:data:`RULE_METRICS`). Stress comes from RMSSD and arousal from mean heart
        rate, focus from the alpha and theta band powers, and coherence is the spectral
        HRV coherence of the RR intervals received in the last 64 s. An estimate whose
        inputs are missing, or a coherence window still under 25 s, is ``None``.

        Parameters
        ----------
        rr_ms:
            The packet's RR interval in milliseconds, if it carried one.
        bands:
            EEG band powers of the latest full window, or an empty mapping.
        hrv:
            The biometrics analyzer's HRV metrics, or ``None`` before it has enough beats.
        """

        def finite(value: Any) -> float | None:
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            return float(value) if math.isfinite(value) else None

        rmssd = finite(hrv.get("rmssd_ms")) if hrv else None
        heart_rate = finite(hrv.get("mean_hr_bpm")) if hrv else None
        alpha, theta = finite(bands.get("alpha")), finite(bands.get("theta"))
        if isinstance(rr_ms, list):
            chunk = valid_rr_chunk(rr_ms) if rr_ms else None
        else:
            chunk = valid_rr_chunk([rr_ms]) if rr_ms is not None else None
        with self._lock:
            if chunk:
                extend_rr_window(self._rr_window, chunk)
            coherence = window_coherence(self._rr_window)
        return {
            "stress": None if rmssd is None else stress_from_rmssd(rmssd),
            "coherence": coherence,
            "focus": None if alpha is None or theta is None else focus_from_bands(alpha, theta),
            "arousal": None if heart_rate is None else arousal_from_heart_rate(heart_rate),
        }

    def _apply_frequency_delta(self, delta: float) -> float:
        """Apply an adjustment delta to the running target, clamped to the band.

        The EVS scorer follows the new target, so entrainment is scored against the
        frequency the listener now hears.
        """
        with self._lock:
            previous = self._frequency_controller.current_beat_hz
            adjustment = self._frequency_controller.apply_delta(delta)
            if adjustment.new_beat_hz != previous:
                self._sync_evs_target()
            return round(adjustment.new_beat_hz, 3)

    def _sync_evs_target(self) -> None:
        """Point the attached EVS scorer at the frequency currently played.

        The scorer returns no snapshot until it has a target, so without this a session
        never scores entrainment. Changing the target clears its windows but keeps the
        baseline. Callers hold ``self._lock``.
        """
        if self._evs is not None:
            self._evs.set_target(self._frequency_controller.current_beat_hz)

    def _interpret_outcomes(self, outcomes: list[dict[str, Any]]) -> str:
        # Explicit outcome schema (e.g. orchestration rules that name an action).
        for o in outcomes:
            if o.get("action") == "adjust_frequency":
                return f"adjust_frequency:{o.get('value', 0)}"
            if o.get("action") == "switch_protocol":
                return f"switch_protocol:{o.get('protocol_id', 'unknown')}"
        # Rust AdaptationEngine schema: {rule_name, param_index, adjustment,
        # confidence}. param_index 0 is the entrainment frequency; apply the
        # highest-confidence adjustment as a delta on the running target.
        freq = [o for o in outcomes if o.get("param_index") == 0 and "adjustment" in o]
        if freq:
            best = max(freq, key=lambda o: o.get("confidence", 0.0))
            target = self._apply_frequency_delta(float(best.get("adjustment", 0.0)))
            return f"adjust_frequency:{target}"
        return "no_action"
