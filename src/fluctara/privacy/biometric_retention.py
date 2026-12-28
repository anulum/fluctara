# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What withdrawing the biometric choice deletes, in one declared list
"""What withdrawing ``PUR-BIOMETRIC`` or erasing an account deletes, declared in one place.

``RET-BIOMETRIC`` (owner decision 2026-11-19) deletes biometric data without undue delay once
the choice is withdrawn. Every store that keeps biometric data names one forgetter in
:data:`BIOMETRIC_FORGETTERS` as ``"module:function"``. The withdrawal route calls each through
:func:`forget_biometric_data`, and so does account erasure, through the first rights component
``CMP-BIOMETRIC`` (:class:`fluctara.privacy.adapters.BiometricForgetterRightsAdapter`, since
component manifest ``2026-11-24.1``). The list is static on purpose: routers load lazily, so a
hook registered when a module is imported would be missing in a process that never served that
router, and the data would outlive the withdrawal or the erasure.

A forgetter takes ``(user_id, db)`` and returns how many records or learned items it removed.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import TYPE_CHECKING, cast

from fluctara.privacy.consent_cleanup import run_cleanup

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

BiometricForgetter = Callable[[str, "Session"], int]
"""Removes one store's biometric data for an account and says how much it removed."""

BIOMETRIC_FORGETTERS: tuple[str, ...] = (
    # Calibration passport: the EEG alpha frequency and the HRV-sweep breathing rate.
    "fluctara.personalization.calibration_passport:forget_measured_anchors",
    # Portable profile: the biometric_baseline section of the stored imported profile.
    "fluctara.platform.profile_io_store:forget_biometric_baseline",
    # Breath pacer: a resonance rate derived from heart beats (an entered rate stays).
    "fluctara.protocols.breath_pacer_compat:forget_heart_derived_resonance",
    # fNIRS: recording sessions and neurofeedback trainings with their hemodynamic values.
    "fluctara.fnirs.suite:forget_fnirs_readings",
    # Intelligence: the optimiser's Q-table learned from states and the monitoring samples.
    "fluctara.api.v1.intelligence:forget_biometric_state",
    # Continuous monitor: sessions with their readings and alerts, and the resting baseline.
    "fluctara.intelligence.continuous_monitor_compat:forget_monitor_readings",
    # Wearables: pushed HealthKit samples, watch sessions and retained Terra webhook events.
    "fluctara.devices.wearables_compat:forget_wearable_readings",
    # ANS: protocol sessions with their initial and latest autonomic metrics.
    "fluctara.api.v1.ans:forget_ans_sessions",
    # Closed loop: the loop's baseline and signatures, and the bridge's adaptation results.
    "fluctara.intelligence.arsis_closedloop_compat:forget_arsis_closed_loop",
    "fluctara.closedloop.compat:forget_closed_loop",
    # Safety flight recorder: the sealed export of the ring the worklet recorded.
    "fluctara.safety.flight_recorder:forget_safety_flight_records",
    # Retired multi-person rooms: readings left in rooms stored before 2026-11-22.
    "fluctara.privacy.retired_multiperson:forget_multiperson_biometrics",
    # Group rooms: a participant's EEG-scored EVS, broadcast to every member of the room.
    "fluctara.sessions.group:forget_group_evs",
    # Protocol tuning and scripts: sessions, achievement scores and biometric-labelled scripts.
    "fluctara.api.v1.aicompat:forget_tuning_biometrics",
    "fluctara.api.v1.aicontentcompat:forget_script_biometrics",
    # XR: gaze fixations recorded for a session (WebXR only counts samples and keeps none).
    "fluctara.api.v1.xrcompat:forget_eye_tracking",
    # Adaptive entrainment: sessions that may hold supplied EEG snapshots and baselines.
    "fluctara.intelligence.adaptive_session_compat:forget_adaptive_sessions",
    # Objective effectiveness: the biometric baseline and the session scores computed from it.
    "fluctara.api.v1.effectiveness_compat:forget_effectiveness",
    # VIBRANA entrainment bridge: last visual parameters, which HRV may have scaled.
    "fluctara.api.v1.vibranaentrainmentcompat:forget_entrainment_biometrics",
    # Multi-protocol entrainment: the session's biofeedback readings and derived scores.
    "fluctara.api.v1.multiprotocolentrainmentcompat:forget_session_biofeedback",
    # Advanced AI compatibility: readings recorded with a session outcome.
    "fluctara.api.v1.advancedaicompat.state:forget_outcome_biometrics",
    # Session analytics: readings recorded with a session, in the database and the compat store.
    "fluctara.analytics.orm_session_analytics:forget_session_biometrics",
    "fluctara.api.v1.analyticscompat.state:forget_session_biometrics",
    # Data collection: readings recorded with a session outcome.
    "fluctara.datacollection.orm_store:forget_outcome_biometrics",
    # Session recordings: timelines of readings and scores computed from them.
    "fluctara.api.v1.sessions:forget_session_recordings",
    # Chakra assessment sessions: biofeedback logs with an HRV coherence reading.
    "fluctara.api.v1.chakraassessmentsession:forget_biofeedback_logs",
    # Breath pacer: heart-beat windows and coherence of REST and socket sessions and tests.
    "fluctara.protocols.breath_pacer_compat:forget_session_hrv",
    "fluctara.ws.breath_pacer:forget_socket_readings",
    # Legacy compatibility sockets: readings, derived adaptation and biofeedback in memory.
    "fluctara.ws.compat:forget_compat_readings",
    # Clinical outcomes: EVS values computed from EEG, band powers and HRV metrics.
    "fluctara.api.v1.clinical:forget_outcome_readings",
    # Streaming engines in process memory: the buffered R-R intervals and closed-loop
    # controller, the EVS scorer's EEG baseline and windows, the closed-loop coordinator's
    # ingested frames and history, the device orchestrators' cached frames and physical
    # streams, and the session orchestrator's samples and telemetry.
    "fluctara.api.v1.biometrics:forget_biometric_buffers",
    "fluctara.api.v1.devices:forget_device_biometrics",
    "fluctara.ws.devices:forget_ws_device_biometrics",
    "fluctara.api.v1.evs:forget_evs_readings",
    "fluctara.closedloop.provider:forget_coordinator",
    "fluctara.sessions.registry:forget_orchestrator",
    # Pre- and post-session self-reports, including unlinked questionnaire answers.
    "fluctara.personalization.orm_questionnaire:forget_questionnaire_responses",
    # Direct tracker observations and notes, separate from connector imports.
    "fluctara.health_data.report_retention:forget_tracker_reports",
    # Native and compatibility mood journals and scored therapy questionnaires.
    "fluctara.therapy.report_retention:forget_therapy_reports",
    # Personal study observations, deviations and reported event text (owner decision
    # 2026-12-16): protocols, schedules, statuses and stop records stay.
    "fluctara.experiments.health_records:forget_study_health_records",
    # Account wellness reports and their metadata in the v1 series and v3 memory store.
    "fluctara.privacy.wellness_reports:forget_wellness_reports",
    "fluctara.privacy.score_retention:forget_scores",
    # Voice analysis: the measured voice biomarkers of every analysed recording.
    "fluctara.voiceai.suite:forget_voice_biomarkers",
    # Voice twin self-reports and the compatibility service's learned recommendations.
    "fluctara.voiceai.twin_retention:forget_voice_twins",
    # EVS socket: the scorer of every open /ws/evs connection with the voltages it received.
    "fluctara.ws.evs:forget_socket_scorers",
    # Compiled Kuramoto program: may carry measured calibration anchors and connectivity weights.
    "fluctara.api.v1.scpn:forget_compiled_bridge",
    # Alert notifications fired from metrics named like body readings, in the database and memory,
    # and the socket's in-memory copies of the notifications it rendered.
    "fluctara.api.v1.notifications:forget_biometric_notifications",
    "fluctara.ws.notifications:forget_socket_biometric_notifications",
    # Session outcomes: metric values named like body readings (the rating stays).
    "fluctara.api.v1.aigencompat:forget_outcome_biometric_metrics",
    # Coherence healing: persisted and in-memory biometric-driven healing sessions.
    "fluctara.coherencehealing.persistence:forget_coherence_healing_biometrics",
    # Sleep TMR gate: stateful per-plan causal EEG/IMU filter and arousal-veto controllers.
    "fluctara.api.v1.sleep:forget_tmr_gate_sessions",
    # Reported sleep sessions, dreams and morning recall entries within learning plans.
    "fluctara.sleep.journal_retention:forget_sleep_journal",
    # SCIP session records: the measured pre-, post- and peak synchrony (owner decision
    # 2026-12-16); the session, its protocol and settings stay.
    "fluctara.clinical.orm_scip_compat_store:forget_scip_session_readings",
)
"""Every biometric store's forgetter, as ``"module:function"``."""


def resolve_forgetter(entry: str) -> BiometricForgetter:
    """Import the forgetter named ``"module:function"``; a malformed or missing name raises."""
    module_name, _, function_name = entry.partition(":")
    if not module_name or not function_name:
        raise ValueError(f"forgetter must be 'module:function', got {entry!r}")
    function = getattr(import_module(module_name), function_name)
    if not callable(function):
        raise TypeError(f"{entry} is not callable")
    return cast(BiometricForgetter, function)


def forget_biometric_data(user_id: str, db: Session) -> dict[str, int]:
    """Try every declared store, including those following a failed deletion.

    Parameters
    ----------
    user_id : str
        Account whose biometric data must be removed.
    db : Session
        Shared request or erasure job session.

    Returns
    -------
    dict[str, int]
        Number of items removed by each declared store.

    Notes
    -----
    ``CleanupFailed`` from ``run_cleanup`` passes through when one or more
    stores could not complete erasure.
    """

    def operation(entry: str) -> Callable[[], int]:
        """Resolve each store inside its own failure boundary."""
        return lambda: resolve_forgetter(entry)(user_id, db)

    return run_cleanup(((entry, operation(entry)) for entry in BIOMETRIC_FORGETTERS), db)
