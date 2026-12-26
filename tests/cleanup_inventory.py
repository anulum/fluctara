# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Independent operations of the consent erasure inventory
"""Decisions for registered REST operations that do not return erased readings."""

_GROUPS = (
    # Commerce, orders and identity, independent of health stores
    (
        "auth auth_email_change auth_passkeys billing claims delivery enterprise "
        "enterprisecompat grant_authority mail marketplace marketplacecompat membership "
        "membership_access multitenant order_checkout order_delivery orders "
        "purchase_access purchase_pages tenantcompat withdrawal_pages "
    ),
    # Audio and visual creation, catalogue, reference or simulation
    (
        "ambient atlas audio audio_resources catalogue cgp cgpenhancedcompat chakrafreq "
        "circadian content contentcompat cosmic cosmic_lab cosmic_sky cosmiccompat "
        "crossmodal cymatics cymatics_cards cymatics_images cymatics_workspace "
        "cymaticscompat educational entrainment experience_bundles focuscalmcompat "
        "functional_audio gamma generationcompat iaf immersive immersivecompat "
        "knowledgebase learn lif lif_workspace listening parameterscompat presets "
        "programmes protocol_packages protocols.catalogue protocols.generated_audio "
        "protocols.sessions protocols.templates protocolscompat somatic spaceweather "
        "spatialcompat ssgf ssgf_workspace ssgfcompat stream studio_projects "
        "studio_exports temporal vibrana visual visual_calibrations workspace_references "
    ),
    # Independent records and services, not projections of a registered erasure store
    (
        "advancedai advancedsleepcompat apollocompat arsis body_profiles capabilities "
        "capability_policy clinicalcert clinicalcertcompat clinicalcompat "
        "clinicalcorecompat clinicalexpansioncompat clinicalprotocolscompat "
        "clinicalvalidation cloudcompat coachcompat.v2_routes collab collabmsgcompat "
        "community communitycompat context_profiles datacompat evidence_findings "
        "evidence_graph expansion experiment_studio_blinded "
        "experiment_studio_lsl_profiles featurestatuscompat gamificationcompat "
        "genuscompat globalcompat globalexp hardwarev2 hardwarev2compat "
        "healthanalyticscompat hub i18n i18ncompat integration_contracts "
        "localizationcompat mobile mobilecompat mobilepwacompat monitoringcompat "
        "naturallanguagecompat onboarding operations outcome_registry "
        "personal_constraint_compiler predictive public_statistics qualification "
        "reporting reportingcompat research researchcollab researchcompat "
        "researchcorecompat researchexport rewards schedule sdk sdkcompat session_history "
        "sync voice voicecompat webxr "
    ),
    # Simulated providers keep no measured account samples
    (
        "wearablescompat.dexcom wearablescompat.emotibit wearablescompat.garmin_whoop "
        "wearablescompat.huawei "
    ),
    # Input processing or qualification without access to retained readings
    (
        "ans_cardiorespiratory cgmcompat cgmreportcompat cgmreports closedloop_ocular eeg "
        "federated federatedcompat hrvextras measure_qualification "
        "measure_qualification_thermal_biochem optical protocol_packages_myography "
        "protocols.ans protocols.breath protocols.iaf protocols.theta_gamma research_bids "
        "spaceweatheralerts "
    ),
)
INDEPENDENT_MODULES = {module for group in _GROUPS for module in group.split()}

