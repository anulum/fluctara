# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reads during consent erasure
"""Map authenticated reads of retained values to their erasure purposes.

Keys name the endpoint that owns the store read, including its aliases. Collection-only
operations keep the ordinary consent refusal. Account controls and unrelated data remain
available when a storage failure persists.
"""

import sqlite3

import anyio
from starlette.requests import HTTPConnection

from fluctara.privacy.cleanup_recovery import ERASED_PURPOSES, CleanupUnavailable

# Mirror biometric_retention, including derived scores and mixed report stores.
_BIOMETRIC = {
    "adaptivecompat": "get_session_state stop_session",
    "adaptiveprotocolcompat": (
        "export_profile get_user_insights get_user_profile recommend_modalities "
        "generate_custom_protocol optimize_protocol"
    ),
    "advancedaicompat.routes": "get_learned_patterns",
    "aicompat": (
        "get_detailed_profile get_profile session_status suggested_hours outcome_so_far "
        "recommendations end_session"
    ),
    "aicontentcompat": "get_content",
    "aigencompat": (
        "get_blueprint list_blueprints list_outcomes rating_summary recommend user_history"
    ),
    "aivoicecompat": "get_twin_recommendation",
    "analytics": (
        "get_history get_insights get_insights_by_path get_metrics get_metrics_by_path "
        "get_trends get_trends_by_path"
    ),
    "analyticscharts": (
        "user_export_alias user_frequency_distribution user_insights_alias "
        "user_metrics_alias user_sessions_alias user_statistics_alias generate_chart_data"
    ),
    "analyticscompat.aliases": (
        "user_export_alias user_frequency_distribution user_insights_alias "
        "user_metrics_alias user_sessions_alias user_statistics_alias"
    ),
    "analyticscompat.routes": (
        "analyse_trends export_analytics get_biometric_summary get_insights "
        "get_metrics_summary get_session_history get_user_metrics generate_chart_data "
        "generate_insights_route"
    ),
    "ans": "session_status",
    "arsisclosedloop": "get_status",
    "biometrics": "analyze_hrv loop_state observation_replay",
    "braincoach": "coach_debrief_for_frontend coach_dose_response_guidance coach_debrief",
    "breathpacer": (
        "get_pattern_recommendation get_resonance_test_state get_session_state get_user_resonance"
    ),
    "calibration_passport": "read_calibration_passport",
    "chakraassessmentsession": "get_session",
    "clinical": "get_fhir list_outcomes",
    "closedloop": "get_history get_status read_safety_flight stop_closedloop",
    "closedloopcompat": (
        "get_adaptation_history get_parameters get_signature_history get_status stop_loop"
    ),
    "coachcompat.v3_routes": (
        "coach_v3_fingerprint coach_v3_insights coach_v3_recommend coach_v3_state"
    ),
    "datacollection": "export_data get_outcomes get_reports",
    "devices": "get_data get_status",
    "devicescompat": (
        "aggregated_data_v1 current_data dashboard_v1 device_data_v1 eeg_data "
        "heart_rate_data hrv_data"
    ),
    "discovery": (
        "get_dose_state get_insights washout_remaining washout_remaining_for_user compute_readiness"
    ),
    "effectiveness": "get_effectiveness_statistics get_session_effectiveness get_user_baseline",
    "evs": "get_history get_samples get_session_summary get_snapshot stop_session",
    "experiment_studio": "export_study get_analysis get_study list_studies next_assignment",
    "fnirs": (
        "get_session list_active_sessions list_active_sessions_alias end_training stop_session"
    ),
    "groupsessions": "get_room group_evs room_history room_responses",
    "health_data": "get_observation list_observations observation_trend observations_today",
    "intelligence": "get_insights get_recommendations monitor_state monitor_trends monitor_stop",
    "lazarus": "get_session stop_session",
    "monitorcompat": (
        "get_baseline get_monitor_session_state calculate_baseline stop_monitor_session"
    ),
    "multiprotocolentrainmentcompat": "get_session_status get_sync_status",
    "notifications": "list_notifications list_escalation unread_count user_stats",
    "notificationscompat": (
        "get_user_notifications get_digest list_escalation unread_count user_stats"
    ),
    "orchestrator": "get_status get_telemetry",
    "personalization": (
        "get_profile list_questionnaire_responses get_session_responses recommend "
        "get_preferences personalize"
    ),
    "predictor": "get_user_stats get_recommendations",
    "profileio": "export_default_profile",
    "profilesexport": "export_default_profile",
    "progress": "get_summary",
    "protocolgen": "get_blueprint list_blueprints list_outcomes predict_efficacy recommend_goals",
    "scipcompat": "get_session_history get_patient_timeline get_recommendations privacy_export",
    "scpn": "scpn_state scpn_step",
    "scpncompat": "get_solver_state evolve_solver step_solver",
    "sessions": "list_sessions get_session update_session get_recording recording_summary",
    "sleep": (
        "get_session list_sessions update_stage stop_sleep list_dreams send_cue "
        "stop_dream log_tmr_recall"
    ),
    "therapy": (
        "get_mood_entries get_mood_summary get_profile get_progress get_session "
        "recommend_interventions"
    ),
    "therapycompat": (
        "get_assessment_progress get_mood_entries get_mood_summary "
        "get_user_therapy_profile recommend_interventions"
    ),
    "thetagamma": (
        "get_theta_gamma_session_state adjust_theta_gamma_coupling end_theta_gamma_session"
    ),
    "vibranaentrainmentcompat": "vibrana_entrainment_status",
    "voiceai": "get_twin get_twin_for_user voice_history",
    "wearablescompat.apple_watch": (
        "get_apple_watch_status get_daily_summary get_watch_session_state "
        "stop_watch_session sync_healthkit"
    ),
    "wearablescompat.terra": (
        "get_terra_activity_data get_terra_body_data get_terra_comprehensive_data "
        "get_terra_daily_data get_terra_nutrition_data get_terra_sleep_data"
    ),
    "wellnessai": (
        "get_dashboard get_dashboard_for_user get_history get_history_for_user "
        "get_patterns get_patterns_for_user insights_summary insights_summary_for_user "
        "daily_insights get_predictions get_recommendations get_trajectory get_trends "
        "assess_risk monitor_risk"
    ),
    "wellnessaicompat.routes": (
        "detect_patterns get_data_history get_insights_summary get_quick_actions "
        "get_wellness_dashboard analyse_trends_route get_daily_insights get_predictions "
        "get_recommendations get_trajectory assess_risk_route monitor_risk"
    ),
    "xrcompat": "analyze_eye_tracking",
}
READS = {
    (module, name): frozenset({"PUR-BIOMETRIC"})
    for module, names in _BIOMETRIC.items()
    for name in names.split()
}
READS["genus", "get_results"] = frozenset({"PUR-COGNITIVE"})
for _module in ("devices", "devicescompat"):
    for _name in _BIOMETRIC[_module].split():
        READS[_module, _name] |= {"PUR-DEVICE"}
