# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Targeted Memory Reactivation safety bounds and replay controller

"""24-hour Targeted Memory Reactivation (TMR) contracts, safety bounds, and replay control.

Enforces conservative acoustic bounds for overnight memory-cue replay:

* Relative peak cap: at most ``-12 dB`` relative to the measured or declared sleep bed.
* Absolute peak cap: at most ``-24 dBFS`` full-scale linear amplitude.
* Gentle cosine onset and offset ramps: at least ``500 ms`` each.
* Closed-loop sleep staging (default): cues admit only when
  :class:`fluctara.sleep.sleep_gate.UnifiedSleepCueGate` confirms sustained N2/N3
  slow-wave activity with zero micro-arousal veto (alpha, high-beta, or IMU motion).
* Open-loop fallback: disabled by default; requires explicit opt-in and
  acknowledgement of the sleep-disturbance warning and is badged
  ``contested_research``.

Literature context: Rasch et al. (2007), *Science* 315(5817):1426–1429;
Oudiette & Paller (2013), *Trends in Cognitive Sciences* 17(3):142–149.
Scope boundary: non-clinical consumer acoustic cueing; never constitutes
polysomnography, medical sleep staging, or therapeutic efficacy claims.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fluctara.claims.policy import EvidenceClass
from fluctara.sleep.sleep_gate import (
    DEFAULT_AROUSAL_COOLDOWN_SECONDS,
    DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS,
    NON_CLINICAL_SLEEP_GATE_BOUNDARY,
    SleepCueGateConfig,
    UnifiedSleepCueGate,
)

#: Route path metered against active eight-hour listening admissions.
SLEEP_AUDIO_RENDER_PATH = "/api/v1/sleep/audio/render"

#: Maximum continuous sleep-audio session span supported for sliced streaming (8 hours).
MAX_SLEEP_SESSION_SECONDS: float = 28_800.0

#: Maximum single rendered WAV slice duration for interactive /sleep streaming.
MAX_SLEEP_SLICE_SECONDS: float = 60.0

#: Hard upper bound on TMR cue level relative to the sleep bed (dB).
TMR_MAX_RELATIVE_DB: float = -12.0

#: Hard lower bound on TMR cue level relative to the sleep bed (dB).
TMR_MIN_RELATIVE_DB: float = -48.0

#: Hard upper bound on absolute TMR cue peak amplitude (dBFS).
TMR_MAX_ABSOLUTE_DBFS: float = -24.0

#: Hard lower bound on absolute TMR cue peak amplitude (dBFS).
TMR_MIN_ABSOLUTE_DBFS: float = -60.0

#: Declared sleep-bed reference bounds (dBFS).
TMR_MIN_BED_DBFS: float = -60.0
TMR_MAX_BED_DBFS: float = -6.0

#: Minimum half-cosine onset and offset ramp duration in milliseconds.
TMR_MIN_RAMP_MS: float = 500.0

#: Valid cue duration bounds in milliseconds (must hold onset + offset ramps).
TMR_MIN_DURATION_MS: float = 1000.0
TMR_MAX_DURATION_MS: float = 6000.0

#: Bounded recall history per TMR plan and narrative length in Unicode code points.
MAX_TMR_RECALL_LOGS: int = 256
MAX_TMR_LABEL_CHARS: int = 160
MAX_TMR_NOTES_CHARS: int = 8000

#: Evidence tier applied to consumer sleep-cueing and open-loop TMR controls.
TMR_EVIDENCE_CLASS: str = EvidenceClass.CONTESTED_RESEARCH.value
#: Epistemic classification for sleep audio entrainment programmes.
SLEEP_AUDIO_EVIDENCE_CLASS: str = EvidenceClass.CONTESTED_RESEARCH.value
#: Server-enforced sustained N2/N3 hysteresis window for gated overnight TMR (seconds).
TMR_GATE_MIN_SUSTAINED_N2_N3_SECONDS: float = DEFAULT_MIN_SUSTAINED_N2_N3_SECONDS
#: Server-enforced post-arousal veto cooldown for gated overnight TMR (seconds).
TMR_GATE_AROUSAL_COOLDOWN_SECONDS: float = DEFAULT_AROUSAL_COOLDOWN_SECONDS

#: Peer-reviewed laboratory literature providing background context (not consumer proof).
TMR_LITERATURE_CITATIONS: tuple[str, ...] = (
    "Rasch et al. (2007), Science 315(5817):1426-1429",
    "Oudiette & Paller (2013), Trends in Cognitive Sciences 17(3):142-149",
)

#: Explicit sleep-disturbance notice required before opting into open-loop cueing.
TMR_OPEN_LOOP_WARNING: str = (
    "Open-loop overnight audio cueing without live sleep-stage EEG monitoring risks "
    "micro-arousals and sleep fragmentation. It is off by default and requires explicit "
    "acknowledgement."
)


class TmrCueId(StrEnum):
    """Deterministic audible daytime/overnight acoustic cue presets."""

    SOFT_CHIME_C4 = "soft_chime_c4"
    WARM_FIFTH_G3 = "warm_fifth_g3"
    RAIN_DROP_A4 = "rain_drop_a4"
    HARMONIC_BELL_E4 = "harmonic_bell_e4"


class TmrReplayMode(StrEnum):
    """Supported overnight TMR cueing modes; ``gated_eeg`` is always the default."""

    GATED_EEG = "gated_eeg"
    OPEN_LOOP = "open_loop"


@dataclass(frozen=True, slots=True)
class TmrCueSpec:
    """Acoustic specification of one deterministic audible TMR cue preset."""

    cue_id: TmrCueId
    label: str
    fundamental_hz: float
    overtone_hz: float
    description: str

    def to_dict(self) -> dict[str, Any]:
        """Serialise cue specification into a caller-facing JSON object.

        Returns
        -------
        dict[str, Any]
            Immutable cue metadata with declared carrier and overtone frequencies.
        """
        return {
            "cue_id": self.cue_id.value,
            "label": self.label,
            "fundamental_hz": self.fundamental_hz,
            "overtone_hz": self.overtone_hz,
            "description": self.description,
        }


TMR_CUE_CATALOGUE: dict[TmrCueId, TmrCueSpec] = {
    TmrCueId.SOFT_CHIME_C4: TmrCueSpec(
        cue_id=TmrCueId.SOFT_CHIME_C4,
        label="Soft Chime (C4)",
        fundamental_hz=261.63,
        overtone_hz=523.25,
        description="Gentle octave chime centred on middle C with soft harmonic decay.",
    ),
    TmrCueId.WARM_FIFTH_G3: TmrCueSpec(
        cue_id=TmrCueId.WARM_FIFTH_G3,
        label="Warm Fifth (G3)",
        fundamental_hz=196.00,
        overtone_hz=293.66,
        description="Low warm perfect-fifth dyad designed to sit quietly beneath brown noise.",
    ),
    TmrCueId.RAIN_DROP_A4: TmrCueSpec(
        cue_id=TmrCueId.RAIN_DROP_A4,
        label="Rain Drop (A4)",
        fundamental_hz=440.00,
        overtone_hz=659.25,
        description="Soft resonant droplet pair tuned to a pure fifth above A4.",
    ),
    TmrCueId.HARMONIC_BELL_E4: TmrCueSpec(
        cue_id=TmrCueId.HARMONIC_BELL_E4,
        label="Harmonic Bell (E4)",
        fundamental_hz=329.63,
        overtone_hz=493.88,
        description="Rounded bell harmonic interval with slow cosine attack and release.",
    ),
}


def tmr_catalogue_payload() -> dict[str, Any]:
    """Return the complete TMR cue catalogue and immutable safety contract metadata.

    Returns
    -------
    dict[str, Any]
        Cue presets, numeric safety ceilings, evidence tier, warning text, and citations.
    """
    return {
        "cues": [spec.to_dict() for spec in TMR_CUE_CATALOGUE.values()],
        "evidence_class": TMR_EVIDENCE_CLASS,
        "citations": list(TMR_LITERATURE_CITATIONS),
        "open_loop_warning": TMR_OPEN_LOOP_WARNING,
        "non_clinical_boundary": NON_CLINICAL_SLEEP_GATE_BOUNDARY,
        "safety_bounds": {
            "max_relative_db": TMR_MAX_RELATIVE_DB,
            "max_absolute_dbfs": TMR_MAX_ABSOLUTE_DBFS,
            "min_ramp_ms": TMR_MIN_RAMP_MS,
            "min_duration_ms": TMR_MIN_DURATION_MS,
            "max_duration_ms": TMR_MAX_DURATION_MS,
        },
    }


def _finite_number(value: float, name: str) -> float:
    """Reject booleans and non-finite numbers before range validation."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class TmrSafetyBounds:
    """Fail-closed acoustic amplitude and ramp bounds for a TMR cue render."""

    bed_dbfs: float = -20.0
    relative_db: float = TMR_MAX_RELATIVE_DB
    absolute_dbfs: float = TMR_MAX_ABSOLUTE_DBFS
    ramp_ms: float = TMR_MIN_RAMP_MS
    duration_ms: float = 2000.0

    def validate(self) -> TmrSafetyBounds:
        """Verify all relative, absolute, and cosine-ramp safety caps fail-closed.

        Returns
        -------
        TmrSafetyBounds
            Validated bounds instance.

        Raises
        ------
        ValueError
            If any cap exceeds safety limits or is non-finite.
        """
        bed = _finite_number(self.bed_dbfs, "bed_dbfs")
        rel = _finite_number(self.relative_db, "relative_db")
        abs_db = _finite_number(self.absolute_dbfs, "absolute_dbfs")
        ramp = _finite_number(self.ramp_ms, "ramp_ms")
        dur = _finite_number(self.duration_ms, "duration_ms")
        if not TMR_MIN_BED_DBFS <= bed <= TMR_MAX_BED_DBFS:
            raise ValueError(
                f"bed_dbfs must stay within [{TMR_MIN_BED_DBFS:g}, {TMR_MAX_BED_DBFS:g}] dBFS"
            )
        if not TMR_MIN_RELATIVE_DB <= rel <= TMR_MAX_RELATIVE_DB:
            raise ValueError(
                f"relative_db must stay at or below {TMR_MAX_RELATIVE_DB:g} dB "
                f"(within [{TMR_MIN_RELATIVE_DB:g}, {TMR_MAX_RELATIVE_DB:g}])"
            )
        if not TMR_MIN_ABSOLUTE_DBFS <= abs_db <= TMR_MAX_ABSOLUTE_DBFS:
            raise ValueError(
                f"absolute_dbfs must stay at or below {TMR_MAX_ABSOLUTE_DBFS:g} dBFS "
                f"(within [{TMR_MIN_ABSOLUTE_DBFS:g}, {TMR_MAX_ABSOLUTE_DBFS:g}])"
            )
        if ramp < TMR_MIN_RAMP_MS:
            raise ValueError(f"ramp_ms must be at least {TMR_MIN_RAMP_MS:g} ms")
        if not TMR_MIN_DURATION_MS <= dur <= TMR_MAX_DURATION_MS:
            raise ValueError(
                f"duration_ms must stay within "
                f"[{TMR_MIN_DURATION_MS:g}, {TMR_MAX_DURATION_MS:g}] ms"
            )
        if dur < 2.0 * ramp:
            raise ValueError("duration_ms must be at least twice ramp_ms for onset and offset")
        return self

    @property
    def effective_peak_dbfs(self) -> float:
        """Return the binding peak level in dBFS obeying both relative and absolute caps."""
        return min(self.bed_dbfs + self.relative_db, self.absolute_dbfs)

    @property
    def effective_peak_linear(self) -> float:
        """Return the binding peak linear full-scale amplitude in ``(0, 1]``."""
        return float(10.0 ** (self.effective_peak_dbfs / 20.0))

    def to_dict(self) -> dict[str, float]:
        """Serialise acoustic bounds including the effective binding peak in dBFS.

        Returns
        -------
        dict[str, float]
            JSON-serialisable bounds record.
        """
        return {
            "bed_dbfs": float(self.bed_dbfs),
            "relative_db": float(self.relative_db),
            "absolute_dbfs": float(self.absolute_dbfs),
            "effective_peak_dbfs": round(self.effective_peak_dbfs, 4),
            "ramp_ms": float(self.ramp_ms),
            "duration_ms": float(self.duration_ms),
        }


