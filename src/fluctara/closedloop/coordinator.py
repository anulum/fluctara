# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coordinator
"""Closed-loop coordinator — bridges EVS, biometrics, and entrainment engines."""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fluctara.biometrics.processing import band_power_window, declared_eeg_rate
from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.closedloop.state_metrics import (
    RULE_METRICS,
    arousal_from_heart_rate,
    focus_from_bands,
    stress_from_rmssd,
)
from fluctara.closedloop.trust import ControlTrustGate, TrustDecision
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionObservation
from fluctara.devices.frames import signal_frame_to_device_data
from fluctara.devices.sensor_projector import (
    ChannelProjectionConfig,
    KuramotoObsTuple,
    SensorBusRouter,
)
from fluctara.protocols.breath_pacer import extend_rr_window, valid_rr_chunk, window_coherence

if TYPE_CHECKING:
    from fluctara.closedloop.state_mirror import (
        ClosedLoopBarrier,
        ClosedLoopStateMirror,
        MirrorPublishResult,
    )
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


#: Source-kind prefix of a recorded device session replayed through the device stack
#: (:class:`~fluctara.devices.neuro.brainflow_adapter.BrainFlowPlayback`).
REPLAY_SOURCE_KIND_PREFIX = "brainflow.playback."

#: Why a replayed device session's frame never reaches the command path.
REPLAY_NOT_COMMANDABLE = "replay_not_commandable"

_EegStreamKey = tuple[str, str] | None


@dataclass
class _EegStreamRings:
    """Per-stream EEG sliding windows and the sample rate their samples were recorded at."""

    rate: float | None
    rings: list[deque[float]]


def eeg_stream_key(device_data: dict[str, Any]) -> _EegStreamKey:
    """Return the stream identity key for EEG windowing, or ``None`` for unlabelled packets.

    The frame's ``stream_id`` wins, then a top-level ``stream_id``, then ``device_id``. The
    coordinator keys its EEG windows and its EVS scorers by it, and a session locks its EVS
    scorer to the first key it sees.
    """
    frame = device_data.get("frame")
    if isinstance(frame, dict):
        frame_stream_id = frame.get("stream_id")
        if isinstance(frame_stream_id, str) and frame_stream_id:
            return ("stream", frame_stream_id)
    stream_id = device_data.get("stream_id")
    if isinstance(stream_id, str) and stream_id:
        return ("stream", stream_id)
    device_id = device_data.get("device_id")
    if isinstance(device_id, str) and device_id:
        return ("device", device_id)
    return None


#: The name the per-stream EEG windows were introduced under; kept for existing callers.
_eeg_stream_key = eeg_stream_key


def _evs_stream_label(key: _EegStreamKey) -> str:
    """Return a stream key's label: ``stream:<id>``, ``device:<id>`` or ``unlabelled``."""
    return "unlabelled" if key is None else f"{key[0]}:{key[1]}"


def _known_number(value: Any) -> float | None:
    """Return ``value`` as a float when it is a real number, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _known_count(scorer: Any) -> int | None:
    """Return a scorer's ``samples_added`` as an integer when it reports one, else ``None``."""
    count = _known_number(getattr(scorer, "samples_added", None))
    return None if count is None else int(count)


#: The primary EVS stream before the first EEG reading of a session.
_PRIMARY_UNSET: Any = object()

#: The primary EVS stream after it left the session or changed rate.
_PRIMARY_RETIRED: Any = object()