READS["privacy", "export_data"] = ERASED_PURPOSES
READS["privacy_sovereignty", "export_sovereignty"] = ERASED_PURPOSES


def unavailable(user: str, purposes: frozenset[str]) -> bool:
    """Fail closed on a protected read if the consent journal cannot be consulted."""
    from fluctara.api.v1.privacy import get_rights_store

    try:
        return not purposes.isdisjoint(get_rights_store().pending_purposes(user))
    except sqlite3.Error, OSError, RuntimeError:
        return True


def withheld_accounts(accounts: set[str], purpose: str) -> set[str]:
    """Name those accounts whose readings still wait for erasure, before others see them.

    All of them if the consent journal cannot be consulted.
    """
    from fluctara.api.v1.privacy import get_rights_store

    try:
        pending = get_rights_store().pending_cleanups()
    except sqlite3.Error, OSError, RuntimeError:
        return accounts
    return accounts.intersection(user for user, kind in pending if kind == purpose)


async def protect_pending_reads(request: HTTPConnection) -> None:
    """Check only an authenticated operation that can return a retained reading."""
    if request.scope["type"] == "websocket":
        # The socket verifies its principal after FastAPI resolves dependencies.
        request.state.cleanup_purposes = socket_purposes(request.scope["path"])
        return
    endpoint = request.scope["endpoint"]
    key = (endpoint.__module__.removeprefix("fluctara.api.v1."), endpoint.__name__)
    purposes = READS.get(key)
    user = getattr(request.state, "user_id", None)
    if purposes and user and await anyio.to_thread.run_sync(unavailable, user, purposes):
        raise CleanupUnavailable()


def socket_purposes(path: str) -> frozenset[str]:
    """Select streams backed by the biometric and device erasure adapters."""
    if path == "/ws/devices":
        return frozenset({"PUR-DEVICE", "PUR-BIOMETRIC"})
    if path in {"/ws/closedloop", "/ws/notifications", "/ws/evs", "/ws/group"} or path.startswith(
        ("/ws/biometrics", "/ws/adaptation", "/ws/breath-pacer/", "/api/v2/breath-pacer/ws/")
    ):
        return frozenset({"PUR-BIOMETRIC"})
    return frozenset()
