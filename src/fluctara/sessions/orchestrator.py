# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""State machine that orchestrates an end-to-end entrainment session.

Lifecycle: IDLE → BASELINE → ADAPTING → ENTRAINING → COOLDOWN → COMPLETE

Every session states where its signal comes from. Each sample the orchestrator scores arrives
in a call to :meth:`SessionOrchestrator.tick`, so ``signal_source`` is always
``client_supplied``: connecting a device registers it and refuses one this server cannot
reach, but nothing here reads samples from it. ``device_integration`` names the catalogue
status of the device that was connected, so a caller can tell a synthetic source from a
qualified one without the session claiming to have read it.
"""

from __future__ import annotations

import contextlib
import json
import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from copy import deepcopy
from itertools import batched, islice
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from fluctara.biometrics.processing import LEGACY_EEG_SAMPLE_RATE_HZ, declared_eeg_rate
from fluctara.closedloop.coordinator import ClosedLoopCoordinator, eeg_stream_key
from fluctara.db.field_seal import PHISealError
from fluctara.logging import get_logger
from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest

logger = get_logger(__name__)

#: Every sample the orchestrator scores arrives from the caller, never from a device it reads.
CLIENT_SUPPLIED = "client_supplied"

GOAL_PROTOCOL_MAP = {
    SessionGoal.FOCUS: "deep_focus",
    SessionGoal.RELAX: "instant_calm",
    SessionGoal.SLEEP: "deep_sleep",
    SessionGoal.MEDITATE: "zen_meditation",
    SessionGoal.CUSTOM: "instant_calm",
}

#: Beat frequency a session starts from when its protocol names none (the closed-loop
#: coordinator's own default base frequency).
DEFAULT_START_HZ = 10.0


SESSION_START_UNAVAILABLE = "The session could not start right now. Please try again later."
"""Caller text when starting fails for a reason only the operator can fix (logged, not returned)."""

# A tick may carry glucose. Values outside this range, and non-finite numbers, never
# reach the report builder: a float near 1e200 or a huge integer overflows the summary.
GLUCOSE_MG_DL_MIN = 20.0
GLUCOSE_MG_DL_MAX = 600.0
CGM_READING_REFUSED = "cgm_readings value_mg_dl must be a finite number from 20 to 600 mg/dL"


class CgmReadingRejected(ValueError):
    """A client glucose reading is not a finite value in the admitted range."""

    def __init__(self) -> None:
        """Carry the fixed refusal message, never the rejected value."""
        super().__init__(CGM_READING_REFUSED)


def refuse_unusable_cgm_readings(device_data: dict[str, Any]) -> None:
    """Refuse a tick whose glucose readings cannot be summarised safely.

    Parameters
    ----------
    device_data : dict[str, Any]
        Glucose measurements reported by the device.

    Raises
    ------
    CgmReadingRejected
        Any reading is missing, not a finite number, or outside 20 to 600 mg/dL.
    """
    readings = device_data.get("cgm_readings")
    if readings is None:
        return
    if not isinstance(readings, list):
        raise CgmReadingRejected
    for reading in readings:
        if not isinstance(reading, dict) or "value_mg_dl" not in reading:
            raise CgmReadingRejected
        value = reading["value_mg_dl"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise CgmReadingRejected
        try:
            numeric = float(value)
        except OverflowError as exc:
            raise CgmReadingRejected from exc
        if not math.isfinite(numeric) or not GLUCOSE_MG_DL_MIN <= numeric <= GLUCOSE_MG_DL_MAX:
            raise CgmReadingRejected


class SessionStateConflict(RuntimeError):
    """A busy or retired orchestrator refused a start. The message is safe for callers."""


class SessionSafetyUnavailable(RuntimeError):
    """EVS, biometrics, or the coordinator did not initialise, so no session may start."""

    def __init__(self, subsystems: tuple[str, ...]) -> None:
        """Name the ``subsystems`` that failed to initialise."""
        self.subsystems = subsystems
        names = ", ".join(subsystems)
        super().__init__(f"safety-critical session subsystem unavailable: {names}")


_SCALAR_TYPES = (str, int, float, bool, type(None))


def _copy_event(event: dict[str, Any]) -> dict[str, Any]:
    """Keep scalar metadata and detach each nested reading from its producer."""
    snapshot = event.copy()
    for key, value in event.items():
        if type(value) not in _SCALAR_TYPES:
            snapshot[key] = deepcopy(value)
    return snapshot


def _stop_run(opened: tuple[ClosedLoopCoordinator, int] | None) -> None:
    """Stop a coordinator run by its command generation; without a run do nothing."""
    if opened is not None:
        coordinator, generation = opened
        coordinator.stop_run(generation)


class SessionOrchestrator:
    """Drives one session through baseline, entrainment and cooldown with injected subsystems."""

    MAX_TELEMETRY = 2000

    def __init__(self, account_id: str | None = None) -> None:
        """Start idle with no subsystems configured, owned by ``account_id``.

        The account is the one whose session this orchestrator runs; subsystems that keep
        per-account records are asked about that account and no other. Without one, those
        lookups are skipped rather than answered for someone else.
        """
        self._account_id = account_id
        self._state = SessionState.IDLE
        self._session_id: str | None = None
        self._config: StartSessionRequest | None = None
        self._start_time: float | None = None
        self._baseline_start: float | None = None
        self._entraining_start: float | None = None
        self._cooldown_start: float | None = None
        self._protocol_id: str | None = None
        self._spaceweather_at_start: dict[str, Any] | None = None
        self._telemetry: deque[dict[str, Any]] = deque(maxlen=self.MAX_TELEMETRY)
        self._adaptation_count = 0
        self._evs_scores: list[float] = []
        self._baseline_powers: dict[str, Any] | None = None
        # The sample rate the session's EVS is locked to (the first EEG reading's), and how
        # many readings at another or an unusable rate were therefore not scored.
        self._evs_rate: float | None = None
        self._evs_rate_mismatch = 0
        # The EEG stream the session's EVS is locked to (the first reading's, set with the
        # rate), and how many readings from another stream were therefore not scored.
        self._evs_stream: tuple[str, str] | None = None
        self._evs_stream_mismatch = 0
        self._lock = threading.Lock()
        self._activation_lock = threading.Lock()
        self._retired = False
        self._starting = False

        self._evs = None
        self._bio = None
        self._entrainment = None
        self._coordinator: ClosedLoopCoordinator | None = None
        # The coordinator belongs to the account and other surfaces start it too, so the
        # session remembers which of its runs it opened.
        self._loop_run: tuple[ClosedLoopCoordinator, int] | None = None
        self._recommender = None
        self._device_manager = None
        self._session_store = None
        self._outcome_tracker = None
        self._device_id: str | None = None
        self._signal_source: str | None = None
        self._device_integration: str | None = None
        self._lazarus = None
        self._vibrana = None
        self._atlas = None
        self._temporal = None
        self._voiceai = None
        self._spaceweather = None
        self._cgm = None
        self._safety_unavailable: tuple[str, ...] = ()
        self._optional_unavailable: tuple[str, ...] = ()

    @property
    def state(self) -> SessionState:
        """Return the current session state."""
        return self._state

    @property
    def session_id(self) -> str | None:
        """Return the active session's identifier, or ``None`` when idle."""
        return self._session_id

    @property
    def coordinator(self) -> ClosedLoopCoordinator | None:
        """Return the loop coordinator that this session drives, or ``None`` without one."""
        return self._coordinator

    def configure(self, **kwargs: Any) -> None:
        """Inject subsystem references.

        The available keys are evs, bio, entrainment, coordinator, recommender,
        device_manager, session_store, outcome_tracker, lazarus, vibrana, atlas,
        temporal, voiceai, spaceweather and cgm. The spaceweather provider may
        supply live conditions or a recording.
        """
        with self._lock:
            for key in (
                "evs",
                "bio",
                "entrainment",
                "coordinator",
                "recommender",
                "device_manager",
                "session_store",
                "outcome_tracker",
                "lazarus",
                "vibrana",
                "atlas",
                "temporal",
                "voiceai",
                "spaceweather",
                "cgm",
            ):
                if key in kwargs:
                    setattr(self, f"_{key}", kwargs[key])

    def note_init_failures(self, *, safety: tuple[str, ...], optional: tuple[str, ...]) -> None:
        """Remember wiring failures without starting a session.

        Safety names make :meth:`start` refuse. Optional names are reported by
        :meth:`status` and the session still runs without those components.
        """
        with self._lock:
            self._safety_unavailable = safety
            self._optional_unavailable = optional

    def start(self, config: StartSessionRequest) -> dict[str, Any]:
        """Start a session from idle.

        Parameters
        ----------
        config : StartSessionRequest
            Configuration for this run.

        Returns
        -------
        dict[str, Any]
            State of the newly started session.

        Raises
        ------
        SessionSafetyUnavailable
            If EVS, biometrics, or the closed-loop coordinator failed to initialise.
            The orchestrator stays idle.
        SessionStateConflict
            A session is starting or running, or the registry has retired this instance.

        Notes
        -----
        An error of the device connection passes through unchanged, for example
        ``DeviceNotIntegratedError`` when the device manager cannot connect the device.
        The orchestrator is then idle with no session.
        """
        with self._lock:
            if self._safety_unavailable:
                raise SessionSafetyUnavailable(self._safety_unavailable)
            if self._starting:
                raise SessionStateConflict("Session start already in progress")
            self._starting = True
        try:
            return self._start_session(config)
        finally:
            with self._lock:
                self._starting = False

    def _start_session(self, config: StartSessionRequest) -> dict[str, Any]:
        """Keep the start reservation while the state is still idle during device setup."""
        device_integration = self._device_integration_for(config.device_type)
        with self._lock:
            self._require_current()
            if self._state != SessionState.IDLE:
                raise SessionStateConflict(f"Cannot start from state {self._state.value}")
            self._session_id = uuid.uuid4().hex[:16]
            self._config = config
            self._start_time = time.monotonic()
            self._telemetry.clear()
            self._adaptation_count = 0
            self._evs_scores = []
            self._baseline_powers = None
            self._evs_rate = None
            self._evs_rate_mismatch = 0
            self._evs_stream = None
            self._evs_stream_mismatch = 0
            self._protocol_id = None
            self._signal_source = CLIENT_SUPPLIED
            self._device_integration = device_integration

        # Read once here: a live feed may fetch over the network, which must not stall ticks.
        conditions = self._spaceweather_conditions()
        # A withdrawal can complete during the network read. Only device activation
        # and retirement need to wait for each other.
        with self._activation_lock:
            with self._lock:
                self._require_current()
                self._spaceweather_at_start = conditions

            try:
                self._connect_device(config.device_type)
            except Exception:
                with self._lock:
                    self._session_id = None
                    self._config = None
                    self._start_time = None
                    self._signal_source = None
                    self._device_integration = None
                raise
            self._begin_baseline()

            with self._lock:
                self._require_current()
                return {
                    "session_id": self._session_id,
                    "state": self._state.value,
                    "signal_source": self._signal_source,
                    "device_integration": self._device_integration,
                }

    def _require_current(self) -> None:
        """Reject a stale reference while the caller holds the state lock."""
        if self._retired:
            raise SessionStateConflict("Session no longer available")

    def retire(self) -> None:
        """Prevent further starts and release devices even if a connection is in flight."""
        with self._lock:
            self._retired = True
        with self._activation_lock:
            self.end_without_record()

    def abort(self) -> dict[str, Any]:
        """Stop the active session and return its summary, or report idle.

        The closed-loop run that the session started ends first, so it is over even when
        the summary cannot be stored. A run that another surface started later goes on.
        """
        self._stop_loop_run()
        with self._lock:
            if self._state == SessionState.IDLE:
                return {"state": "idle"}
            summary = self._finalize(aborted=True)
        self._cleanup()
        return summary

    def _stop_loop_run(self) -> None:
        """Stop the coordinator run that this session opened, if it still goes, and no other."""
        with self._lock:
            opened = self._loop_run
        _stop_run(opened)

    def end_without_record(self) -> None:
        """End any running session without summarising or recording it.

        Disconnects the session's device, stops the closed-loop run it started, resets the EVS
        engine, empties the telemetry and EVS scores and returns to idle. Unlike :meth:`abort`,
        nothing is written to the session store or the outcome tracker, which is what a
        withdrawn biometric choice requires.
        """
        self._cleanup(discard=True)

    def tick(self, device_data: dict[str, Any]) -> dict[str, Any] | None:
        """Advance the session state when device data arrives.

        A glucose reading that is not a finite value from 20 to 600 mg/dL raises
        :class:`CgmReadingRejected` before any sample is scored. The readings of a client are
        measured before, with :func:`~fluctara.closedloop.raw_packet.refuse_unusable_packet`.
        """
        with self._lock:
            session_id, state = self._session_id, self._state
        refuse_unusable_cgm_readings(device_data)
        event = self._advance(session_id, state, device_data)
        if event is None or event["state"] == SessionState.COMPLETE.value:
            return event

        # A producer may still be supplying samples when its session ends.
        # Publish the event and its statistics together, only to the original run.
        saved = _copy_event(event)
        with self._lock:
            if self._session_id != session_id or self._state != saved["state"]:
                return None
            self._telemetry.append(saved)
            if saved.get("evs_score") is not None:
                self._evs_scores.append(saved["evs_score"])
            if "adaptation" in saved:
                self._adaptation_count += 1
        return event

    def _advance(
        self, session_id: str | None, state: SessionState, device_data: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Process the packet in the phase in which it arrived."""
        if state == SessionState.BASELINE:
            return self._tick_baseline(device_data, session_id)
        if state == SessionState.ADAPTING:
            return self._tick_adapting(device_data, session_id)
        if state == SessionState.ENTRAINING:
            return self._tick_entraining(device_data, session_id)
        if state == SessionState.COOLDOWN:
            return self._tick_cooldown(session_id)
        return None

    def status(self) -> dict[str, Any]:
        """Return the session's state, protocol, elapsed time and EVS statistics."""
        with self._lock:
            elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
            return {
                "session_id": self._session_id,
                "state": self._state.value,
                "signal_source": self._signal_source,
                "device_integration": self._device_integration,
                "protocol_id": self._protocol_id,
                "elapsed_s": round(elapsed, 1),
                "adaptation_count": self._adaptation_count,
                "telemetry_count": len(self._telemetry),
                "evs_avg": self._evs_avg(),
                "evs_peak": self._evs_peak(),
                "unavailable_subsystems": list(self._optional_unavailable),
                "evs_sample_rate": self._evs_rate,
                "evs_rate_mismatch": self._evs_rate_mismatch,
                "evs_stream_mismatch": self._evs_stream_mismatch,
            }

    def telemetry(self, n: int = 50) -> list[dict[str, Any]]:
        """Return independent copies of the last ``n`` events in chronological order."""
        with self._lock:
            size = len(self._telemetry)
            start = slice(-n, None).indices(size)[0]
            newest = list(islice(reversed(self._telemetry), size - start))
        return [_copy_event(event) for event in reversed(newest)]

    # -- State handlers --

    def _device_integration_for(self, device_type: str) -> str | None:
        """Return the catalogue integration status of the device to connect, if any."""
        if self._device_manager is None:
            return None
        from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType

        return DEVICE_CATALOG[DeviceType(device_type)].integration.value

    def _connect_device(self, device_type: str) -> None:
        """Remember the connection to release when this session ends."""
        if self._device_manager is None:
            return
        from fluctara.devices.catalog import DeviceType

        result = self._device_manager.connect(device_type=DeviceType(device_type))
        self._device_id = result.get("device_id")

    def _begin_baseline(self) -> None:
        """Reset the scorer and start the baseline clock once it is ready."""
        if self._evs is not None:
            self._evs.reset()
            self._evs.start_baseline()
        with self._lock:
            self._state = SessionState.BASELINE
            self._baseline_start = time.monotonic()

    def _evs_accepts(self, evs: Any, device_data: dict[str, Any]) -> bool:
        """Lock the session's EVS to the first EEG reading's stream and rate; refuse others.

        The scorer is still empty at the first reading, so it is rebuilt at that rate with
        its target and baseline collection kept. A later reading at another rate, or at a
        rate the analyser cannot use, is not scored and is counted in ``evs_rate_mismatch``;
        the baseline is never reset to follow it. A reading from another EEG stream (see
        :func:`fluctara.closedloop.coordinator.eeg_stream_key`) is not scored either and is
        counted in ``evs_stream_mismatch``, so two headsets never share one EVS window.
        Readings that name no stream are one stream, as they always were.
        """
        usable, declared = declared_eeg_rate(device_data)
        rate = LEGACY_EEG_SAMPLE_RATE_HZ if declared is None else declared
        stream = eeg_stream_key(device_data)
        with self._lock:
            locked = self._evs_rate
            if usable and locked is None:
                try:
                    evs.retune(rate)
                except RuntimeError:
                    usable = False
                else:
                    self._evs_rate = rate
                    self._evs_stream = stream
                    return True
            if usable and locked is not None and stream != self._evs_stream:
                self._evs_stream_mismatch += 1
                return False
            if usable and rate == locked:
                return True
            self._evs_rate_mismatch += 1
            return False

    def _tick_baseline(
        self, device_data: dict[str, Any], session_id: str | None
    ) -> dict[str, Any] | None:
        """Collect the first EEG channel and select a protocol when the baseline ends."""
        eeg = device_data.get("eeg_channels")
        if eeg and self._evs is not None and self._evs_accepts(self._evs, device_data):
            self._deliver(session_id, eeg[0], self._evs.add_baseline_sample)

        elapsed = time.monotonic() - self._baseline_start if self._baseline_start else 0.0
        if self._config and elapsed >= self._config.baseline_duration_s:
            if not self._begin_adapting(session_id, self._select_protocol()):
                return None
            return self._make_telemetry(SessionState.ADAPTING)
        return self._make_telemetry(SessionState.BASELINE)

    def _select_protocol(self) -> str:
        """Choose a protocol without changing the running session.

        Order: the requested protocol, this account's digital twin, the recommender, then
        the goal map.
        """
        if self._config and self._config.protocol_id:
            return self._config.protocol_id

        # VoiceAI: this account's own digital twin may name a protocol it recorded for them.
        if self._voiceai is not None and self._account_id is not None:
            try:
                twin = self._voiceai.get_twin(self._account_id)
                if twin and twin.get("recommended_protocol"):
                    return str(twin["recommended_protocol"])
            except (
                json.JSONDecodeError,
                SQLAlchemyError,
                PHISealError,
                TypeError,
                ValueError,
            ) as exc:
                # get_twin loads a stored row: JSON, the PHI seal, or the database.
                logger.warning(
                    "session_voice_twin_protocol_unavailable",
                    subsystem="voiceai",
                    error_type=type(exc).__name__,
                )

        recommendations = (
            self._recommender.recommend(self._outcome_tracker.list_recent(5))
            if self._recommender is not None and self._outcome_tracker is not None
            else ()
        )
        if recommendations:
            return str(recommendations[0]["protocol_id"])
        goal = self._config.goal if self._config else SessionGoal.RELAX
        return GOAL_PROTOCOL_MAP.get(goal, "instant_calm")

    @staticmethod
    def _protocol_start_hz(protocol_id: str) -> float | None:
        """Return the beat frequency of a protocol's first phase.

        Parameters
        ----------
        protocol_id : str
            The selected protocol.

        Returns
        -------
        float | None
            The first phase's exact frequency, or ``None`` when the protocol is unknown (a
            recommender or digital twin may name one that no longer exists) or names no
            target.
        """
        from fluctara.entrainment.runner import ProtocolRunner, UnknownProtocolError

        try:
            runner = ProtocolRunner(protocol_id)
        except UnknownProtocolError:
            return None
        runner.start()
        target = runner.current_target()
        return None if target is None else float(target["exact_hz"])

    def _begin_adapting(self, session_id: str | None, protocol_id: str) -> bool:
        """Start the loop on the protocol, or do nothing when the session has just ended."""
        start_hz = self._protocol_start_hz(protocol_id)
        # The lock is held over the start, so an abort finds either no run or the whole one.
        with self._lock:
            if self._session_id != session_id or self._state != SessionState.BASELINE:
                return False
            if self._evs is not None:
                self._baseline_powers = self._evs.finalize_baseline()
            self._protocol_id = protocol_id
            if self._coordinator is not None:
                # The coordinator owns the played frequency and keeps the EVS target on it.
                self._coordinator.configure(evs=self._evs, bio=self._bio, base_frequency=start_hz)
                self._loop_run = self._coordinator, self._coordinator.start()
            elif self._evs is not None:
                # The scorer returns no snapshot without a target, so a session would never
                # leave ADAPTING.
                self._evs.set_target(DEFAULT_START_HZ if start_hz is None else start_hz)
            self._state = SessionState.ADAPTING
            self._entraining_start = time.monotonic()
        return True

    def _tick_adapting(
        self, device_data: dict[str, Any], session_id: str | None = None
    ) -> dict[str, Any] | None:
        """Enter entrainment on the first accepted score from the selected target."""
        session_id = session_id or self._session_id
        effective_data, eeg_vetoed = self._clean_eeg_via_coordinator(device_data)
        snap = self._feed_data(session_id, effective_data, skip_eeg=eeg_vetoed)
        if not eeg_vetoed and snap is not None and snap.get("evs_score") is not None:
            with self._lock:
                if self._session_id != session_id or self._state != SessionState.ADAPTING:
                    return None  # The session ended while the reading was scored.
                self._state = SessionState.ENTRAINING
            return self._make_telemetry(SessionState.ENTRAINING, evs_snapshot=snap)
        return self._make_telemetry(SessionState.ADAPTING)

    def _tick_entraining(
        self, device_data: dict[str, Any], session_id: str | None = None
    ) -> dict[str, Any] | None:
        """Score a packet once and record the loop response and optional observations."""
        session_id = session_id or self._session_id
        effective_data, eeg_vetoed = self._clean_eeg_via_coordinator(device_data)
        snap = self._feed_data(session_id, effective_data, skip_eeg=eeg_vetoed)
        if self._session_id != session_id:
            return None
        adaptation = None
        if not eeg_vetoed and self._coordinator is not None:
            # The packet is already in the shared EVS and biometrics engines; on_data
            # would feed it a second time.
            adaptation = self._coordinator.evaluate_ingested(effective_data, snap)

        # Lazarus: evolve healing phases if active
        lazarus_state = None
        if self._lazarus is not None and self._lazarus.session is not None:
            bio_coherence = device_data.get("coherence", 0.0)
            lazarus_state = self._lazarus.update(dt=0.05, biometric_coherence=bio_coherence)

        # SpaceWeather: conditions measured at session start are recorded; they do not steer it.
        sw_conditions = self._spaceweather_at_start

        cgm_adaptation = self._glucose_adaptation(device_data)

        # Vibrana: sync visual parameters to current entrainment frequency
        vibrana_sync = None
        if self._vibrana is not None:
            freq = snap.get("target_hz", snap.get("beat_hz", 10.0)) if snap else 10.0
            coherence = (
                snap.get("evs_score", 0.0) / 100.0 if snap and snap.get("evs_score") else 0.0
            )
            vibrana_sync = self._vibrana.sync_with_entrainment(freq, coherence)

        elapsed = time.monotonic() - self._entraining_start if self._entraining_start else 0.0
        if self._config and elapsed >= self._config.target_duration_s:
            if not self._begin_cooldown(session_id):
                return None
            return self._make_telemetry(
                SessionState.COOLDOWN,
                evs_snapshot=snap,
                adaptation=adaptation,
                lazarus=lazarus_state,
                vibrana=vibrana_sync,
                spaceweather=sw_conditions,
                cgm=cgm_adaptation,
            )

        return self._make_telemetry(
            SessionState.ENTRAINING,
            evs_snapshot=snap,
            adaptation=adaptation,
            lazarus=lazarus_state,
            vibrana=vibrana_sync,
            spaceweather=sw_conditions,
            cgm=cgm_adaptation,
        )

    def _glucose_adaptation(self, device_data: dict[str, Any]) -> dict[str, Any] | None:
        """Summarise the glucose readings of a packet and name the action that they suggest."""
        readings = device_data.get("cgm_readings")
        if self._cgm is None or readings is None:
            return None
        from fluctara.devices.metabolic.cgm_reports import GlucoseReading

        try:
            glucose_objs = [
                GlucoseReading(
                    r["value_mg_dl"],
                    r.get("timestamp", ""),
                    r.get("device", "unknown"),
                )
                for r in readings
            ]
            summary = self._cgm.summarize(glucose_objs)
            if summary is None:
                return None
            return {
                "mean_glucose": summary.mean_mg_dl,
                "time_in_range_pct": summary.time_in_range_pct,
                "action": (
                    "pause"
                    if summary.min_mg_dl < 54
                    else "shift_alpha"
                    if summary.max_mg_dl > 250
                    else "continue"
                ),
            }
        except (KeyError, TypeError) as exc:
            # A reading missing value_mg_dl, or a summary over non-numeric values.
            logger.warning(
                "session_cgm_adaptation_unavailable",
                subsystem="cgm",
                error_type=type(exc).__name__,
            )
            return None

    def _begin_cooldown(self, session_id: str | None) -> bool:
        """Capture the run to stop together with the transition to cooldown."""
        with self._lock:
            if self._session_id != session_id or self._state != SessionState.ENTRAINING:
                return False
            opened = self._loop_run
            self._state = SessionState.COOLDOWN
            self._cooldown_start = time.monotonic()
        _stop_run(opened)
        return True

    def _tick_cooldown(self, session_id: str | None) -> dict[str, Any]:
        """Allow only the original session to complete when the interval ends."""
        with self._lock:
            elapsed = time.monotonic() - self._cooldown_start if self._cooldown_start else 0.0
            if (
                self._session_id == session_id
                and self._state == SessionState.COOLDOWN
                and self._config
                and elapsed >= self._config.cooldown_s
            ):
                summary = self._finalize(aborted=False)
            else:
                return self._make_telemetry(SessionState.COOLDOWN)
        self._cleanup()
        return summary

    def _clean_eeg_via_coordinator(
        self, device_data: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Return the packet and any EEG veto from the attached artefact pipeline."""
        if (
            self._coordinator is not None
            and getattr(self._coordinator, "has_artifact_pipeline", False) is True
        ):
            return self._coordinator.clean_eeg_packet(device_data)
        return device_data, False

    def _deliver(
        self,
        session_id: str | None,
        samples: Iterable[float],
        submit: Callable[[float], dict[str, Any] | None],
    ) -> dict[str, Any] | None:
        """Submit bounded groups to the original session and retain its last snapshot.

        Read the producer outside the lock so withdrawal can finish while input is
        pending. A reset and a group of samples cannot overlap. Limit each hold to
        a quarter of a second of signal at the default EEG rate.
        """
        latest = None
        for group in batched(samples, 64, strict=False):
            with self._lock:
                if self._session_id != session_id:
                    return None
                for value in group:
                    snapshot = submit(value)
                    if snapshot is not None:
                        latest = snapshot
        return latest

    def _feed_data(
        self, session_id: str | None, device_data: dict[str, Any], *, skip_eeg: bool = False
    ) -> dict[str, Any] | None:
        """Feed each accepted sample once and return the last snapshot in the packet."""
        eeg = device_data.get("eeg_channels")
        snap = None
        if (
            not skip_eeg
            and eeg
            and self._evs is not None
            and self._evs_accepts(self._evs, device_data)
        ):
            snap = self._deliver(session_id, eeg[0], self._evs.add_sample)

        rr_list = device_data.get("rr_intervals_ms")
        if isinstance(rr_list, list) and rr_list and self._bio is not None:
            self._deliver(session_id, rr_list, self._bio.add_rr_interval)
        else:
            hr_rr = device_data.get("hr_rr_ms")
            if hr_rr is not None and self._bio is not None:
                self._deliver(session_id, (hr_rr,), self._bio.add_rr_interval)

        return snap

    # -- Finalization --

    def _finalize(self, aborted: bool) -> dict[str, Any]:
        """Summarise the scorer history and record the outcome before resetting the engines."""
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        grade, avg, peak = "F", 0.0, 0.0
        summary = self._evs.session_summary(elapsed) if self._evs is not None else None
        if summary:
            grade = summary.get("verification_grade", summary.get("grade", "F"))
            avg = summary.get("avg_evs_score", summary.get("avg_score", 0.0))
            peak = summary.get("peak_evs_score", summary.get("peak_score", 0.0))

        if self._session_store is not None and self._protocol_id:
            self._session_store.create(
                protocol_id=self._protocol_id,
                state={"telemetry_count": len(self._telemetry), "aborted": aborted},
            )

        recs: list[dict[str, Any]] = []
        insights: dict[str, Any] = {}

        # Temporal: feed session EVS scores as a time series for trend detection
        if self._temporal is not None and self._evs_scores:
            for i, score in enumerate(self._evs_scores):
                self._temporal.ingest("evs_score", score, float(i))
            trend = self._temporal.detect_trend("evs_score")
            insights["evs_trend"] = trend

        # Lazarus: include healing summary if active
        if self._lazarus is not None and self._lazarus.session is not None:
            insights["lazarus"] = self._lazarus.end_session()

        # SpaceWeather: record the conditions measured at session start
        if self._spaceweather_at_start is not None:
            insights["spaceweather"] = self._spaceweather_at_start.copy()

        if self._outcome_tracker is not None and self._protocol_id:
            outcome = self._outcome_tracker.record(
                protocol_id=self._protocol_id,
                duration_s=elapsed,
                evs_grade=grade,
                evs_avg=avg,
                evs_peak=peak,
                adaptation_count=self._adaptation_count,
            )
            if self._recommender is not None:
                outcomes = self._outcome_tracker.list_recent(5)
                recs = self._recommender.recommend(outcomes)
                # Keep the observations already gathered from the session.
                insights.update(self._recommender.session_insights(outcome))

        self._state = SessionState.COMPLETE
        return {
            "session_id": self._session_id,
            "state": SessionState.COMPLETE.value,
            "signal_source": self._signal_source,
            "device_integration": self._device_integration,
            "protocol_id": self._protocol_id,
            "goal": self._config.goal.value if self._config else "",
            "duration_s": round(elapsed, 1),
            "baseline_powers": self._baseline_powers,
            "evs_grade": grade,
            "evs_avg": round(avg, 1),
            "evs_peak": round(peak, 1),
            "adaptation_count": self._adaptation_count,
            "telemetry_count": len(self._telemetry),
            "recommendations": recs,
            "insights": insights,
            "aborted": aborted,
        }

    def _evs_avg(self) -> float:
        """Return the mean of the session's EVS scores, or zero before the first one."""
        if not self._evs_scores:
            return 0.0
        return round(sum(self._evs_scores) / len(self._evs_scores), 1)

    def _evs_peak(self) -> float:
        """Return the highest EVS score of the session, or zero before the first one."""
        return round(max(self._evs_scores), 1) if self._evs_scores else 0.0

    def _cleanup(self, *, discard: bool = False) -> None:
        """Release the device and session run, leaving any later loop run intact."""
        if self._device_id and self._device_manager:
            with contextlib.suppress(KeyError):
                self._device_manager.disconnect(self._device_id)
        self._device_id = None
        with self._lock:
            if self._evs is not None:
                self._evs.reset()
            if discard:
                self._telemetry.clear()
                self._evs_scores.clear()
                self._baseline_powers = None
                self._adaptation_count = 0
                self._spaceweather_at_start = None
            self._state = SessionState.IDLE
            self._session_id = None
            self._signal_source = None
            self._device_integration = None
            # Taken together with the state: an idle session opens no run any more.
            opened, self._loop_run = self._loop_run, None
        _stop_run(opened)

    # -- Helpers --

    def _spaceweather_conditions(self) -> dict[str, Any] | None:
        """Return the measured Kp and activity class, or ``None`` without a measurement.

        Called once per session from :meth:`start`, because a live provider may fetch over
        the network when its cache has expired. No effect of space weather on sessions is
        established, so these values are recorded and never used to choose or modulate a
        protocol.
        """
        source = self._spaceweather
        if source is None:
            return None
        observation = source.get_observation()
        if observation.kp is None:
            return None
        return {
            "kp": observation.kp.value,
            "geomagnetic_activity": observation.geomagnetic_activity,
            "data_source": observation.data_source,
        }

    def _make_telemetry(
        self,
        state: SessionState,
        evs_snapshot: dict[str, Any] | None = None,
        adaptation: dict[str, Any] | None = None,
        lazarus: dict[str, Any] | None = None,
        vibrana: dict[str, Any] | None = None,
        spaceweather: dict[str, Any] | None = None,
        cgm: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the event for the current phase before the caller commits it to history."""
        event: dict[str, Any] = {
            "timestamp": time.time(),
            "state": state.value,
            "session_id": self._session_id,
            "signal_source": self._signal_source,
            "device_integration": self._device_integration,
            "evs_rate_mismatch": self._evs_rate_mismatch,
            "evs_stream_mismatch": self._evs_stream_mismatch,
        }
        if evs_snapshot:
            event["evs_score"] = evs_snapshot.get("evs_score")
            event["evs_snapshot"] = evs_snapshot
        if adaptation:
            event["adaptation"] = adaptation
        if lazarus:
            event["lazarus"] = lazarus
        if vibrana:
            event["vibrana"] = vibrana
        if spaceweather:
            event["spaceweather"] = spaceweather.copy()
        if cgm:
            event["cgm"] = cgm
        return event