@dataclass(frozen=True, slots=True)
class TmrCueDecision:
    """Explicit admission or veto outcome from :class:`TmrReplayController`."""

    admitted: bool
    mode: str
    veto_reason: str
    evidence_class: str
    warning: str | None
    effective_peak_dbfs: float
    ramp_ms: float
    gate_snapshot: dict[str, Any] | None
    citations: tuple[str, ...] = TMR_LITERATURE_CITATIONS
    non_clinical_boundary: str = NON_CLINICAL_SLEEP_GATE_BOUNDARY

    def to_dict(self) -> dict[str, Any]:
        """Serialise the replay decision for HTTP and test verification.

        Returns
        -------
        dict[str, Any]
            JSON-serialisable decision structure.
        """
        return {
            "admitted": self.admitted,
            "mode": self.mode,
            "veto_reason": self.veto_reason,
            "evidence_class": self.evidence_class,
            "warning": self.warning,
            "effective_peak_dbfs": round(self.effective_peak_dbfs, 4),
            "ramp_ms": self.ramp_ms,
            "gate_snapshot": self.gate_snapshot,
            "citations": list(self.citations),
            "non_clinical_boundary": self.non_clinical_boundary,
        }


class TmrReplayController:
    """Gate overnight TMR cue replay through the shared sleep-cue veto and open-loop opt-in."""

    def __init__(
        self,
        gate: UnifiedSleepCueGate | None = None,
        config: SleepCueGateConfig | None = None,
    ) -> None:
        """Select the shared sleep gate and replay configuration.

        Parameters
        ----------
        gate : UnifiedSleepCueGate | None
            Existing shared causal N2/N3 sleep gate; constructed from ``config`` when omitted.
            Optional.
        config : SleepCueGateConfig | None
            Causal gate parameters used when creating a fresh :class:`UnifiedSleepCueGate`.
            Optional.
        """
        self._gate = gate if gate is not None else UnifiedSleepCueGate(config=config)

    @property
    def gate(self) -> UnifiedSleepCueGate:
        """Return the underlying shared :class:`UnifiedSleepCueGate`."""
        return self._gate

    def evaluate_gated(
        self,
        eeg_uv: Sequence[float],
        imu_delta_g: Sequence[float] | None = None,
        *,
        bounds: TmrSafetyBounds | None = None,
    ) -> TmrCueDecision:
        """Evaluate EEG/IMU telemetry and admit a cue only during arousal-free N2/N3.

        Parameters
        ----------
        eeg_uv : Sequence[float]
            Causal EEG samples in microvolts.
        imu_delta_g : Sequence[float] | None
            Optional dynamic IMU acceleration magnitudes aligned with ``eeg_uv``.
            Optional.
        bounds : TmrSafetyBounds | None
            Acoustic cap specification validated before evaluating telemetry.
            Optional.

        Returns
        -------
        TmrCueDecision
            Admission decision with full gate telemetry snapshot and any veto reason.

        Raises
        ------
        ValueError
            If ``eeg_uv`` is empty, mismatched in length, or ``bounds`` violates safety caps.
        """
        checked = (bounds or TmrSafetyBounds()).validate()
        if not eeg_uv:
            raise ValueError("eeg_uv must contain at least one sample")
        if imu_delta_g is not None and len(imu_delta_g) != len(eeg_uv):
            raise ValueError("imu_delta_g must match eeg_uv length")
        snap = self._gate.update_block(eeg_uv, imu_delta_g)
        snap_dict: dict[str, Any] = {
            "stage": snap.stage,
            "stage_code": snap.stage_code,
            "veto_reason": snap.veto_reason,
            "veto_reason_code": snap.veto_reason_code,
            "cues_admitted": snap.cues_admitted,
            "cooldown_remaining_s": snap.cooldown_remaining_s,
            "sustained_n2_n3_s": snap.sustained_n2_n3_s,
            "delta_total_ratio": snap.delta_total_ratio,
            "slow_wave_rms_uv": snap.slow_wave_rms_uv,
            "alpha_fast_ratio": snap.alpha_fast_ratio,
            "high_beta_fast_ratio": snap.high_beta_fast_ratio,
            "arousal_veto_count": snap.arousal_veto_count,
        }
        return TmrCueDecision(
            admitted=snap.cues_admitted,
            mode=TmrReplayMode.GATED_EEG.value,
            veto_reason=snap.veto_reason,
            evidence_class=TMR_EVIDENCE_CLASS,
            warning=None,
            effective_peak_dbfs=checked.effective_peak_dbfs,
            ramp_ms=checked.ramp_ms,
            gate_snapshot=snap_dict,
        )

    def evaluate_open_loop(
        self,
        *,
        opt_in: bool = False,
        warning_acknowledged: bool = False,
        bounds: TmrSafetyBounds | None = None,
    ) -> TmrCueDecision:
        """Evaluate open-loop replay, defaulting OFF unless explicitly opted in and acknowledged.

        Parameters
        ----------
        opt_in : bool
            Explicit user opt-in for open-loop overnight cueing without live sleep staging.
            Defaults to ``False``.
        warning_acknowledged : bool
            Explicit acknowledgement of the sleep-disturbance warning.
            Defaults to ``False``.
        bounds : TmrSafetyBounds | None
            Acoustic cap specification validated fail-closed.
            Optional.

        Returns
        -------
        TmrCueDecision
            Admission decision badged ``contested_research`` with warning text.
        """
        checked = (bounds or TmrSafetyBounds()).validate()
        if not opt_in:
            return TmrCueDecision(
                admitted=False,
                mode=TmrReplayMode.OPEN_LOOP.value,
                veto_reason="open_loop_disabled_by_default",
                evidence_class=TMR_EVIDENCE_CLASS,
                warning=TMR_OPEN_LOOP_WARNING,
                effective_peak_dbfs=checked.effective_peak_dbfs,
                ramp_ms=checked.ramp_ms,
                gate_snapshot=None,
            )
        if not warning_acknowledged:
            return TmrCueDecision(
                admitted=False,
                mode=TmrReplayMode.OPEN_LOOP.value,
                veto_reason="open_loop_warning_unacknowledged",
                evidence_class=TMR_EVIDENCE_CLASS,
                warning=TMR_OPEN_LOOP_WARNING,
                effective_peak_dbfs=checked.effective_peak_dbfs,
                ramp_ms=checked.ramp_ms,
                gate_snapshot=None,
            )
        return TmrCueDecision(
            admitted=True,
            mode=TmrReplayMode.OPEN_LOOP.value,
            veto_reason="none",
            evidence_class=TMR_EVIDENCE_CLASS,
            warning=TMR_OPEN_LOOP_WARNING,
            effective_peak_dbfs=checked.effective_peak_dbfs,
            ramp_ms=checked.ramp_ms,
            gate_snapshot=None,
        )


