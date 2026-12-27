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
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fluctara.biometrics.processing import (
    LEGACY_EEG_SAMPLE_RATE_HZ,
    band_power_window,
    declared_eeg_rate,
)
from fluctara.closedloop import combination as combo
from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.closedloop.state_metrics import (
    RULE_METRICS,
    arousal_from_heart_rate,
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
    SensorProjectorBridge,
    SensorProjectorRefusalError,
)
from fluctara.protocols.breath_pacer import extend_rr_window, valid_rr_chunk, window_coherence

if TYPE_CHECKING:
    from collections.abc import Callable

    from fluctara.closedloop.state_mirror import (
        ClosedLoopBarrier,
        ClosedLoopStateMirror,
        MirrorPublishResult,
    )
    from fluctara.scpn.bridge import CompiledKuramotoBridge


@dataclass
class AdaptationEvent:
    """Closed-loop adaptation event stored for session history.

    Attributes
    ----------
    timestamp : float
        Unix timestamp for the emitted adaptation event.
    evs_score : float | None
        Latest EVS score if EEG processing emitted one.
    metrics : dict[str, float | None]
        The state estimates the rules read (``stress``, ``coherence``, ``focus``,
        ``arousal``), each 0–1 or ``None`` when its inputs were unavailable.
    outcomes : list[dict[str, Any]]
        Rule-engine outcomes returned by the configured closed-loop engine.
    action : str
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
    #: Session-clock time (s) of the stream's first sample since it was (re)anchored.
    anchor_s: float = 0.0
    #: Samples per channel received since the anchor; with the rate, the stream's data clock.
    samples: int = 0
    #: Timing uncertainty of the anchor (s): the duration of the packet it was anchored on.
    uncertainty_s: float = 0.0
    channel_ids: tuple[str, ...] = ()
    #: Each channel's electrode label: the frame's ``body_site`` when the hardware fixes it, else
    #: a 10-10 label the channel name carries (EDF and LSL labels), else ``None``.
    channel_sites: tuple[str | None, ...] = ()
    #: Whether the stream's frames are simulated (a replay never commands, so it keeps a
    #: pure data-time tick).
    simulated: bool = False
    source_kind: str | None = None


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


def _channel_site(channel: Any, channel_id: str) -> str | None:
    """Return a channel's electrode label from its ``body_site`` or its name, else ``None``."""
    if isinstance(channel, dict):
        body_site = channel.get("body_site")
        if isinstance(body_site, dict):
            site = combo.electrode_label(str(body_site.get("site_id") or ""))
            if site is not None:
                return site
    return combo.electrode_label(channel_id)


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

    #: Names of sensor streams whose order of frames is followed. A further name is refused.
    MAX_STREAM_NAMES = 128

    #: Session (data) time between adaptation ticks, in seconds.
    EEG_TICK_S = combo.TICK_S

    #: Membership events kept in the status (joins, exclusions, rejoins, coalesced ticks).
    EEG_LOG_LENGTH = 50

    #: Minimum wall time (s) between evaluated ticks of a live session, so a burst of buffered
    #: data (for example after a reconnect) is evaluated once, not tick by tick.
    LIVE_TICK_WALL_S = 0.9

    #: Entrainment beat band the adapted frequency is clamped to (Hz).
    MIN_HZ = FrequencyController.MIN_BEAT_HZ
    MAX_HZ = FrequencyController.MAX_BEAT_HZ

    def __init__(
        self,
        base_frequency: float = 10.0,
        *,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        """Create an idle coordinator adapting outward from ``base_frequency``.

        Parameters
        ----------
        base_frequency : float
            The beat frequency, in hertz, a session starts from.
        monotonic : Callable[[], float] | None
            The wall clock (seconds) that paces live adaptation ticks; ``time.monotonic``
            unless a caller drives time itself.
        """
        self._monotonic: Callable[[], float] = monotonic or time.monotonic
        self._evs: Any = None
        self._bio: Any = None
        self._loop: Any = None
        self._entrainment: Any = None
        self._running = False
        self._start_time: float | None = None
        self._history: deque[dict[str, Any]] = deque(maxlen=self.MAX_HISTORY)
        self._frequency_controller = FrequencyController(base_beat_hz=base_frequency)
        self._lock = threading.Lock()
        self._acquisition = AcquisitionMonitor(max_streams=self.MAX_STREAM_NAMES)
        self._trust = ControlTrustGate()
        self._trust_events: list[dict[str, Any]] = []
        self._replay_command_refusals = 0
        # Per-stream EEG sliding windows (bounded LRU so concurrent streams never mix or clear).
        self._eeg_rings: OrderedDict[_EegStreamKey, _EegStreamRings] = OrderedDict()
        # The first EEG stream of a session is scored by the attached EVS scorer; every other
        # stream by its own scorer, so no EVS window ever holds two streams' samples.
        self._evs_primary: Any = _PRIMARY_UNSET
        self._evs_streams: OrderedDict[_EegStreamKey, Any] = OrderedDict()
        # One combined EEG estimate per adaptation tick: the session (data) clock, the last
        # evaluated tick on it and on the wall clock, each stream's membership, and the log.
        self._session_clock_s = 0.0
        self._last_tick_s: float | None = None
        self._last_eval_wall: float | None = None
        self._eeg_membership: dict[str, str] = {}
        self._eeg_rejoin: dict[str, int] = {}
        self._eeg_membership_log: deque[dict[str, Any]] = deque(maxlen=self.EEG_LOG_LENGTH)
        self._replay_streams: set[str] = set()
        self._last_combination: dict[str, Any] | None = None
        # Recent RR intervals, scored for spectral HRV coherence like the breath pacer.
        self._rr_window: deque[float] = deque()
        self._sensor_bus: SensorBusRouter | None = None
        self._artifact_pipeline: Any = None
        self._artifact_primary: Any = _PRIMARY_UNSET
        self._artifact_streams: OrderedDict[_EegStreamKey, tuple[float, Any]] = OrderedDict()
        self._last_artifact_report: dict[str, Any] | None = None
        self._state_mirror: ClosedLoopStateMirror | None = None
        self._mirror_account_id: str | None = None
        self._last_published_revision: int = 0
        self._mirror_generation: int = 0
        self._retired_generation = 0
        self._local_generation: int = 0
        self._last_acknowledged_generation: int | None = None
        self._last_acknowledged_target_hz: float | None = None

    def attach_state_mirror(
        self,
        mirror: ClosedLoopStateMirror | None,
        account_id: str | None,
    ) -> None:
        """Bind or detach a cross-worker mirror.

        Rebinding a used coordinator to a store retires local session data.
        Attach fresh engines after changing accounts. Detaching retains local history.
        """
        with self._lock:
            if self._state_mirror is mirror and self._mirror_account_id == account_id:
                return
            # A newly bound account must never inherit a prior local session,
            # even before its first start or when the new store has no row.
            if mirror is not None and self._local_generation:
                self._erase_unlocked()
            self._state_mirror = mirror
            self._mirror_account_id = account_id
            self._last_published_revision = 0
            self._mirror_generation = 0
            self._retired_generation = 0

    def _local_status_unlocked(self) -> dict[str, Any]:
        """Build the local status dictionary; caller holds ``self._lock``."""
        return {
            "running": self._running,
            "has_evs": self._evs is not None,
            "evs_streams": len(self._evs_streams)
            + (1 if self._evs is not None and self._evs_primary_active_unlocked() else 0),
            "evs_primary_retired": self._evs_primary is _PRIMARY_RETIRED,
            "eeg_session_s": round(self._session_clock_s, 3),
            "eeg_streams": dict(sorted(self._eeg_membership.items())),
            "eeg_membership_log": list(self._eeg_membership_log),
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

    def _reset_adaptation_unlocked(self) -> None:
        """Return to the configured baseline without retaining samples or command responses."""
        self._frequency_controller.reset()
        self._last_acknowledged_generation = None
        self._last_acknowledged_target_hz = None
        self._trust_events.clear()
        self._eeg_rings.clear()
        # Setting a new target clears scores but leaves the native sample
        # buffer intact. Only reset an engine already bound to a stream.
        if self._evs_primary is not _PRIMARY_UNSET:
            reset = getattr(self._evs, "reset", None)
            if callable(reset):
                reset()
            else:
                self._evs = None
        self._evs_streams.clear()
        self._evs_primary = _PRIMARY_UNSET
        self._reset_eeg_ticks_unlocked()
        self._rr_window.clear()
        self._replay_command_refusals = 0
        if self._sensor_bus is not None:
            self._sensor_bus.reset()
        self._clear_artifact_streams_unlocked()
        if self._artifact_pipeline is not None and not callable(self._artifact_pipeline):
            self._artifact_pipeline.reset()
        self._last_artifact_report = None

    def erase_local_state(self) -> None:
        """Forget the local loop even if a caller still holds a reference after withdrawal."""
        self._reset_erased_local()

    def _reset_erased_local(self) -> None:
        """Discard local data when no mirror record exists."""
        with self._lock:
            self._erase_unlocked()
            self._retired_generation = max(self._retired_generation, self._mirror_generation)
            self._last_published_revision = self._mirror_generation = 0

    def _erase_unlocked(self) -> None:
        """Drop data from a retired loop, keeping the configured base frequency."""
        self._running = False
        self._start_time = None
        self._local_generation += 1
        self._history.clear()
        self._reset_adaptation_unlocked()
        # Engine instances can hold physiological windows and learned baselines.
        self._evs = self._bio = self._loop = self._entrainment = None
        self._acquisition = AcquisitionMonitor(max_streams=self.MAX_STREAM_NAMES)

    def _reconcile_mirror_barrier(self, barrier: ClosedLoopBarrier | MirrorPublishResult) -> None:
        """Retire local data on withdrawal, even if another worker has already restarted."""
        if barrier.revision == 0:
            self._reset_erased_local()
            return
        with self._lock:
            previous = self._mirror_generation
            # Re-reading a tombstone must not erase a fresh configuration.
            if barrier.withdrawn and barrier.revision == self._last_published_revision:
                return
            # A single stop retains its history. Two or more unseen transitions
            # can hide a withdrawal followed by a start, so discard local data.
            if barrier.withdrawn or (previous > 0 and barrier.command_generation > previous + 1):
                self._erase_unlocked()
            elif not barrier.running or barrier.command_generation != previous:
                self._running = False
                self._start_time = None
            self._last_published_revision = barrier.revision
            self._mirror_generation = barrier.command_generation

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
            self._reconcile_mirror_barrier(outcome)
            return False
        with self._lock:
            if (
                self._last_published_revision == expected_rev
                and self._mirror_generation == expected_gen
            ):
                self._last_published_revision = outcome.revision
                self._mirror_generation = outcome.command_generation
        return True

    def _sync_mirror(self) -> None:
        """Honour a cross-worker stop, newer generation, or biometric erasure."""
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
            self._reconcile_mirror_barrier(barrier)
            return
        if (
            snap is None
            or not snap.running
            or (expected_gen > 0 and barrier.command_generation != expected_gen)
        ):
            self._reconcile_mirror_barrier(barrier)

    def _clear_artifact_streams_unlocked(self) -> None:
        """Drop cached per-stream artefact pipelines; caller holds ``self._lock``."""
        self._artifact_primary = _PRIMARY_UNSET
        self._artifact_streams.clear()

    def attach_artifact_pipeline(self, pipeline: Any | None) -> None:
        """Attach or detach an online EEG artifact cleaning pipeline or rate factory.

        When attached (for example ``fluctara_engine.RustArtifactPipeline`` or a
        callable ``factory(sample_rate_hz) -> pipeline``), incoming EEG blocks (and
        optional synchronised ``imu_channels``) pass through adaptive mains notch
        filtering, IMU-referenced RLS/NLMS motion cancellation, Online ASR
        (``>= 8`` channels) or channel micro-veto fallback before EVS scoring and
        adaptation-rule evaluation. Each stream follows its own declared
        ``sample_rate`` via ``sibling(sample_rate_hz)`` or the attached factory,
        bounded by :attr:`MAX_EEG_RING_STREAMS`, so non-256 Hz and concurrent
        multi-rate streams are never filtered at a mismatched rate. Blocks flagged
        with ``block_vetoed`` hold rule emission so movement or ocular artefacts
        never trigger stimulation changes.

        Parameters
        ----------
        pipeline : Any | None
            An object implementing ``process_block(eeg_channels, imu_channels=None)``
            and ``reset()`` (and optionally ``sample_rate`` and
            ``sibling(sample_rate_hz)``), a callable ``(sample_rate_hz) -> pipeline``
            factory, or ``None`` to detach.
        """
        with self._lock:
            self._artifact_pipeline = pipeline
            self._clear_artifact_streams_unlocked()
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

    def attach_kuramoto(
        self,
        bridge: CompiledKuramotoBridge | None,
        *,
        bindings: tuple[tuple[str, int, ChannelProjectionConfig], ...] = (),
    ) -> None:
        """Apply a complete binding batch and switch the bridge under one coordinator lock.

        Parameters
        ----------
        bridge : CompiledKuramotoBridge | None
            Receiver for Tier-1 sensor observations, or None to detach it.
        bindings : tuple[tuple[str, int, ChannelProjectionConfig], ...]
            Ordered stream, channel and projection settings. Unmentioned channels retain
            their settings and live estimator histories.
        """
        if bindings:
            # Both projectors validate each key and configuration before insertion.
            # Exercise that same backend away from the live estimators first.
            staging = SensorProjectorBridge()
            for stream_id, index, config in bindings:
                staging.configure_channel(stream_id, index, config)
        with self._lock:
            bus = self._bus()
            for stream_id, index, config in bindings:
                bus.configure_channel(stream_id, index, config)
            bus.attach_kuramoto(bridge)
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
            if self._eeg_rings.pop(("stream", stream_id), None) is not None:
                self._log_eeg_unlocked(f"stream:{stream_id}", "excluded", "unplugged")
            self._eeg_membership.pop(f"stream:{stream_id}", None)
            self._eeg_rejoin.pop(f"stream:{stream_id}", None)
            self._evs_streams.pop(("stream", stream_id), None)
            if self._evs_primary == ("stream", stream_id):
                # The attached scorer's window belongs to the departed stream; no later
                # stream may continue it.
                self._evs_primary = _PRIMARY_RETIRED
            self._artifact_streams.pop(("stream", stream_id), None)
            if self._artifact_primary == ("stream", stream_id):
                # The attached pipeline's filter state belongs to the departed stream.
                self._artifact_primary = _PRIMARY_RETIRED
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

    def _evs_scorer_for_unlocked(self, attached: Any, device_data: dict[str, Any]) -> Any | None:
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
        """Attach fresh engines after reconciling any pending withdrawal."""
        self._sync_mirror()
        with self._lock:
            if evs is not None and evs is not self._evs:
                self._evs_primary = _PRIMARY_UNSET
                self._evs_streams.clear()
                self._evs = evs
            if bio is not None:
                self._bio = bio
            if loop_engine is not None:
                self._loop = loop_engine
            if entrainment is not None:
                self._entrainment = entrainment
            if base_frequency is not None:
                self._frequency_controller = FrequencyController(base_beat_hz=base_frequency)

    def remove_rules(self) -> None:
        """Take the rule engine away; a run that goes on is scored but no longer adapted."""
        with self._lock:
            self._loop = None

    def start(self) -> int:
        """Start the closed-loop session and reset frequency adaptation state.

        Returns
        -------
        int
            Command generation of the run, which :meth:`stop_run` takes.
        """
        with self._lock:
            mirror = self._state_mirror
            account = self._mirror_account_id
        if mirror is None or account is None:
            with self._lock:
                self._start_unlocked()
                return self._local_generation

        # A restart may be the first operation after a withdrawal. Read the
        # authoritative history and publish the new session under one guard.
        with mirror.side_effect_guard(account):
            snapshot, barrier = mirror.load_state(account)
            with self._lock:
                revision = self._last_published_revision
            if barrier is None and revision > 0:
                self._reset_erased_local()
            elif barrier is not None and barrier.revision != revision:
                self._reconcile_mirror_barrier(barrier)
            with self._lock:
                self._history.clear()
                if snapshot is not None:
                    self._history.extend(snapshot.history)
                self._start_unlocked()
                status = self._local_status_unlocked()
                history = list(self._history)
                floor = max(self._retired_generation, self._mirror_generation)
            started = mirror.start_session(account, status, history, generation_floor=floor)
            with self._lock:
                self._last_published_revision = started.revision
                self._mirror_generation = started.command_generation
            return started.command_generation

    def _start_unlocked(self) -> None:
        """Begin a deliberate session and re-establish trust under the coordinator lock."""
        self._running = True
        self._start_time = time.monotonic()
        self._local_generation += 1
        self._reset_adaptation_unlocked()
        self._sync_evs_target()
        self._trust.reset()

    def stop(self, *, sync_mirror: bool = True) -> None:
        """Stop the closed-loop session without clearing recorded events."""
        with self._lock:
            self._running = False
            self._start_time = None
            mirror = self._state_mirror
            account_id = self._mirror_account_id
        if sync_mirror and mirror is not None and account_id is not None:
            # Only the mirror may supply retained data. A restore can remove
            # this account while a worker still holds the pre-restore status.
            stopped = mirror.request_stop(account_id, None)
            self._reconcile_mirror_barrier(stopped)

    def stop_run(self, generation: int) -> bool:
        """Stop the run that :meth:`start` opened, unless another start or stop followed it.

        When the store of the workers cannot be written, the run has ended in this process
        and the error passes through, so the call can be repeated.

        Parameters
        ----------
        generation : int
            Command generation that :meth:`start` returned for the run.

        Returns
        -------
        bool
            Whether that run was still going and was stopped now.
        """
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            mirrored = mirror is not None and account_id is not None
            if generation != (self._mirror_generation if mirrored else self._local_generation):
                return False
            going = self._running
            self._running = False
            self._start_time = None
        if mirror is None or account_id is None:
            return going
        # Under the guard no other worker starts a run between the check and the stop.
        with mirror.side_effect_guard(account_id):
            _, stored = mirror.load_state(account_id)
            if stored is None or not stored.running or stored.command_generation != generation:
                return False
            self._reconcile_mirror_barrier(mirror.request_stop(account_id, None))
        return True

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
        self._sync_mirror()
        with self._lock:
            return self._last_acknowledged_generation

    @property
    def last_acknowledged_target_hz(self) -> float | None:
        """Return the latest client-acknowledged entrainment frequency, if any."""
        self._sync_mirror()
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
        expected_generation : int
            Lifecycle generation recorded when the adaptation event was committed.

        Returns
        -------
        bool
            Whether a stop, withdrawal or superseding generation still permits dispatch.
        int
            Authoritative command generation at the check.
        """
        return self._check_command(expected_generation, None)

    def record_command_ack(self, generation: int, target_hz: float) -> tuple[bool, int]:
        """Check and record an acknowledgement within the same withdrawal fence."""
        return self._check_command(generation, target_hz)

    def _check_command(self, expected_generation: int, target_hz: float | None) -> tuple[bool, int]:
        """Keep validation and the optional acknowledgement atomic with respect to erasure."""
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            if mirror is None or account_id is None:
                current = self._local_generation
                allowed = self._running and expected_generation in (0, current)
                if allowed and target_hz is not None:
                    self._last_acknowledged_generation = expected_generation
                    self._last_acknowledged_target_hz = target_hz
                return allowed, current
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
                self._reconcile_mirror_barrier(active_barrier)
                return False, active_barrier.command_generation
            if target_hz is not None:
                with self._lock:
                    self._last_acknowledged_generation = expected_generation
                    self._last_acknowledged_target_hz = target_hz
            return True, active_barrier.command_generation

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

        A frame that would be one stream too many (:data:`MAX_STREAM_NAMES` names, or the
        active streams of the projector) raises
        :class:`~fluctara.devices.sensor_projector.SensorProjectorRefusalError`, whose
        text is safe for callers. The streams that are known already go on.
        """
        self._sync_mirror()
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
                self._replay_streams.add(f"stream:{frame.stream_id}")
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

    def _resolve_artifact_pipeline(self, device_data: dict[str, Any]) -> Any | None:
        """Resolve or spawn the artefact pipeline for this packet's stream and sample rate.

        Returns ``None`` when no pipeline or factory is attached. Raises :class:`ValueError`
        when the packet declares an unusable rate, when the rate falls outside the
        pipeline's domain, when an ASR-calibrated pipeline cannot follow another stream
        or rate, or when a fixed-rate pipeline has no ``sibling(sample_rate_hz)`` builder.
        """
        key = eeg_stream_key(device_data)
        with self._lock:
            attached = self._artifact_pipeline
            if attached is None:
                return None
            usable, declared = declared_eeg_rate(device_data)
            if not usable:
                raise ValueError("unusable EEG sample_rate for artifact pipeline")
            if callable(attached):
                rate = float(LEGACY_EEG_SAMPLE_RATE_HZ) if declared is None else declared
                cached = self._artifact_streams.get(key)
                if cached is None or cached[0] != rate:
                    pipe = attached(rate)
                    self._artifact_streams[key] = (rate, pipe)
                else:
                    pipe = cached[1]
                self._artifact_streams.move_to_end(key)
                if len(self._artifact_streams) > self.MAX_EEG_RING_STREAMS:
                    self._artifact_streams.popitem(last=False)
                return pipe

            attached_rate = _known_number(getattr(attached, "sample_rate", None))
            if self._artifact_primary is _PRIMARY_UNSET:
                if declared is None or attached_rate is None or declared == attached_rate:
                    self._artifact_primary = key
                    return attached
            elif key == self._artifact_primary and self._artifact_primary is not _PRIMARY_RETIRED:
                if declared is None or attached_rate is None or declared == attached_rate:
                    return attached
                self._artifact_primary = _PRIMARY_RETIRED

            target_rate = attached_rate if declared is None else declared
            make = getattr(attached, "sibling", None)
            if target_rate is None or not callable(make):
                self._artifact_streams.pop(key, None)
                raise ValueError("attached artifact pipeline cannot follow stream sample_rate")
            cached = self._artifact_streams.get(key)
            if cached is None or cached[0] != target_rate:
                pipe = make(target_rate)
                self._artifact_streams[key] = (target_rate, pipe)
                if self._artifact_primary is _PRIMARY_UNSET:
                    self._artifact_primary = _PRIMARY_RETIRED
            else:
                pipe = cached[1]
            self._artifact_streams.move_to_end(key)
            if len(self._artifact_streams) > self.MAX_EEG_RING_STREAMS:
                self._artifact_streams.popitem(last=False)
            return pipe

    def clean_eeg_packet(self, device_data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Run an attached artefact pipeline on ``device_data['eeg_channels']``.

        Resolves a per-stream pipeline matching the packet's declared ``sample_rate``
        so non-256 Hz and multi-rate streams are conditioned at their actual sampling
        rate. Returns ``(effective_data, eeg_vetoed)``. Pipeline refusals such as
        ``NonFiniteInput``, unusable or out-of-domain sample rates, ASR calibration
        rate mismatches, or shape mismatches are caught fail-closed as a vetoed block
        (recorded in :attr:`last_artifact_report`) instead of raising out of real-time
        ingestion.
        """
        eeg = device_data.get("eeg_channels")
        if not eeg:
            return device_data, False
        imu = device_data.get("imu_channels")
        try:
            artifact_pipeline = self._resolve_artifact_pipeline(device_data)
            if artifact_pipeline is None:
                return device_data, False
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
        """Feed the current session only, serializing EVS packet writes with restart."""
        self._sync_mirror()
        with self._lock:
            if not self._running:
                return None
            generation = self._local_generation
            evs = self._evs
            bio = self._bio

        effective_data, eeg_vetoed = self.clean_eeg_packet(device_data)
        # Always ingest cardiac RR intervals even when an EEG block is vetoed.
        self._ingest_rr_intervals(bio, effective_data)
        if eeg_vetoed:
            return None

        snapshot = None
        eeg = effective_data.get("eeg_channels")
        with self._lock:
            if not self._running or generation != self._local_generation or evs is not self._evs:
                return None
            scorer = (
                self._evs_scorer_for_unlocked(evs, effective_data)
                if eeg and evs is not None
                else None
            )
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
        device_data : dict[str, Any]
            The packet the caller already fed; read here for EEG band powers only.
        snapshot : dict[str, Any] | None
            The EVS snapshot that feeding produced, or ``None`` when no window completed.

        Returns
        -------
        dict[str, Any] | None
            The adaptation event when a rule fired, otherwise ``None``.
        """
        self._sync_mirror()
        if self._hold_if_latched_off():
            return None
        with self._lock:
            if not self._running:
                return None
            generation = self._local_generation
            bio = self._bio
            loop = self._loop
            elapsed = time.monotonic() - self._start_time if self._start_time else 0.0

        evs_score = None
        if snapshot is not None:
            evs_score = snapshot.get("evs_score", snapshot.get("score"))
        eeg = device_data.get("eeg_channels")

        # Every packet's RR intervals and EEG samples are kept; the rules run once per tick.
        self._extend_rr(device_data.get("rr_intervals_ms", device_data.get("hr_rr_ms")))
        if bio is not None and eeg:
            usable, rate = declared_eeg_rate(device_data)
            stream_key = eeg_stream_key(device_data)
            if usable:
                self._ingest_eeg(eeg, rate, stream_key, device_data)
            else:
                # No window spans a packet that could not be read: samples on either side of
                # it never join one window, without clearing unrelated concurrent streams.
                with self._lock:
                    if self._eeg_rings.pop(stream_key, None) is not None:
                        self._log_eeg_unlocked(
                            _evs_stream_label(stream_key), "excluded", "rate_unusable"
                        )
        if not self._tick_due():
            return None

        combination = self._combine_eeg(bio) if bio is not None else None
        keys = {} if combination is None else combination.pop("_keys", {})
        with self._lock:
            self._last_combination = combination
        hrv = bio.analyze_hrv() if bio is not None else None
        focus = None if combination is None else combination.get("focus")
        metrics = self._rule_metrics(hrv, focus)
        if combination is not None and combination.get("contributors"):
            evs_score = self._combined_evs_score(combination, keys, evs_score)
        outcomes = []
        if loop is not None:
            # An unavailable estimate is NaN, which no threshold comparison passes.
            vector = [math.nan if metrics[name] is None else metrics[name] for name in RULE_METRICS]
            outcomes = loop.evaluate_rules(vector, elapsed)

        if not outcomes:
            return None

        with self._lock:
            # Two accounts can have equal mirror generations. Check the
            # worker's session before publishing and again before applying.
            if not self._running or generation != self._local_generation:
                return None
            action, pending_delta, projected_target = self._plan_outcomes_unlocked(outcomes)
            event = {
                "timestamp": time.time(),
                "evs_score": evs_score,
                "metrics": metrics,
                "outcomes": outcomes,
                "action": action,
            }
            if combination is not None:
                event["eeg_combination"] = combination
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            expected_rev = self._last_published_revision
            if mirror is None or account_id is None:
                if pending_delta is not None:
                    self._apply_frequency_delta_unlocked(pending_delta)
                self._history.append(deepcopy(event))
                return event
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
            self._reconcile_mirror_barrier(outcome)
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
                    self._reconcile_mirror_barrier(active_barrier)
                else:
                    self._reset_erased_local()
                return None
            if active_barrier.revision < outcome.revision:
                # A restore can remove the proposal without changing the
                # session generation. Retire it before accepting any reply.
                stopped = mirror.request_stop(account_id, None)
                self._reconcile_mirror_barrier(stopped)
                return None
            with self._lock:
                if not self._running or generation != self._local_generation:
                    return None
                if pending_delta is not None:
                    self._apply_frequency_delta_unlocked(pending_delta)
                event["command_generation"] = outcome.command_generation
                self._history.append(deepcopy(event))
                self._last_published_revision = outcome.revision
                self._mirror_generation = outcome.command_generation
            return event

    def _ingest_eeg(
        self,
        eeg: list[list[float]],
        rate: float | None,
        stream_key: _EegStreamKey,
        device_data: dict[str, Any],
    ) -> None:
        """Add a packet's EEG to its stream's per-channel rings and advance the data clocks.

        Live adapters deliver EEG in small chunks (an LSL inlet polled every 0.1 s at 256 Hz
        yields about 25 samples). Each stream keeps independent bounded rings, so concurrent
        streams at the same or different rates never interleave or clear each other; samples
        at one rate never share a window with samples at another (a new rate restarts the
        stream). A stream's data clock is its sample count over its rate, anchored so that the
        packet it starts with ends at the session clock; the session clock is the latest of
        them. A stream that
        still delivers but lags the session clock by more than :data:`combo.STALE_S` (drift
        or lost samples) is realigned: its rings restart at the session clock.
        """
        size = self.EEG_WINDOW if rate is None else band_power_window(rate)
        clock_rate = float(LEGACY_EEG_SAMPLE_RATE_HZ) if rate is None else rate
        n = max((len(channel) for channel in eeg), default=0)
        frame = device_data.get("frame")
        source = frame.get("source") if isinstance(frame, dict) else None
        simulated = isinstance(source, dict) and source.get("simulated") is True
        source_kind = source.get("source_kind") if isinstance(source, dict) else None
        channels = frame.get("channels") if isinstance(frame, dict) else None
        channel_ids = tuple(
            str(c.get("channel_id")) if isinstance(c, dict) and c.get("channel_id") else f"ch{i}"
            for i, c in enumerate(channels if isinstance(channels, list) else [None] * len(eeg))
        )[: len(eeg)] or tuple(f"ch{i}" for i in range(len(eeg)))
        channel_sites = tuple(
            _channel_site(c, channel_id)
            for c, channel_id in zip(
                channels if isinstance(channels, list) else [None] * len(channel_ids),
                channel_ids,
                strict=False,
            )
        )
        label = _evs_stream_label(stream_key)
        with self._lock:
            entry = self._eeg_rings.get(stream_key)
            restart_reason: str | None = None
            if entry is not None and entry.rate != rate:
                restart_reason = "rate_changed"
            elif entry is not None:
                lag = self._session_clock_s - (entry.anchor_s + entry.samples / clock_rate)
                if lag > combo.STALE_S:
                    restart_reason = "realigned"
            if entry is None or restart_reason is not None:
                entry = _EegStreamRings(
                    rate=rate,
                    rings=[],
                    # The packet arriving now ends now: its first sample sits one packet back.
                    anchor_s=max(0.0, self._session_clock_s - n / clock_rate),
                    uncertainty_s=n / clock_rate,
                    channel_ids=channel_ids,
                    simulated=simulated,
                    source_kind=source_kind if isinstance(source_kind, str) else None,
                )
                self._eeg_rings[stream_key] = entry
                if restart_reason is not None:
                    self._log_eeg_unlocked(label, "excluded", restart_reason)
                    self._eeg_membership[label] = f"excluded:{restart_reason}"
                    self._eeg_rejoin[label] = 0
            self._eeg_rings.move_to_end(stream_key)
            if len(self._eeg_rings) > self.MAX_EEG_RING_STREAMS:
                evicted, _ = self._eeg_rings.popitem(last=False)
                self._log_eeg_unlocked(_evs_stream_label(evicted), "excluded", "evicted")
                self._eeg_membership.pop(_evs_stream_label(evicted), None)
            while len(entry.rings) < len(eeg):
                entry.rings.append(deque(maxlen=size))
            for ring, samples in zip(entry.rings, eeg, strict=False):
                ring.extend(samples)
            entry.samples += n
            if len(channel_ids) >= len(entry.rings):
                entry.channel_ids = channel_ids[: len(entry.rings)]
                entry.channel_sites = channel_sites[: len(entry.rings)]
            self._session_clock_s = max(
                self._session_clock_s, entry.anchor_s + entry.samples / clock_rate
            )

    def eeg_combination(self) -> dict[str, Any] | None:
        """Return the latest tick's combined EEG estimate and its provenance, or ``None``.

        The same object an adaptation event carries as ``eeg_combination``: the rule, the
        denominator band, each contributing stream (channels, weight, window end, timing
        uncertainty and relative profile), the combined profile, the focus, and each
        excluded stream with its reason.
        """
        with self._lock:
            return None if self._last_combination is None else dict(self._last_combination)

    def _extend_rr(self, rr_ms: Any) -> None:
        """Add a packet's valid RR intervals to the coherence window."""
        if isinstance(rr_ms, list):
            chunk = valid_rr_chunk(rr_ms) if rr_ms else None
        else:
            chunk = valid_rr_chunk([rr_ms]) if rr_ms is not None else None
        if chunk:
            with self._lock:
                extend_rr_window(self._rr_window, chunk)

    def _reset_eeg_ticks_unlocked(self) -> None:
        """Forget the session clock, ticks, memberships and log; caller holds the lock."""
        self._session_clock_s = 0.0
        self._last_tick_s = None
        self._last_eval_wall = None
        self._eeg_membership.clear()
        self._eeg_rejoin.clear()
        self._eeg_membership_log.clear()
        self._replay_streams.clear()
        self._last_combination = None

    def _log_eeg_unlocked(self, stream: str, event: str, reason: str | None = None) -> None:
        """Record one membership event on the session clock; caller holds the lock."""
        entry: dict[str, Any] = {"session_s": round(self._session_clock_s, 3), "stream": stream}
        entry["event"] = event
        if reason is not None:
            entry["reason"] = reason
        self._eeg_membership_log.append(entry)

    def _tick_due(self) -> bool:
        """Say whether this packet completes an adaptation tick, and record the tick if so.

        Without an EEG stream the rules run on every packet, as cardiac input always did.
        With EEG, a tick falls every :data:`combo.TICK_S` of the session (data) clock, so the
        number of evaluations never grows with the number of headsets. A live session also
        needs :attr:`LIVE_TICK_WALL_S` of wall time since the last evaluated tick: a burst of
        buffered data is evaluated once on its latest windows, and the ticks it skipped are
        logged as ``eeg_ticks_coalesced``. A replay keeps the pure data-time tick.
        """
        with self._lock:
            if not self._eeg_rings:
                return True
            clock = self._session_clock_s
            boundary = self.EEG_TICK_S if self._last_tick_s is None else self._last_tick_s
            if self._last_tick_s is not None:
                boundary += self.EEG_TICK_S
            if clock < boundary:
                return False
            live = any(not entry.simulated for entry in self._eeg_rings.values())
            wall = self._monotonic()
            if (
                live
                and self._last_eval_wall is not None
                and wall - self._last_eval_wall < self.LIVE_TICK_WALL_S
            ):
                return False
            grid = math.floor(clock / self.EEG_TICK_S) * self.EEG_TICK_S
            skipped = round((grid - boundary) / self.EEG_TICK_S)
            if skipped > 0:
                entry: dict[str, Any] = {
                    "session_s": round(clock, 3),
                    "event": "eeg_ticks_coalesced",
                    "skipped": skipped,
                }
                self._eeg_membership_log.append(entry)
            self._last_tick_s = grid
            self._last_eval_wall = wall
            return True

    def _combine_eeg(self, bio: Any) -> dict[str, Any] | None:
        """Combine every stream's latest full window into one relative band estimate.

        Returns the provenance of the tick (rule, contributors with their channels, weights,
        windows and profiles, the combined profile, focus, and excluded streams with their
        reasons), or ``None`` when the session has no EEG stream. Membership changes are
        logged; an excluded stream needs :data:`combo.REJOIN_WINDOWS` good ticks to rejoin.
        """
        with self._lock:
            if not self._eeg_rings:
                return None
            clock = self._session_clock_s
            labelled = any(key is not None for key in self._eeg_rings)
            windows: list[combo.StreamWindows] = []
            reasons: dict[str, str] = {}
            keys: dict[str, _EegStreamKey] = {}
            for key, entry in self._eeg_rings.items():
                label = _evs_stream_label(key)
                keys[label] = key
                if key is None and labelled:
                    reasons[label] = "stream_unidentified"
                    continue
                size = self.EEG_WINDOW if entry.rate is None else band_power_window(entry.rate)
                # A channel that has not filled its window yet (or never will) is passed over.
                full = [i for i, ring in enumerate(entry.rings) if len(ring) == size]
                if not full:
                    reasons[label] = "filling"
                    continue
                rate = float(LEGACY_EEG_SAMPLE_RATE_HZ) if entry.rate is None else entry.rate
                ids = entry.channel_ids or tuple(f"ch{i}" for i in range(len(entry.rings)))
                ids = ids + tuple(f"ch{i}" for i in range(len(ids), len(entry.rings)))
                windows.append(
                    combo.StreamWindows(
                        stream=label,
                        source_kind=entry.source_kind,
                        rate_hz=rate,
                        channel_ids=tuple(ids[i] for i in full),
                        windows=tuple(tuple(entry.rings[i]) for i in full),
                        channel_sites=tuple(
                            entry.channel_sites[i] if i < len(entry.channel_sites) else None
                            for i in full
                        ),
                        window_end_s=entry.anchor_s + entry.samples / rate,
                        uncertainty_s=entry.uncertainty_s,
                    )
                )
            replay = sorted(self._replay_streams)
        newest = max((w.window_end_s for w in windows), default=clock)
        profiles: dict[str, combo.StreamProfile] = {}
        for w in windows:
            # Alignment only matters between streams: a lone stream defines the clock.
            reason = combo.timing_exclusion(w, clock, newest) if len(windows) > 1 else None
            if reason is None:
                profile = combo.stream_profile(bio, w)
                if profile is not None:
                    profiles[w.stream] = profile
                    continue
                reason = "quality_no_usable_channels"
            reasons[w.stream] = reason
        with self._lock:
            contributing = self._update_membership_unlocked(profiles, reasons)
        chosen = [profiles[label] for label in contributing]
        by_label = {w.stream: w for w in windows}
        result: dict[str, Any] = {
            "session_s": round(clock, 3),
            "rule": combo.RULE_ID,
            "denominator_hz": list(combo.DENOMINATOR_HZ),
            "contributors": [],
            "combined": None,
            "focus": None,
            "excluded": [
                {"stream": label, "reason": reason} for label, reason in sorted(reasons.items())
            ]
            + [{"stream": label, "reason": REPLAY_NOT_COMMANDABLE} for label in replay],
        }
        if not chosen:
            with self._lock:
                self._log_eeg_unlocked("*", "eeg_combination_unavailable")
            return result
        combined, weights = combo.pool(chosen)
        result["combined"] = {band: round(value, 6) for band, value in combined.items()}
        # Telemetry only: no rule reads the regions.
        result["regions"] = combo.pool_regions(chosen)
        result["focus"] = combo.focus_from_relative(combined["alpha"], combined["theta"])
        result["contributors"] = [
            {
                "stream": profile.stream,
                "source_kind": by_label[profile.stream].source_kind,
                "rate_hz": profile.rate_hz,
                "channels": list(profile.usable_channels[:64]),
                "sites": list(profile.usable_sites[:64]),
                "n_channels": profile.n_usable,
                "weight": round(weights[profile.stream], 6),
                "window_end_s": round(by_label[profile.stream].window_end_s, 3),
                "uncertainty_s": round(by_label[profile.stream].uncertainty_s, 4),
                "profile": {band: round(v, 6) for band, v in profile.mean().items()},
            }
            for profile in chosen
        ]
        result["_keys"] = {profile.stream: keys[profile.stream] for profile in chosen}
        return result

    def _update_membership_unlocked(
        self, profiles: dict[str, combo.StreamProfile], reasons: dict[str, str]
    ) -> list[str]:
        """Apply this tick's verdicts with rejoin hysteresis; return the contributing streams."""
        contributing: list[str] = []
        for label in sorted({*profiles, *reasons}):
            previous = self._eeg_membership.get(label)
            reason = reasons.get(label)
            if reason is None:
                if previous is None:
                    self._eeg_membership[label] = "joined"
                    self._log_eeg_unlocked(label, "joined")
                elif previous != "joined":
                    count = self._eeg_rejoin.get(label, 0) + 1
                    if count >= combo.REJOIN_WINDOWS:
                        self._eeg_membership[label] = "joined"
                        self._eeg_rejoin.pop(label, None)
                        self._log_eeg_unlocked(label, "rejoined")
                    else:
                        self._eeg_rejoin[label] = count
                        continue
                contributing.append(label)
                continue
            if reason == "filling" and (previous is None or previous.startswith("excluded:")):
                # A new stream, or one restarted after an exclusion, refilling its window.
                continue
            if previous != f"excluded:{reason}":
                self._eeg_membership[label] = f"excluded:{reason}"
                self._eeg_rejoin[label] = 0
                self._log_eeg_unlocked(label, "excluded", reason)
        return contributing

    def _combined_evs_score(
        self, combination: dict[str, Any], keys: dict[str, _EegStreamKey], fallback: Any
    ) -> Any:
        """Return the contributors' latest EVS scores weighted by channel share, or ``fallback``."""
        total = 0.0
        weight_sum = 0.0
        for contributor in combination["contributors"]:
            key = keys.get(contributor["stream"])
            with self._lock:
                if self._evs is not None and key == self._evs_primary:
                    scorer = self._evs if self._evs_primary_active_unlocked() else None
                else:
                    scorer = self._evs_streams.get(key)
            latest = getattr(scorer, "latest_snapshot", None)
            snapshot = latest() if callable(latest) else None
            score = None
            if isinstance(snapshot, dict):
                score = _known_number(snapshot.get("evs_score", snapshot.get("score")))
            if score is not None:
                total += contributor["weight"] * score
                weight_sum += contributor["weight"]
        return fallback if weight_sum == 0.0 else total / weight_sum

    def _judge_frame(self, frame: SignalFrame) -> tuple[bool, TrustDecision]:
        """Judge one canonical frame and record the decision as a trust receipt.

        The latched refusal protects the commands of a session until a person starts the
        next one. Without a session there is no command to protect, so a refusal ends with
        its frame: a sensor that was paired again is shown from its next contiguous frame.
        """
        with self._lock:
            if not self._running:
                self._trust.reset()
        try:
            observation = self._acquisition.observe(
                frame,
                stream_key=frame.stream_id,
                arrival_ns=time.monotonic_ns(),
                arrival_epoch_id="host.monotonic",
                retention_policy_ref=None,
            )
        except ValueError as exc:
            # A valid frame names its stream within the bounds, so the names are used up.
            raise SensorProjectorRefusalError(
                f"sensor stream name capacity ({self.MAX_STREAM_NAMES}) exhausted"
            ) from exc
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
            self._reconcile_mirror_barrier(barrier)
            with self._lock:
                return self._local_status_unlocked()
        if not snap.running:
            self._reconcile_mirror_barrier(barrier)
        return dict(snap.status)

    def history(self, n: int = 20) -> list[dict[str, Any]]:
        """Return independent copies of the latest events, or none for a nonpositive count."""
        if n <= 0:
            return []
        with self._lock:
            mirror = self._state_mirror
            account_id = self._mirror_account_id
            last_rev = self._last_published_revision
        if mirror is not None and account_id is not None:
            snap, barrier = mirror.load_state(account_id)
            if barrier is None:
                if last_rev > 0:
                    self._reset_erased_local()
                    return []
            elif barrier.withdrawn or snap is None:
                self._reconcile_mirror_barrier(barrier)
                return []
            else:
                return snap.history[-min(n, self.MAX_HISTORY) :]
        with self._lock:
            retained = list(self._history)[-n:]
        return deepcopy(retained)

    def _rule_metrics(
        self, hrv: dict[str, Any] | None, focus: float | None
    ) -> dict[str, float | None]:
        """Return the state estimates the adaptation rules read, in their units (0–1).

        The default rules index their input as stress, coherence, focus and arousal
        (:data:`RULE_METRICS`). Stress comes from RMSSD and arousal from mean heart
        rate, and coherence is the spectral HRV coherence of the RR intervals received
        in the last 64 s. An estimate whose inputs are missing, or a coherence window
        still under 25 s, is ``None``.

        Parameters
        ----------
        hrv : dict[str, Any] | None
            The biometrics analyzer's HRV metrics, or ``None`` before it has enough beats.
        focus : float | None
            The tick's combined focus (relative powers pooled over every contributing
            channel), or ``None`` when no EEG channel contributed.

        Returns
        -------
        dict[str, float | None]
            Named rule inputs, with unavailable values represented by ``None``.
        """

        def finite(value: Any) -> float | None:
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None
            return float(value) if math.isfinite(value) else None

        rmssd = finite(hrv.get("rmssd_ms")) if hrv else None
        heart_rate = finite(hrv.get("mean_hr_bpm")) if hrv else None
        with self._lock:
            coherence = window_coherence(self._rr_window)
        return {
            "stress": None if rmssd is None else stress_from_rmssd(rmssd),
            "coherence": coherence,
            "focus": focus,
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