# In mixed modules list controls, catalogue operations, computations over the
# request alone and pure writes. A write still checks its own consent.
_MONITOR_WRITES = "adapt_realtime effectiveness monitor_sample monitor_start record_outcome"
OTHER_OPERATIONS = {
    "adaptivecompat": (
        "collect_baseline create_session get_frequency_bands get_status process_sample "
        "set_responsiveness start_session"
    ),
    "adaptiveprotocolcompat": ("import_profile record_session"),
    "advancedaicompat.routes": (
        "chat_with_coach generate_protocol get_biorhythm get_biorhythm_forecast "
        "get_chat_history get_recommendation get_schedule get_status "
        "list_coaching_styles real_time_adjust record_session_outcome set_api_key "
        "set_birth_date"
    ),
    "aicompat": (
        "get_default_protocol list_goals optimise_protocol_route start_session "
        "tuning_statistics update_session"
    ),
    "aicontentcompat": (
        "adapt_in_realtime complete_session dynamic_mix generate_content "
        "get_state_mapping get_templates start_session"
    ),
    "aigencompat": (
        "activate_blueprint archive_blueprint create_template gen_status "
        "generate_blueprint generate_from_template get_template list_templates "
        "record_outcome"
    ),
    "aivoicecompat": (
        "ai_voice_status analyze_voice_biomarkers create_digital_twin generate_ai_soundscape"
    ),
    "analytics": (
        "create_goal dismiss_insight get_goals get_goals_by_path record_session update_goal"
    ),
    "analyticscharts": ("get_available_charts user_goals_alias"),
    "analyticscompat.aliases": ("user_goals_alias"),
    "analyticscompat.routes": (
        "analytics_status create_goal dismiss_insight get_available_charts get_goals "
        "get_leaderboard record_session update_goal_progress"
    ),
    "ans": (
        "advance_session breath_patterns classify end_session list_protocols "
        "protocol_details recommend start_session update_session"
    ),
    "arsisclosedloop": ("manual_apply record_effectiveness set_mode start_bridge stop_bridge"),
    "biometrics": (
        "add_rr_interval coherence_index demo_step eeg_artifact_check eeg_band_powers "
        "eeg_peak_frequency loop_adapt loop_start loop_stop"
    ),
    "braincoach": ("coach_message coach_start"),
    "breathpacer": (
        "get_breath_pacer_status get_breath_pattern get_breath_patterns pause_session "
        "resume_session set_user_resonance start_breath_session start_resonance_test "
        "stop_session update_resonance_test_hrv update_session_hrv"
    ),
    "calibration_passport": (
        "delete_calibration_passport measure_iaf_from_eeg record_calibration_passport"
    ),
    "chakraassessmentsession": (
        "end_session log_biofeedback log_chakra log_frequency log_scpn start_session"
    ),
    "clinical": ("get_compliance record_outcome"),
    "closedloop": ("remember_safety_flight start_closedloop"),
    "closedloopcompat": ("get_rules ingest_biometric set_aggressiveness start_loop"),
    "coachcompat.v3_routes": ("coach_v3_plan coach_v3_record"),
    "datacollection": (
        "check_consent delete_user_data get_consents grant_consent record_outcome "
        "revoke_consent submit_report"
    ),
    "devices": ("connect_device disconnect_device get_catalog"),
    "devicescompat": (
        "all_health_v1 available_v3 ble_connect ble_disconnect ble_scan "
        "calibrate_device connect_v1 device_health_v1 disconnect_all disconnect_v1 "
        "eeg_connect eeg_disconnect eeg_supported libraries_status list_v1 scan_v1 "
        "serial_ports status_v3 stream_start_v1 stream_start_v3 stream_stop_v1 "
        "stream_stop_v3"
    ),
    "discovery": (
        "add_dose add_washout_baseline add_washout_baseline_for_user "
        "check_reproducibility classify_polyvagal population_prior_timing "
        "set_washout_peak set_washout_peak_for_user"
    ),
    "effectiveness": (
        "calculate_effectiveness list_effectiveness_levels list_effectiveness_metrics "
        "list_session_goals set_user_baseline"
    ),
    "evs": (
        "add_baseline_samples add_sample add_samples finalize_baseline reset_engine "
        "set_target start_baseline start_demo start_session step_demo stop_baseline "
        "stop_demo"
    ),
    "experiment_studio": ("add_event create_study record_observation"),
    "fnirs": (
        "analyze_activation analyze_activation_for_frontend analyze_hemodynamics "
        "analyze_hemodynamics_for_frontend analyze_laterality "
        "analyze_laterality_for_frontend analyze_signal_quality "
        "analyze_signal_quality_for_frontend connect_device create_activation_map "
        "create_activation_map_for_frontend create_heatmap create_heatmap_for_frontend "
        "device_status disconnect_device disconnect_device_post fnirs_info fnirs_status "
        "fuse_modalities get_protocol list_connected_devices "
        "list_connected_devices_alias list_protocols list_regions process_feedback "
        "start_session start_training supported_devices supported_devices_alias "
        "supported_wavelengths validate_fusion"
    ),
    "genus": (
        "get_protocol list_tests post_assessment pre_assessment score_clock_drawing "
        "score_face_name score_n_back score_stroop score_trail_making "
        "score_verbal_fluency"
    ),
    "groupsessions": (
        "adapt_room check_in create_room delete_room end_room invite_friend "
        "join_by_code join_room leave_room list_friends_rooms list_invitations "
        "pause_room resume_room set_self_report_share set_share start_room"
    ),
    # Google returns only linking metadata, receipts or an empty acknowledgement.
    # Reading imported observations still goes through the tracker routes.
    "withings": (
        "authorize_withings complete_withings sync_withings disconnect_withings withings_status "
        "withings_webhook verify_withings_webhook"
    ),
    "polar": (
        "authorize_polar complete_polar sync_polar disconnect_polar polar_status polar_webhook"
    ),
    "whoop": (
        "authorize_whoop complete_whoop sync_whoop disconnect_whoop whoop_status whoop_webhook"
    ),
    "oura": (
        "authorize_oura complete_oura sync_oura disconnect_oura oura_status "
        "verify_oura_webhook oura_webhook"
    ),
    "google_health": (
        "authorize_google_health complete_google_health sync_google_health "
        "disconnect_google_health google_health_status google_health_webhook"
    ),
    "health_data": (
        "delete_observation grant_consent list_consents list_types record_observation "
        "withdraw_consent"
    ),
    "intelligence": "optimize " + _MONITOR_WRITES,
    "lazarus": ("list_targets start_session update_session"),
    "monitorcompat": (
        "acknowledge_alert add_biometric_sample get_monitor_status set_baseline "
        "start_monitor_session"
    ),
    "multiprotocolentrainmentcompat": (
        "get_entrainment_patterns get_harmonic_frequencies get_modality_status "
        "get_phase14_status get_phase_alignment get_protocol_templates "
        "pause_entrainment_session resume_entrainment_session set_global_intensity "
        "set_master_frequency set_sync_mode start_custom_session "
        "start_entrainment_session stop_entrainment_session update_biofeedback"
    ),
    "notifications": (
        "create_escalation create_rule delete_rule dismiss evaluate_rules "
        "get_preferences get_template list_rules list_templates mark_all_read mark_read "
        "send_notification update_preferences"
    ),
    "notificationscompat": (
        "create_alert_rule create_escalation create_template dismiss evaluate_alert "
        "get_alert_rule get_prefs get_template list_alert_rules list_templates "
        "mark_all_read mark_read pause_rule resume_rule send_from_template "
        "send_notification set_prefs status"
    ),
    "orchestrator": ("abort_session start_session tick_session"),
    "personalization": (
        "check_contras get_contraindications get_questionnaire get_research_preset "
        "list_questionnaire_templates list_research_presets "
        "recommended_questionnaire_battery set_preferences "
        "submit_questionnaire_response update_profile validate_params validate_user"
    ),
    "predictor": (
        "get_available_goals get_available_protocols get_predictor_status "
        "record_effectiveness record_session update_preferences"
    ),
    "privacy": (
        "anonymize audit_log check_processing create_rights_job delete_data "
        "get_consents get_rights_job get_rights_receipt privacy_copy record_consent "
        "rectify_profile rights_registry run_rights_job set_restriction "
        "withdraw_consent"
    ),
    "privacy_sovereignty": ("delete_fields inspect_sovereignty"),
    "profileio": ("available_sections delete_profile do_export do_import"),
    "profilesexport": ("available_sections delete_profile do_export do_import"),
    "progress": ("get_achievements get_level"),
    "protocolgen": (
        "create_template generate_blueprint get_blueprint_status get_template "
        "list_goals list_templates record_outcome update_status"
    ),
    "scipcompat": (
        "causal_analysis compare_cohorts create_cohort create_patient "
        "effectiveness_analysis errors_catalog get_cohort_demographics "
        "get_cohort_outcomes get_patient get_provenance get_similar_patients "
        "import_document import_fhir import_genomic import_wearable job_result "
        "job_status optimise_protocol predict_outcome privacy_audit "
        "privacy_audit_integrity privacy_delete quality_by_id quality_latest "
        "record_adverse_event record_outcome record_session rwe_history rwe_protocol "
        "rwe_report submit_job update_patient"
    ),
    "scpn": (
        "scpn_audio scpn_compile scpn_init scpn_layers_frequency_band scpn_reset "
        "scpn_schumann_resonance scpn_sec scpn_solfeggio_frequencies scpn_topology "
        "search_knowledge sync_knowledge"
    ),
    "scpncompat": ("init_solver"),
    "sessions": ("add_recording_batch create_session delete_recording delete_session"),
    "sleep": (
        "circadian_recommend create_tmr_plan delete_tmr_plan evaluate_tmr_gate "
        "get_circadian list_dreams list_tmr_plans log_tmr_recall render_sleep_audio "
        "send_cue set_circadian sleep_stages start_dream start_sleep stop_dream "
        "stop_sleep update_stage"
    ),
    "therapy": (
        "analyze_text end_session get_affirmation get_assessment get_cognitive_reframe "
        "get_crisis_resources get_exercise get_journaling_prompt get_meditation_script "
        "list_assessments list_exercise_categories list_exercises list_frameworks "
        "log_mood score_assessment send_message start_session update_profile"
    ),
    "therapycompat": (
        "analyze_emotional_text analyze_with_biometrics create_mood_entry "
        "end_therapy_session generate_affirmation generate_cognitive_reframe "
        "generate_journaling_prompt generate_meditation_script get_assessment "
        "get_crisis_resources get_exercise get_session_messages get_therapy_session "
        "get_therapy_status get_user_session_history list_affirmation_categories "
        "list_assessments list_cognitive_distortions list_exercise_categories "
        "list_exercises list_journaling_categories list_meditation_themes "
        "list_therapy_frameworks score_assessment send_therapy_message "
        "start_therapy_session update_user_therapy_profile"
    ),
    "thetagamma": (
        "calc_optimal_gamma get_cognitive_targets get_coupling_modes "
        "get_theta_gamma_protocol_for_goal get_theta_gamma_protocols "
        "personalise_theta_gamma_protocol start_theta_gamma_session"
    ),
    "vibranaentrainmentcompat": (
        "configure_sync get_frequency_bands get_recommended_settings process_feedback "
        "sync_from_audio sync_from_audio_biometric"
    ),
    "voiceai": (
        "analyze_voice generate_soundscape soundscape_types update_twin update_twin_for_user"
    ),
    "wearablescompat.apple_watch": (
        "connect_simulated_watch get_devices push_healthkit_data "
        "register_device start_watch_session"
    ),
    "wearablescompat.terra": (
        "connect_terra_simulated disconnect_terra_user generate_terra_widget "
        "get_terra_connected_users get_terra_providers get_terra_status "
        "handle_terra_webhook"
    ),
    "webxrcompat": (
        "get_session_visualization get_webxr_session "
        "create_webxr_room create_webxr_session delete_webxr_session get_webxr_room "
        "join_webxr_room leave_webxr_room list_environments record_biometrics "
        "record_eye record_hand record_pose start_webxr_session stop_webxr_session "
        "webxr_status"
    ),
    "wellnessai": (
        "available_goals list_interventions model_info prediction_types record_batch "
        "record_data risk_types"
    ),
    "wellnessaicompat.routes": (
        "get_available_goals get_intervention_library get_model_features get_model_info "
        "get_prediction_types get_risk_types record_batch_data record_wellness_data"
    ),
    "xrcompat": (
        "add_audio_source configure_spatial_audio create_social_room end_xr_session "
        "get_environment join_social_room list_environments record_eye_tracking "
        "start_xr_session xr_status"
    ),
}