def validate_tmr_plan_input(
    *,
    cue_id: str,
    learning_label: str,
    mode: str,
    open_loop_opt_in: bool,
    open_loop_warning_acknowledged: bool,
    bounds: TmrSafetyBounds,
) -> tuple[TmrCueId, TmrReplayMode, str, TmrSafetyBounds]:
    """Validate a new 24-hour TMR plan fail-closed before persistence.

    Parameters
    ----------
    cue_id : str
        Identifier from :class:`TmrCueId`.
    learning_label : str
        Caller-declared daytime learning topic (1..160 characters).
    mode : str
        ``"gated_eeg"`` or ``"open_loop"``.
    open_loop_opt_in : bool
        Explicit user opt-in required when ``mode == "open_loop"``.
    open_loop_warning_acknowledged : bool
        Explicit sleep-disturbance acknowledgement required when ``mode == "open_loop"``.
    bounds : TmrSafetyBounds
        Acoustic cap parameters validated fail-closed.

    Returns
    -------
    tuple[TmrCueId, TmrReplayMode, str, TmrSafetyBounds]
        Validated enum values, trimmed label, and bounds.

    Raises
    ------
    ValueError
        If any field or opt-in precondition violates safety bounds.
    """
    selected_cue = TmrCueId(cue_id)
    selected_mode = TmrReplayMode(mode)
    cleaned_label = learning_label.strip()
    if not 1 <= len(cleaned_label) <= MAX_TMR_LABEL_CHARS:
        raise ValueError(f"learning_label must be 1..{MAX_TMR_LABEL_CHARS} characters")
    checked_bounds = bounds.validate()
    if selected_mode == TmrReplayMode.OPEN_LOOP and (
        not open_loop_opt_in or not open_loop_warning_acknowledged
    ):
        raise ValueError(
            "Open-loop TMR cueing is off by default and requires explicit opt-in "
            "and acknowledgement of the sleep-disturbance warning"
        )
    return selected_cue, selected_mode, cleaned_label, checked_bounds