class ClosedLoopCoordinator:
    """Polls EVS + biometrics on each data arrival, applies adaptation rules."""

    MAX_HISTORY = 200

    #: EEG samples per channel the band powers are computed over (the biometrics window).
    EEG_WINDOW = 256

    #: Maximum concurrent EEG streams retaining sliding windows (least recently used evicted).
    MAX_EEG_RING_STREAMS = 16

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
        self._replay_command_refusals = 0
        # Per-stream EEG sliding windows (bounded LRU so concurrent streams never mix or clear).
        self._eeg_rings: OrderedDict[_EegStreamKey, _EegStreamRings] = OrderedDict()
        # The first EEG stream of a session is scored by the attached EVS scorer; every other
        # stream by its own scorer, so no EVS window ever holds two streams' samples.
        self._evs_primary: Any = _PRIMARY_UNSET
        self._evs_streams: OrderedDict[_EegStreamKey, Any] = OrderedDict()
        # Recent RR intervals, scored for spectral HRV coherence like the breath pacer.
        self._rr_window: deque[float] = deque()
        self._sensor_bus: SensorBusRouter | None = None
        self._artifact_pipeline: Any = None
        self._last_artifact_report: dict[str, Any] | None = None
        self._state_mirror: ClosedLoopStateMirror | None = None
        self._mirror_account_id: str | None = None
        self._last_published_revision: int = 0
        self._mirror_generation: int = 0
        self._local_generation: int = 0
        self._last_acknowledged_generation: int | None = None
        self._last_acknowledged_target_hz: float | None = None

    def attach_state_mirror(
        self,
        mirror: ClosedLoopStateMirror | None,
        account_id: str | None,
    ) -> None:
        """Bind or detach a cross-worker :class:`ClosedLoopStateMirror` for this account."""
        with self._lock:
            if self._state_mirror is mirror and self._mirror_account_id == account_id:
                return
            self._state_mirror = mirror
            self._mirror_account_id = account_id
            self._last_published_revision = 0
            self._mirror_generation = 0

    def _local_status_unlocked(self) -> dict[str, Any]:
        """Build the local status dictionary; caller holds ``self._lock``."""
        return {
            "running": self._running,
            "has_evs": self._evs is not None,
            "evs_streams": len(self._evs_streams)
            + (1 if self._evs is not None and self._evs_primary_active_unlocked() else 0),
            "evs_primary_retired": self._evs_primary is _PRIMARY_RETIRED,
            "has_bio": self._bio is not None,
            "has_loop": self._loop is not None,
            "has_entrainment": self._entrainment is not None,
            "adaptation_count": len(self._history),
            "target_frequency": round(self._frequency_controller.current_beat_hz, 3),
            "frequency_adjustment_count": len(self._frequency_controller.history),
            "control_admission_off": self._trust.is_off,
            "trust_receipt_count": len(self._trust_events),
            "active_sensor_streams": (
                0 if self._sensor_bus is None else self._sensor_bus.projector.active_stream_count()
            ),
            "has_kuramoto": False if self._sensor_bus is None else self._sensor_bus.has_kuramoto,
            "replay_command_refusals": self._replay_command_refusals,
        }

    def _reset_erased_local(
        self,
        *,
        revision: int = 0,
        command_generation: int = 0,
    ) -> None:
        """Clear local runtime state after another worker erased this account's loop."""
        with self._lock:
            self._running = False
            self._start_time = None
            self._local_generation += 1
            self._history.clear()
            self._trust_events.clear()
            self._eeg_rings.clear()
            self._evs_streams.clear()
            self._evs_primary = _PRIMARY_UNSET
            self._rr_window.clear()
            self._last_published_revision = revision
            self._mirror_generation = command_generation

    def _reconcile_mirror_barrier(
        self,
        barrier: ClosedLoopBarrier,
        *,
        expected_generation: int | None = None,
    ) -> None:
        """Reconcile local running and erased state with an authoritative mirror barrier."""
        if barrier.withdrawn:
            self._reset_erased_local(
                revision=barrier.revision,
                command_generation=barrier.command_generation,
            )
            return
        with self._lock:
            if not barrier.running or (
                expected_generation is not None
                and barrier.command_generation != expected_generation
            ):
                self._running = False
                self._start_time = None
            self._last_published_revision = barrier.revision
            self._mirror_generation = barrier.command_generation

    def _reconcile_publish_rejection(
        self,
        outcome: MirrorPublishResult,
        *,
        expected_generation: int,
    ) -> None:
        """Apply local stop or erasure immediately when a fenced mirror write is rejected."""
        if outcome.withdrawn:
            self._reset_erased_local(
                revision=outcome.revision,
                command_generation=outcome.command_generation,
            )
            return
        with self._lock:
            if not outcome.running or outcome.command_generation != expected_generation:
                self._running = False
                self._start_time = None
            self._last_published_revision = outcome.revision
            self._mirror_generation = outcome.command_generation

    def _publish_mirror_snapshot(self, *, require_running: bool = False) -> bool:
        """Publish a revision-fenced snapshot to the attached mirror, if any."""
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            if mirror is None or account_id is None:
                return True
            expected_rev = self._last_published_revision
            expected_gen = self._mirror_generation
            local_status = self._local_status_unlocked()
            local_history = list(self._history)
        outcome = mirror.publish(
            account_id,
            local_status,
            local_history,
            expected_revision=expected_rev,
            expected_generation=expected_gen,
            require_running=require_running,
        )
        if not outcome.committed:
            self._reconcile_publish_rejection(outcome, expected_generation=expected_gen)
            return False
        with self._lock:
            if (
                self._last_published_revision == expected_rev
                and self._mirror_generation == expected_gen
            ):
                self._last_published_revision = outcome.revision
                self._mirror_generation = outcome.command_generation
        return True

    def _sync_mirror_before_ingest(self) -> None:
        """Honour a cross-worker stop, newer generation, or biometric erasure before ingesting."""
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            last_rev = self._last_published_revision
            expected_gen = self._mirror_generation
        if mirror is None or account_id is None:
            return
        snap, barrier = mirror.load_state(account_id)
        if barrier is None:
            if last_rev > 0:
                self._reset_erased_local()
            return
        if barrier.withdrawn:
            self._reconcile_mirror_barrier(barrier, expected_generation=expected_gen)
            return
        if (
            snap is None
            or not snap.running
            or (expected_gen > 0 and barrier.command_generation != expected_gen)
        ):
            self._reconcile_mirror_barrier(barrier, expected_generation=expected_gen)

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
        self._publish_mirror_snapshot()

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
            detached = self._bus().unplug_stream(stream_id)
            self._eeg_rings.pop(("stream", stream_id), None)
            self._evs_streams.pop(("stream", stream_id), None)
            if self._evs_primary == ("stream", stream_id):
                # The attached scorer's window belongs to the departed stream; no later
                # stream may continue it.
                self._evs_primary = _PRIMARY_RETIRED
        self._publish_mirror_snapshot()
        return detached

    @property
    def eeg_ring_stream_count(self) -> int:
        """Return the number of EEG streams currently retaining sliding windows."""
        with self._lock:
            return len(self._eeg_rings)

    def _evs_primary_active_unlocked(self) -> bool:
        """Say whether a stream is still scored by the attached scorer; caller holds the lock."""
        return self._evs_primary is not _PRIMARY_UNSET and self._evs_primary is not _PRIMARY_RETIRED

    def evs_streams(self) -> list[dict[str, Any]]:
        """Return the EEG streams being scored for EVS, the primary first.

        Each entry has ``stream`` (``stream:<id>``, ``device:<id>`` or ``unlabelled``),
        ``role`` (``primary`` for the stream the attached scorer reads, ``secondary`` for a
        stream with its own scorer), ``sample_rate``, ``samples_added`` and ``target_hz``.
        """
        with self._lock:
            scored: list[tuple[str, _EegStreamKey, Any]] = []
            if self._evs is not None and self._evs_primary_active_unlocked():
                scored.append(("primary", self._evs_primary, self._evs))
            scored += [("secondary", key, scorer) for key, scorer in self._evs_streams.items()]
        return [
            {
                "stream": _evs_stream_label(key),
                "role": role,
                "sample_rate": _known_number(getattr(scorer, "sample_rate", None)),
                "samples_added": _known_count(scorer),
                "target_hz": scorer.target_hz,
            }
            for role, key, scorer in scored
        ]

    def _evs_scorer_for(self, attached: Any, device_data: dict[str, Any]) -> Any | None:
        """Return the EVS scorer for this packet's stream, or ``None`` when it is not scored.

        The first EEG stream of a session is read by ``attached``, the scorer the caller
        configured, as one headset always was; while it is still empty it is rebuilt at that
        stream's declared rate. Every other stream, and the first stream after it changes
        rate, is read by its own scorer from :meth:`EVSScorer.sibling` at its rate, kept like
        the EEG windows (least recently used beyond :attr:`MAX_EEG_RING_STREAMS`). A packet
        whose rate cannot be used is not scored, and a stream is not scored at all when
        ``attached`` cannot build siblings, so two streams never share a window.
        """
        usable, declared = declared_eeg_rate(device_data)
        if not usable:
            return None
        key = eeg_stream_key(device_data)
        with self._lock:
            # A scorer that reports no numeric rate is fed as it always was, unchecked.
            attached_rate = _known_number(getattr(attached, "sample_rate", None))
            if self._evs_primary is _PRIMARY_UNSET:
                self._evs_primary = key
                if (
                    declared is not None
                    and attached_rate is not None
                    and declared != attached_rate
                    and _known_number(getattr(attached, "samples_added", None)) == 0
                    and hasattr(attached, "retune")
                ):
                    with contextlib.suppress(RuntimeError, ValueError):
                        attached.retune(declared)
                    attached_rate = _known_number(attached.sample_rate)
            if key == self._evs_primary and self._evs_primary_active_unlocked():
                if declared is None or attached_rate is None or declared == attached_rate:
                    return attached
                # The primary stream changed rate: its new samples cannot join the window.
                self._evs_primary = _PRIMARY_RETIRED
            rate = attached_rate if declared is None else declared
            if rate is None:
                return None
            scorer = self._evs_streams.get(key)
            if scorer is None or _known_number(scorer.sample_rate) != rate:
                make = getattr(attached, "sibling", None)
                if make is None:
                    self._evs_streams.pop(key, None)
                    return None
                scorer = make(rate)
                scorer.set_target(self._frequency_controller.current_beat_hz)
                self._evs_streams[key] = scorer
            self._evs_streams.move_to_end(key)
            if len(self._evs_streams) > self.MAX_EEG_RING_STREAMS:
                self._evs_streams.popitem(last=False)
            return scorer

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
            self._local_generation += 1
            # Each session adapts outward from the configured base frequency.
            self._frequency_controller.reset()
            self._sync_evs_target()
            # A new session never computes bands from the previous session's samples.
            self._eeg_rings.clear()
            self._evs_streams.clear()
            self._evs_primary = _PRIMARY_UNSET
            self._rr_window.clear()
            # A new session re-establishes trust; a latched refusal must not
            # survive into a session the operator has deliberately started.
            self._trust.reset()
            self._trust_events.clear()
            self._replay_command_refusals = 0
            if self._sensor_bus is not None:
                self._sensor_bus.reset()
            if self._artifact_pipeline is not None:
                self._artifact_pipeline.reset()
            self._last_artifact_report = None
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            local_status = self._local_status_unlocked()
            local_history = list(self._history)
        if mirror is not None and account_id is not None:
            started = mirror.start_session(account_id, local_status, local_history)
            with self._lock:
                self._last_published_revision = started.revision
                self._mirror_generation = started.command_generation

    def stop(self, *, sync_mirror: bool = True) -> None:
        """Stop the closed-loop session without clearing recorded events."""
        with self._lock:
            self._running = False
            self._start_time = None
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            fallback_status = (
                self._local_status_unlocked()
                if sync_mirror and mirror is not None and account_id is not None
                else None
            )
        if (
            sync_mirror
            and mirror is not None
            and account_id is not None
            and fallback_status is not None
        ):
            stopped = mirror.request_stop(account_id, fallback_status)
            if stopped.withdrawn:
                self._reset_erased_local(
                    revision=stopped.revision,
                    command_generation=stopped.command_generation,
                )
            else:
                with self._lock:
                    self._last_published_revision = stopped.revision
                    self._mirror_generation = stopped.command_generation

    @property
    def is_running(self) -> bool:
        """Return whether the coordinator is accepting device data."""
        return self._running

    @property
    def command_generation(self) -> int:
        """Return the current monotonic command lifecycle generation."""
        with self._lock:
            if self._state_mirror is not None and self._mirror_account_id is not None:
                return self._mirror_generation
            return self._local_generation

    @property
    def last_acknowledged_generation(self) -> int | None:
        """Return the latest client-acknowledged command generation, if any."""
        with self._lock:
            return self._last_acknowledged_generation

    @property
    def last_acknowledged_target_hz(self) -> float | None:
        """Return the latest client-acknowledged entrainment frequency, if any."""
        with self._lock:
            return self._last_acknowledged_target_hz

    def verify_command_delivery(self, expected_generation: int) -> tuple[bool, int]:
        """Verify a previously planned command generation is still active before/after dispatch.

        When backed by a cross-process :class:`ClosedLoopStateMirror`, enters the
        per-account ``side_effect_guard`` and checks the committed mirror barrier so
        any remote stop or biometric withdrawal suppresses or revokes client command
        delivery.

        Parameters
        ----------
        expected_generation:
            Lifecycle generation recorded when the adaptation event was committed.

        Returns
        -------
        tuple of (bool, int)
            ``(allowed, authoritative_generation)``. ``allowed`` is ``False`` once a
            stop, withdrawal, or newer session generation has superseded
            ``expected_generation``.
        """
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            local_running = self._running
            local_gen = self._local_generation
        if mirror is None or account_id is None:
            ok = local_running and (expected_generation == 0 or local_gen == expected_generation)
            return ok, local_gen
        with mirror.side_effect_guard(account_id):
            _, active_barrier = mirror.load_state(account_id)
            if active_barrier is None:
                self._reset_erased_local()
                return False, 0
            if (
                active_barrier.withdrawn
                or not active_barrier.running
                or active_barrier.command_generation != expected_generation
            ):
                self._reconcile_mirror_barrier(
                    active_barrier,
                    expected_generation=expected_generation,
                )
                return False, active_barrier.command_generation
            return True, active_barrier.command_generation

    def record_command_ack(self, generation: int, target_hz: float) -> tuple[bool, int]:
        """Record a client command acknowledgement only if ``generation`` is still current."""
        allowed, authoritative_gen = self.verify_command_delivery(generation)
        if not allowed:
            return False, authoritative_gen
        with self._lock:
            self._last_acknowledged_generation = generation
            self._last_acknowledged_target_hz = target_hz
        return True, authoritative_gen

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

        A replayed device session (source kind :data:`REPLAY_SOURCE_KIND_PREFIX`) may be
        viewed, recorded and qualified, but never commanded: commands reflect measured
        state. Its admitted frames are projected and never reach the adaptation rules; the
        outcome names :data:`REPLAY_NOT_COMMANDABLE`. The rule reads the source kind, not the
        simulated flag, so offline shadow qualification of a replayed EDF recording
        (``replay.edf``) on its own coordinator still sees what the loop would command.
        """
        self._sync_mirror_before_ingest()
        admitted, decision = self._judge_frame(frame)
        if not admitted:
            with self._lock:
                if self._sensor_bus is not None:
                    self._sensor_bus.hold_stream(frame.stream_id)
            self._publish_mirror_snapshot()
            return {
                "admitted": False,
                "admission": decision.admission.value,
                "reason": decision.reason,
                "projection": None,
                "event": None,
                "command_refusal": None,
            }
        replay = frame.source.source_kind.startswith(REPLAY_SOURCE_KIND_PREFIX)
        with self._lock:
            projection = self._bus().project_admitted_frame(frame)
            running = self._running
            if replay:
                self._replay_command_refusals += 1
        event: dict[str, Any] | None = None
        if running and not replay:
            projected_data = signal_frame_to_device_data(frame)
            projected_data["sensor_projection"] = projection
            event = self._feed_and_evaluate(projected_data)
        if event is None:
            with self._lock:
                still_running = self._running
            if not running or still_running:
                self._publish_mirror_snapshot(require_running=running)
        return {
            "admitted": True,
            "admission": decision.admission.value,
            "reason": decision.reason,
            "projection": projection,
            "event": event,
            "command_refusal": REPLAY_NOT_COMMANDABLE if replay else None,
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
        self._sync_mirror_before_ingest()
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
        scorer = self._evs_scorer_for(evs, effective_data) if eeg and evs is not None else None
        if eeg and scorer is not None:
            for voltage in eeg[0]:
                result = scorer.add_sample(voltage)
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
        self._sync_mirror_before_ingest()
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
            usable, rate = declared_eeg_rate(device_data)
            stream_key = _eeg_stream_key(device_data)
            if eeg and not usable:
                # No window spans a packet that could not be read: samples on either side of
                # it never join one window, without clearing unrelated concurrent streams.
                with self._lock:
                    self._eeg_rings.pop(stream_key, None)
            window = self._eeg_window(eeg, rate, stream_key) if eeg and usable else None
            if window is not None:
                # Each window is read at the rate it was sampled at, never at a guessed 256 Hz.
                bands = (
                    bio.eeg_band_powers(window)
                    if rate is None
                    else bio.eeg_band_powers(window, sample_rate=rate)
                )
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

        with self._lock:
            if not self._running:
                return None
            action, pending_delta, projected_target = self._plan_outcomes_unlocked(outcomes)
            event = {
                "timestamp": time.time(),
                "evs_score": evs_score,
                "metrics": metrics,
                "outcomes": outcomes,
                "action": action,
            }
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            expected_rev = self._last_published_revision
            expected_gen = self._mirror_generation
            candidate_history = [*self._history, event][-self.MAX_HISTORY :]
            candidate_status = self._local_status_unlocked()
            candidate_status["adaptation_count"] = len(candidate_history)
            if pending_delta is not None:
                candidate_status["target_frequency"] = projected_target
                candidate_status["frequency_adjustment_count"] = min(
                    200,
                    int(candidate_status["frequency_adjustment_count"]) + 1,
                )

        if mirror is not None and account_id is not None:
            # Fence against remote stop/withdrawal BEFORE applying any command locally.
            outcome = mirror.publish(
                account_id,
                candidate_status,
                candidate_history,
                expected_revision=expected_rev,
                expected_generation=expected_gen,
                require_running=True,
            )
            if not outcome.committed:
                self._reconcile_publish_rejection(outcome, expected_generation=expected_gen)
                return None
            with mirror.side_effect_guard(account_id):
                _, active_barrier = mirror.load_state(account_id)
                if (
                    active_barrier is None
                    or active_barrier.withdrawn
                    or not active_barrier.running
                    or active_barrier.command_generation != outcome.command_generation
                ):
                    if active_barrier is not None:
                        self._reconcile_mirror_barrier(
                            active_barrier,
                            expected_generation=outcome.command_generation,
                        )
                    else:
                        self._reset_erased_local()
                    return None
                with self._lock:
                    if not self._running:
                        return None
                    if pending_delta is not None:
                        self._apply_frequency_delta_unlocked(pending_delta)
                    event["command_generation"] = outcome.command_generation
                    self._history.append(event)
                    if len(self._history) > self.MAX_HISTORY:
                        self._history = self._history[-self.MAX_HISTORY :]
                    self._last_published_revision = outcome.revision
                    self._mirror_generation = outcome.command_generation
                return event

        with self._lock:
            if pending_delta is not None:
                self._apply_frequency_delta_unlocked(pending_delta)
            self._history.append(event)
            if len(self._history) > self.MAX_HISTORY:
                self._history = self._history[-self.MAX_HISTORY :]

        return event

    def _eeg_window(
        self,
        eeg: list[list[float]],
        rate: float | None,
        stream_key: _EegStreamKey = None,
    ) -> list[float] | None:
        """Add a packet's EEG to that stream's per-channel rings and return a full window.

        Live adapters deliver EEG in small chunks (an LSL inlet polled every 0.1 s at
        256 Hz yields about 25 samples), so a single packet never holds a whole window;
        band powers come from the latest window of samples each channel has received on
        its own stream. Each stream keeps independent bounded rings so concurrent EEG
        streams at the same or different rates never interleave or clear each other.
        Within a single stream, samples at one rate never share a window with samples at
        another: a packet at a new rate clears that stream's rings first.

        Parameters
        ----------
        eeg:
            One list of samples per channel.
        rate:
            The packet's declared sample rate in hertz, or ``None`` when it declares none.
        stream_key:
            Stream identity key from :func:`_eeg_stream_key`, or ``None`` for legacy packets.

        Returns
        -------
        list of float or None
            The latest window of the first channel that has filled one, else ``None``.
        """
        # About one second of samples at the packet's rate (the analyser's window for it);
        # a reading without a rate keeps the 256-sample window it always had.
        size = self.EEG_WINDOW if rate is None else band_power_window(rate)
        with self._lock:
            entry = self._eeg_rings.get(stream_key)
            if entry is None or entry.rate != rate:
                entry = _EegStreamRings(rate=rate, rings=[])
                self._eeg_rings[stream_key] = entry
            self._eeg_rings.move_to_end(stream_key)
            if len(self._eeg_rings) > self.MAX_EEG_RING_STREAMS:
                self._eeg_rings.popitem(last=False)
            while len(entry.rings) < len(eeg):
                entry.rings.append(deque(maxlen=size))
            for ring, samples in zip(entry.rings, eeg, strict=False):
                ring.extend(samples)
            for ring in entry.rings[: len(eeg)]:
                if len(ring) == size:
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
        self._record_trust(decision, observation)
        return decision.admits_command, decision

    def _record_trust(
        self, decision: TrustDecision, observation: AcquisitionObservation | None = None
    ) -> None:
        """Append one trust receipt, bounded like the adaptation history.

        A receipt for a frame keeps the frame's source kind and simulated flag, so a replayed
        or generated frame is never recorded as live device data; a hold without a frame
        records ``None`` for both.
        """
        receipt = {
            "timestamp": time.time(),
            "admission": decision.admission.value,
            "reason": decision.reason,
            "state": None if decision.state is None else decision.state.value,
            "consecutive_untrusted": decision.consecutive_untrusted,
            "stale_ns": decision.stale_ns,
            "source_kind": None if observation is None else observation.source_kind,
            "source_simulated": None if observation is None else observation.source_simulated,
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
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            local = self._local_status_unlocked()
            last_rev = self._last_published_revision
            expected_gen = self._mirror_generation
        if mirror is None or account_id is None:
            return local
        snap, barrier = mirror.load_state(account_id)
        if barrier is None:
            if last_rev > 0:
                self._reset_erased_local()
                with self._lock:
                    return self._local_status_unlocked()
            return local
        if barrier.withdrawn or snap is None:
            self._reconcile_mirror_barrier(barrier, expected_generation=expected_gen)
            with self._lock:
                return self._local_status_unlocked()
        if not snap.running:
            self._reconcile_mirror_barrier(barrier, expected_generation=expected_gen)
        return dict(snap.status)

    def history(self, n: int = 20) -> list[dict[str, Any]]:
        """Return up to ``n`` most recent adaptation events."""
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            last_rev = self._last_published_revision
            expected_gen = self._mirror_generation
        if mirror is not None and account_id is not None:
            snap, barrier = mirror.load_state(account_id)
            if barrier is None:
                if last_rev > 0:
                    self._reset_erased_local()
                    return []
            elif barrier.withdrawn or snap is None:
                self._reconcile_mirror_barrier(barrier, expected_generation=expected_gen)
                return []
            else:
                return list(snap.history[-n:])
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

    def _apply_frequency_delta_unlocked(self, delta: float) -> float:
        """Apply an adjustment delta to the running target; caller holds ``self._lock``."""
        previous = self._frequency_controller.current_beat_hz
        adjustment = self._frequency_controller.apply_delta(delta)
        if adjustment.new_beat_hz != previous:
            self._sync_evs_target()
        return round(adjustment.new_beat_hz, 3)

    def _apply_frequency_delta(self, delta: float) -> float:
        """Apply an adjustment delta to the running target, clamped to the band.

        The EVS scorer follows the new target, so entrainment is scored against the
        frequency the listener now hears.
        """
        with self._lock:
            return self._apply_frequency_delta_unlocked(delta)

    def _sync_evs_target(self) -> None:
        """Point the attached EVS scorer, and every per-stream scorer, at the frequency played.

        The scorer returns no snapshot until it has a target, so without this a session
        never scores entrainment. Changing the target clears its windows but keeps the
        baseline. Callers hold ``self._lock``.
        """
        target = self._frequency_controller.current_beat_hz
        if self._evs is not None:
            self._evs.set_target(target)
        for scorer in self._evs_streams.values():
            scorer.set_target(target)

    def _plan_outcomes_unlocked(
        self, outcomes: list[dict[str, Any]]
    ) -> tuple[str, float | None, float]:
        """Compute candidate action and target beat without mutating state; caller holds lock."""
        current = round(self._frequency_controller.current_beat_hz, 3)
        for o in outcomes:
            if o.get("action") == "adjust_frequency":
                return f"adjust_frequency:{o.get('value', 0)}", None, current
            if o.get("action") == "switch_protocol":
                return f"switch_protocol:{o.get('protocol_id', 'unknown')}", None, current
        freq = [o for o in outcomes if o.get("param_index") == 0 and "adjustment" in o]
        if freq:
            best = max(freq, key=lambda o: o.get("confidence", 0.0))
            delta = float(best.get("adjustment", 0.0))
            clamped = max(
                self.MIN_HZ,
                min(self.MAX_HZ, self._frequency_controller.current_beat_hz + delta),
            )
            target = round(clamped, 3)
            return f"adjust_frequency:{target}", delta, target
        return "no_action", None, current

    def _interpret_outcomes(self, outcomes: list[dict[str, Any]]) -> str:
        with self._lock:
            action, delta, _target = self._plan_outcomes_unlocked(outcomes)
            if delta is not None:
                self._apply_frequency_delta_unlocked(delta)
            return action