def validate_tmr_recall_input(
    *,
    recall_notes: str,
    confidence_rating: int,
    sleep_disrupted: bool,
) -> tuple[str, int, bool]:
    """Validate one morning recall log entry before sealed persistence.

    Parameters
    ----------
    recall_notes : str
        Morning recall notes bounded to 8000 Unicode characters.
    confidence_rating : int
        Self-reported recall confidence on a 1..5 integer scale.
    sleep_disrupted : bool
        Whether the user experienced overnight sleep disturbance or awakening.

    Returns
    -------
    tuple[str, int, bool]
        Validated notes, rating, and disruption flag.

    Raises
    ------
    ValueError
        The supplied recall data exceeds the accepted bounds.
    """
    if len(recall_notes) > MAX_TMR_NOTES_CHARS:
        raise ValueError(f"recall_notes exceeds {MAX_TMR_NOTES_CHARS} characters")
    if isinstance(confidence_rating, bool) or not 1 <= confidence_rating <= 5:
        raise ValueError("confidence_rating must be an integer between 1 and 5")
    if not isinstance(sleep_disrupted, bool):
        raise ValueError("sleep_disrupted must be a boolean")
    return recall_notes, int(confidence_rating), sleep_disrupted


def project_tmr_plan(record: dict[str, Any]) -> dict[str, Any]:
    """Return an independent public projection of a stored TMR plan document.

    Parameters
    ----------
    record : dict[str, Any]
        Stored TMR plan JSON payload.

    Returns
    -------
    dict[str, Any]
        Deep-copied plan with explicit evidence, boundary, warning, and citation metadata.
    """
    projected = deepcopy(record)
    projected["evidence_class"] = TMR_EVIDENCE_CLASS
    projected["citations"] = list(TMR_LITERATURE_CITATIONS)
    projected["non_clinical_boundary"] = NON_CLINICAL_SLEEP_GATE_BOUNDARY
    projected["open_loop_warning"] = (
        TMR_OPEN_LOOP_WARNING if projected.get("mode") == TmrReplayMode.OPEN_LOOP.value else None
    )
    projected["measurement_source"] = "user_report"
    projected.setdefault("recall_logs", [])
    return projected


#: Maximum live per-plan stateful sleep-cue gate sessions kept in memory.
MAX_TMR_GATE_SESSIONS: int = 1024

#: Maximum age (seconds) of a stateful gate admission before overnight cue render requires refresh.
TMR_GATE_ADMISSION_TTL_SECONDS: float = 30.0


class ArousalCooldownActiveError(ValueError):
    """Raised when resetting or reconfiguring a gate while an arousal cooldown is active."""


@dataclass(slots=True)
class _TmrGateSessionEntry:
    controller: TmrReplayController
    config_key: tuple[float, float, float]
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_decision: TmrCueDecision | None = None
    evaluated_monotonic: float = 0.0
    cooldown_until_monotonic: float = 0.0
    gate_seq: int = 0


class TmrGateSessionRegistry:
    """Thread-safe bounded registry of stateful per-(owner, plan_id) sleep-cue gate controllers.

    Preserves causal N2/N3 accumulation and arousal-veto cooldown across sequential telemetry
    windows so overnight TMR cue rendering is bound to the live stateful gate decision rather
    than a stateless one-shot snapshot. Uses a per-entry lock during DSP evaluation so one
    account's telemetry block never blocks another account.
    """

    def __init__(self, max_sessions: int = MAX_TMR_GATE_SESSIONS) -> None:
        """Bound the number of retained owner and plan sessions."""
        self._lock = threading.Lock()
        self._max_sessions = max(1, max_sessions)
        self._sessions: OrderedDict[tuple[str, str], _TmrGateSessionEntry] = OrderedDict()

    def evaluate(
        self,
        owner: str,
        plan_id: str,
        eeg_uv: Sequence[float],
        imu_delta_g: Sequence[float] | None = None,
        *,
        bounds: TmrSafetyBounds,
        config: SleepCueGateConfig,
        reset: bool = False,
    ) -> tuple[TmrCueDecision, int]:
        """Advance the stateful controller for ``(owner, plan_id)`` and persist its latest decision.

        Parameters
        ----------
        owner : str
            Authenticated owner identifier.
        plan_id : str
            Owner-scoped TMR plan identifier.
        eeg_uv : Sequence[float]
            Causal EEG samples in microvolts.
        imu_delta_g : Sequence[float] | None
            Aligned dynamic IMU acceleration magnitudes in g.
            Optional.
        bounds : TmrSafetyBounds
            Validated acoustic safety caps from the saved TMR plan.
        config : SleepCueGateConfig
            Server-policy causal sleep-stage gate configuration.
        reset : bool
            When ``True``, replace an idle session controller before evaluating.
            Refuses with :class:`ArousalCooldownActiveError` while an arousal
            cooldown is active so resets can never shorten or clear a veto.
            Defaults to ``False``.

        Returns
        -------
        tuple[TmrCueDecision, int]
            Latest stateful gate decision and monotonically increasing sequence number.

        Raises
        ------
        ArousalCooldownActiveError
            An active cooldown prevents reset or reconfiguration.
        """
        key = (owner, plan_id)
        cfg_key = (
            float(config.sample_rate_hz),
            float(config.min_sustained_n2_n3_seconds),
            float(config.arousal_cooldown_seconds),
        )
        with self._lock:
            entry = self._sessions.get(key)
            if entry is None:
                entry = _TmrGateSessionEntry(
                    controller=TmrReplayController(config=config),
                    config_key=cfg_key,
                )
                self._sessions[key] = entry
                if len(self._sessions) > self._max_sessions:
                    self._sessions.popitem(last=False)
            else:
                self._sessions.move_to_end(key)

        with entry.lock:
            now = time.monotonic()
            active_cooldown = (
                entry.last_decision is not None
                and entry.last_decision.gate_snapshot is not None
                and float(entry.last_decision.gate_snapshot.get("cooldown_remaining_s", 0.0)) > 0.0
                and now < entry.cooldown_until_monotonic
            )
            if reset or entry.config_key != cfg_key:
                if active_cooldown:
                    raise ArousalCooldownActiveError(
                        "Cannot reset or reconfigure sleep gate while an arousal cooldown is active"
                    )
                entry.controller = TmrReplayController(config=config)
                entry.config_key = cfg_key
                entry.last_decision = None
                entry.cooldown_until_monotonic = 0.0

            decision = entry.controller.evaluate_gated(eeg_uv, imu_delta_g, bounds=bounds)
            finished = time.monotonic()
            entry.last_decision = decision
            entry.evaluated_monotonic = finished
            cd_rem = (
                float(decision.gate_snapshot.get("cooldown_remaining_s", 0.0))
                if decision.gate_snapshot is not None
                else 0.0
            )
            entry.cooldown_until_monotonic = finished + cd_rem if cd_rem > 0.0 else 0.0
            entry.gate_seq += 1
            return decision, entry.gate_seq

    def check_overnight_admission(
        self,
        owner: str,
        plan_id: str,
        *,
        max_age_seconds: float = TMR_GATE_ADMISSION_TTL_SECONDS,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Check whether the live stateful gate currently admits overnight cue delivery.

        Parameters
        ----------
        owner : str
            Account whose records may be accessed.
        plan_id : str
            Overnight plan for which admission is requested.
        max_age_seconds : float
            Maximum acceptable age of the admission evidence in seconds.

        Returns
        -------
        tuple[bool, str, dict[str, Any] | None]
            ``(admitted, reason, latest_decision_dict)`` failing closed whenever no recent
            admitted gate evaluation is present or an arousal/stage veto is active.
        """
        key = (owner, plan_id)
        with self._lock:
            entry = self._sessions.get(key)
        if entry is None:
            return False, "gate_evaluation_required", None
        with entry.lock:
            if entry.last_decision is None:
                return False, "gate_evaluation_required", None
            age = time.monotonic() - entry.evaluated_monotonic
            snapshot = entry.last_decision.to_dict()
            if age > max_age_seconds:
                return False, "gate_evaluation_stale", snapshot
            if not entry.last_decision.admitted:
                return False, entry.last_decision.veto_reason or "gate_vetoed", snapshot
            return True, "none", snapshot

    def evict(self, owner: str, plan_id: str) -> None:
        """Remove live gate state when a TMR plan is deleted."""
        with self._lock:
            self._sessions.pop((owner, plan_id), None)

    def evict_owner(self, owner: str) -> int:
        """Remove every live gate session owned by ``owner`` and return the count removed."""
        with self._lock:
            keys = [key for key in self._sessions if key[0] == owner]
            for key in keys:
                del self._sessions[key]
        return len(keys)

    def clear(self) -> None:
        """Purge all in-memory gate sessions (primarily for isolated test fixtures)."""
        with self._lock:
            self._sessions.clear()


__all__ = [
    "ArousalCooldownActiveError",
    "MAX_SLEEP_SESSION_SECONDS",
    "MAX_SLEEP_SLICE_SECONDS",
    "MAX_TMR_GATE_SESSIONS",
    "MAX_TMR_LABEL_CHARS",
    "MAX_TMR_NOTES_CHARS",
    "MAX_TMR_RECALL_LOGS",
    "SLEEP_AUDIO_EVIDENCE_CLASS",
    "SLEEP_AUDIO_RENDER_PATH",
    "TMR_CUE_CATALOGUE",
    "TMR_EVIDENCE_CLASS",
    "TMR_GATE_ADMISSION_TTL_SECONDS",
    "TMR_GATE_AROUSAL_COOLDOWN_SECONDS",
    "TMR_GATE_MIN_SUSTAINED_N2_N3_SECONDS",
    "TMR_LITERATURE_CITATIONS",
    "TMR_MAX_ABSOLUTE_DBFS",
    "TMR_MAX_BED_DBFS",
    "TMR_MAX_DURATION_MS",
    "TMR_MAX_RELATIVE_DB",
    "TMR_MIN_ABSOLUTE_DBFS",
    "TMR_MIN_BED_DBFS",
    "TMR_MIN_DURATION_MS",
    "TMR_MIN_RAMP_MS",
    "TMR_MIN_RELATIVE_DB",
    "TMR_OPEN_LOOP_WARNING",
    "TmrCueDecision",
    "TmrCueId",
    "TmrCueSpec",
    "TmrGateSessionRegistry",
    "TmrReplayController",
    "TmrReplayMode",
    "TmrSafetyBounds",
    "project_tmr_plan",
    "tmr_catalogue_payload",
    "validate_tmr_plan_input",
    "validate_tmr_recall_input",
]
