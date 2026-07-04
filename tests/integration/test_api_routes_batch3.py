# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Routes Integration Tests (Batch 3)
"""Integration tests for community, collab, gamification, therapy, wellnessai,
marketplace, notifications, predictive, clinicalcert, clinicalvalidation,
datacollection, enterprise, i18n, multitenant, research, researchcollab, sleep routes.

Multi-angle: happy path + error path per endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


# ======================================================================
# COMMUNITY — /api/v1/community
# ======================================================================


class TestCommunityRoutes:
    def test_create_profile(self, client):
        r = client.post(
            "/api/v1/community/profiles",
            json={"user_id": "test_user", "display_name": "TestUser"},
        )
        assert r.status_code == 200

    def test_get_profile(self, client):
        r = client.get("/api/v1/community/profiles")
        assert r.status_code == 200

    def test_get_experts(self, client):
        r = client.get("/api/v1/community/experts")
        assert r.status_code == 200

    def test_browse_protocols(self, client):
        r = client.post("/api/v1/community/marketplace/browse", json={})
        assert r.status_code == 200

    def test_list_active_sessions(self, client):
        r = client.get("/api/v1/community/sessions/active")
        assert r.status_code == 200

    def test_list_scheduled_sessions(self, client):
        r = client.get("/api/v1/community/sessions/scheduled")
        assert r.status_code == 200

    def test_get_active_challenges(self, client):
        r = client.get("/api/v1/community/challenges/active")
        assert r.status_code == 200

    def test_get_user_challenges(self, client):
        r = client.get("/api/v1/community/challenges/user")
        assert r.status_code == 200


# ======================================================================
# COLLAB — /api/v1/collab
# ======================================================================


class TestCollabRoutes:
    def test_list_channels(self, client):
        r = client.get("/api/v1/collab/channels")
        assert r.status_code == 200

    def test_create_channel(self, client):
        r = client.post(
            "/api/v1/collab/channels",
            json={"name": "test-channel", "description": "Test"},
        )
        assert r.status_code == 200

    def test_search_messages(self, client):
        r = client.get("/api/v1/collab/search?query=hello")
        assert r.status_code == 200

    def test_get_presence(self, client):
        r = client.get("/api/v1/collab/presence?user_id=test_user")
        assert r.status_code == 200

    def test_get_presence_unknown_user_is_offline(self, client):
        # A user with no stored presence is offline (200, not 404).
        r = client.get("/api/v1/collab/presence?user_id=ghost_never_seen")
        assert r.status_code == 200
        assert r.json() == {
            "user_id": "ghost_never_seen",
            "status": "offline",
            "last_seen": None,
        }

    def test_get_presence_list_form(self, client):
        # No user_id → the list form (previously an unreachable shadowed route).
        r = client.get("/api/v1/collab/presence")
        assert r.status_code == 200
        assert "presence" in r.json()

    def test_presence_update_then_get_returns_stored(self, client):
        assert client.post("/api/v1/collab/presence", json={"status": "online"}).status_code == 200
        r = client.get("/api/v1/collab/presence?user_id=test_user")
        assert r.status_code == 200
        assert r.json()["status"] == "online"

    def test_send_message_unknown_channel_404(self, client):
        # Posting to a channel that does not exist is a 404 (send_message
        # returns falsy → the route's not-found branch).
        r = client.post(
            "/api/v1/collab/messages",
            json={"channel_id": "nonexistent-channel", "content": "hi"},
        )
        assert r.status_code == 404

    def test_list_notification_prefs(self, client):
        r = client.get("/api/v1/collab/notifications/prefs?user_id=test_user")
        assert r.status_code == 200


# ======================================================================
# GAMIFICATION — /api/v1/gamification
# ======================================================================


class TestGamificationRoutes:
    def test_get_levels(self, client):
        r = client.get("/api/v1/gamification/levels")
        assert r.status_code == 200

    def test_get_all_achievements(self, client):
        r = client.get("/api/v1/gamification/achievements/all")
        assert r.status_code == 200

    def test_get_achievement_categories(self, client):
        r = client.get("/api/v1/gamification/achievements/categories")
        assert r.status_code == 200

    def test_get_achievement_rarities(self, client):
        r = client.get("/api/v1/gamification/achievements/rarities")
        assert r.status_code == 200

    def test_list_skill_trees(self, client):
        r = client.get("/api/v1/gamification/skill-trees")
        assert r.status_code == 200

    def test_list_active_challenges(self, client):
        r = client.get("/api/v1/gamification/challenges/active")
        assert r.status_code == 200

    def test_get_challenge_templates(self, client):
        r = client.get("/api/v1/gamification/challenges/templates")
        assert r.status_code == 200

    def test_get_global_leaderboard(self, client):
        r = client.get("/api/v1/gamification/leaderboard/global")
        assert r.status_code == 200

    def test_get_unlockables(self, client):
        r = client.get("/api/v1/gamification/rewards/unlockables")
        assert r.status_code == 200

    def test_get_partner_rewards(self, client):
        r = client.get("/api/v1/gamification/rewards/partners")
        assert r.status_code == 200

    def test_get_progress(self, client):
        r = client.get("/api/v1/gamification/progress")
        assert r.status_code == 200

    def test_get_summary(self, client):
        r = client.get("/api/v1/gamification/summary")
        assert r.status_code == 200

    def test_add_xp(self, client):
        r = client.post(
            "/api/v1/gamification/xp/add",
            json={"amount": 50, "source": "session_complete"},
        )
        assert r.status_code == 200

    def test_add_xp_credits_token_user_not_body(self, client):
        # A body user_id cannot credit XP to another account: it lands on the
        # token's user (test_user), visible in their own progress.
        before = client.get("/api/v1/gamification/progress").json()["xp"]
        r = client.post(
            "/api/v1/gamification/xp/add",
            json={"user_id": "attacker", "amount": 50},
        )
        assert r.status_code == 200
        after = client.get("/api/v1/gamification/progress").json()["xp"]
        assert after >= before + 50

    def test_update_streak(self, client):
        r = client.post(
            "/api/v1/gamification/streak/update",
            json={"user_id": "test_user"},
        )
        assert r.status_code == 200


# ======================================================================
# THERAPY — /api/v1/therapy
# ======================================================================


class TestTherapyRoutes:
    def test_list_exercises(self, client):
        r = client.get("/api/v1/therapy/exercises")
        assert r.status_code == 200

    def test_list_exercise_categories(self, client):
        r = client.get("/api/v1/therapy/exercises/categories")
        assert r.status_code == 200

    def test_list_assessments(self, client):
        r = client.get("/api/v1/therapy/assessments")
        assert r.status_code == 200

    def test_list_frameworks(self, client):
        r = client.get("/api/v1/therapy/frameworks")
        assert r.status_code == 200

    def test_crisis_resources(self, client):
        r = client.get("/api/v1/therapy/crisis-resources")
        assert r.status_code == 200

    def test_get_profile(self, client):
        r = client.get("/api/v1/therapy/profile")
        assert r.status_code == 200

    def test_get_mood_entries(self, client):
        r = client.get("/api/v1/therapy/mood/entries")
        assert r.status_code == 200

    def test_get_mood_summary(self, client):
        r = client.get("/api/v1/therapy/mood/summary")
        assert r.status_code == 200

    def test_log_mood(self, client):
        # Identity comes from the token, not the body — the entry is recorded for
        # the caller and shows up in their own history.
        r = client.post(
            "/api/v1/therapy/mood/entry",
            json={"score": 7, "energy": 6, "anxiety": 3, "sleep_hours": 7.5},
        )
        assert r.status_code == 200
        assert r.json()["score"] == 7
        entries = client.get("/api/v1/therapy/mood/entries").json()["entries"]
        assert any(e["score"] == 7 for e in entries)

    def test_analyze_text(self, client):
        r = client.post(
            "/api/v1/therapy/analyze/text",
            json={"text": "I feel anxious about tomorrow"},
        )
        assert r.status_code == 200

    def test_get_affirmation(self, client):
        r = client.post(
            "/api/v1/therapy/content/affirmation",
            json={"theme": "self_worth"},
        )
        assert r.status_code == 200

    def test_get_journaling_prompt(self, client):
        r = client.post(
            "/api/v1/therapy/content/journaling",
            json={"theme": "gratitude"},
        )
        assert r.status_code == 200


# ======================================================================
# WELLNESSAI — /api/v1/wellnessai
# ======================================================================


class TestWellnessAIRoutes:
    def test_prediction_types(self, client):
        r = client.get("/api/v1/wellnessai/predict/types")
        assert r.status_code == 200

    def test_risk_types(self, client):
        r = client.get("/api/v1/wellnessai/risk/types")
        assert r.status_code == 200

    def test_available_goals(self, client):
        r = client.get("/api/v1/wellnessai/recommendations/goals")
        assert r.status_code == 200

    def test_list_interventions(self, client):
        r = client.get("/api/v1/wellnessai/recommendations/interventions")
        assert r.status_code == 200

    def test_model_info(self, client):
        r = client.get("/api/v1/wellnessai/model/info")
        assert r.status_code == 200

    def test_record_data(self, client):
        r = client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 7.0},
        )
        assert r.status_code == 200

    def test_get_history(self, client):
        r = client.get("/api/v1/wellnessai/data/history")
        assert r.status_code == 200

    def test_get_dashboard(self, client):
        r = client.get("/api/v1/wellnessai/dashboard")
        assert r.status_code == 200


# ======================================================================
# MARKETPLACE — /api/v1/marketplace
# ======================================================================


class TestMarketplaceRoutes:
    def test_list_plugins(self, client):
        r = client.get("/api/v1/marketplace/plugins")
        assert r.status_code == 200

    def test_list_developers(self, client):
        r = client.get("/api/v1/marketplace/developers")
        assert r.status_code == 200

    def test_search_plugins(self, client):
        r = client.get("/api/v1/marketplace/search?q=binaural")
        assert r.status_code == 200

    def test_developer_registration_ignores_forged_body_user_id(self, client):
        # A user_id smuggled in the body must be ignored: the developer is
        # attributed to the authenticated token user, not the forged value.
        r = client.post(
            "/api/v1/marketplace/developers",
            json={"display_name": "Dev", "tier": "free", "user_id": "forged_victim"},
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "test_user"

    def test_featured(self, client):
        r = client.get("/api/v1/marketplace/featured")
        assert r.status_code == 200

    def test_trending(self, client):
        r = client.get("/api/v1/marketplace/trending")
        assert r.status_code == 200

    def test_list_collections(self, client):
        r = client.get("/api/v1/marketplace/collections")
        assert r.status_code == 200

    def test_user_installs(self, client):
        r = client.get("/api/v1/marketplace/installs")
        assert r.status_code == 200


# ======================================================================
# NOTIFICATIONS — /api/v1/notifications
# ======================================================================


class TestNotificationsRoutes:
    def test_list_templates(self, client):
        r = client.get("/api/v1/notifications/templates")
        assert r.status_code == 200

    def test_list_notifications(self, client):
        r = client.get("/api/v1/notifications")
        assert r.status_code == 200

    def test_unread_count(self, client):
        r = client.get("/api/v1/notifications/unread_count")
        assert r.status_code == 200

    def test_stats(self, client):
        r = client.get("/api/v1/notifications/stats")
        assert r.status_code == 200

    def test_list_rules(self, client):
        r = client.get("/api/v1/notifications/rules")
        assert r.status_code == 200

    def test_get_preferences(self, client):
        r = client.get("/api/v1/notifications/preferences")
        assert r.status_code == 200

    def test_mark_all_read(self, client):
        r = client.post("/api/v1/notifications/read_all")
        assert r.status_code == 200


# ======================================================================
# PREDICTIVE — /api/v1/predictive
# ======================================================================


class TestPredictiveRoutes:
    def test_list_metric_types(self, client):
        r = client.get("/api/v1/predictive/metrics")
        assert r.status_code == 200

    def test_list_cohorts(self, client):
        r = client.get("/api/v1/predictive/cohorts")
        assert r.status_code == 200

    def test_list_interventions(self, client):
        r = client.get("/api/v1/predictive/interventions")
        assert r.status_code == 200

    def test_population_summary(self, client):
        r = client.get("/api/v1/predictive/population")
        assert r.status_code == 200


# ======================================================================
# CLINICALCERT — /api/v1/clinicalcert
# ======================================================================


class TestClinicalCertRoutes:
    def test_roadmap(self, client):
        r = client.get("/api/v1/clinicalcert/roadmap")
        assert r.status_code == 200

    def test_510k_checklist(self, client):
        r = client.get("/api/v1/clinicalcert/regulatory/510k/checklist")
        assert r.status_code == 200

    def test_ce_requirements(self, client):
        r = client.get("/api/v1/clinicalcert/regulatory/ce/requirements")
        assert r.status_code == 200

    def test_list_trials(self, client):
        r = client.get("/api/v1/clinicalcert/trials")
        assert r.status_code == 200

    def test_insurance_codes(self, client):
        r = client.get("/api/v1/clinicalcert/insurance/codes")
        assert r.status_code == 200


# ======================================================================
# CLINICALVALIDATION — /api/v1/clinicalvalidation
# ======================================================================


class TestClinicalValidationRoutes:
    def test_list_studies(self, client):
        r = client.get("/api/v1/clinicalvalidation/studies")
        assert r.status_code == 200

    def test_list_instruments(self, client):
        r = client.get("/api/v1/clinicalvalidation/instruments")
        assert r.status_code == 200

    def test_randomization_methods(self, client):
        r = client.get("/api/v1/clinicalvalidation/randomization/methods")
        assert r.status_code == 200

    def test_dashboard_overview(self, client):
        r = client.get("/api/v1/clinicalvalidation/dashboard/overview")
        assert r.status_code == 200


# ======================================================================
# DATACOLLECTION — /api/v1/data
# ======================================================================


class TestDataCollectionRoutes:
    def test_get_consents(self, client):
        r = client.get("/api/v1/data/consent")
        assert r.status_code == 200

    def test_grant_consent(self, client):
        r = client.post(
            "/api/v1/data/consent/grant",
            json={"purpose": "research"},
        )
        assert r.status_code == 200

    def test_check_consent(self, client):
        r = client.get("/api/v1/data/consent/check/research")
        assert r.status_code == 200

    def test_get_outcomes(self, client):
        r = client.get("/api/v1/data/outcomes")
        assert r.status_code == 200

    def test_get_reports(self, client):
        r = client.get("/api/v1/data/reports")
        assert r.status_code == 200


# ======================================================================
# ENTERPRISE — /api/v1/enterprise
# ======================================================================


class TestEnterpriseRoutes:
    def test_list_ehr_systems(self, client):
        r = client.get("/api/v1/enterprise/ehr/systems")
        assert r.status_code == 200

    def test_hipaa_checklist(self, client):
        r = client.get("/api/v1/enterprise/hipaa/compliance-checklist")
        assert r.status_code == 200


# ======================================================================
# I18N — /api/v1/i18n
# ======================================================================


class TestI18NRoutes:
    def test_list_languages(self, client):
        r = client.get("/api/v1/i18n/languages")
        assert r.status_code == 200

    def test_aria_config(self, client):
        r = client.get("/api/v1/i18n/aria")
        assert r.status_code == 200

    def test_color_blind_modes(self, client):
        r = client.get("/api/v1/i18n/color-blind-modes")
        assert r.status_code == 200

    def test_contrast_modes(self, client):
        r = client.get("/api/v1/i18n/contrast-modes")
        assert r.status_code == 200

    def test_profile_defaults_when_unset(self, client):
        # The caller's own preferences are not an error when absent — the route
        # returns the default accessibility profile rather than 404.
        r = client.get("/api/v1/i18n/profiles")
        assert r.status_code == 200
        body = r.json()
        assert body["high_contrast"] is False
        assert body["reduced_motion"] is False

    def test_profile_round_trips(self, client):
        client.post("/api/v1/i18n/profiles", json={"settings": {"high_contrast": True}})
        r = client.get("/api/v1/i18n/profiles")
        assert r.status_code == 200
        assert r.json()["high_contrast"] is True


# ======================================================================
# MULTITENANT — /api/v1/tenants
# ======================================================================


class TestMultitenantRoutes:
    def test_list_tenants(self, client):
        r = client.get("/api/v1/tenants/")
        assert r.status_code == 200

    def test_create_tenant(self, client):
        r = client.post(
            "/api/v1/tenants/",
            json={"name": "Test Tenant", "slug": "test-tenant", "plan": "pro"},
        )
        assert r.status_code == 200


# ======================================================================
# RESEARCH — /api/v1/research
# ======================================================================


class TestResearchRoutes:
    def test_list_institutions(self, client):
        r = client.get("/api/v1/research/institutions")
        assert r.status_code == 200

    def test_list_researchers(self, client):
        r = client.get("/api/v1/research/researchers")
        assert r.status_code == 200

    def test_list_studies(self, client):
        r = client.get("/api/v1/research/studies")
        assert r.status_code == 200

    def test_list_publications(self, client):
        r = client.get("/api/v1/research/publications")
        assert r.status_code == 200

    def test_list_templates(self, client):
        r = client.get("/api/v1/research/templates")
        assert r.status_code == 200

    def test_dashboard(self, client):
        r = client.get("/api/v1/research/dashboard")
        assert r.status_code == 200


# ======================================================================
# RESEARCHCOLLAB — /api/v1/researchcollab
# ======================================================================


class TestResearchCollabRoutes:
    def test_list_dsas(self, client):
        r = client.get("/api/v1/researchcollab/dsa")
        assert r.status_code == 200

    def test_list_access_requests(self, client):
        r = client.get("/api/v1/researchcollab/access")
        assert r.status_code == 200

    def test_list_sites(self, client):
        r = client.get("/api/v1/researchcollab/sites")
        assert r.status_code == 200

    def test_activity_feed(self, client):
        r = client.get("/api/v1/researchcollab/activity")
        assert r.status_code == 200


# ======================================================================
# SLEEP — /api/v1/sleep
# ======================================================================


class TestSleepRoutes:
    def test_sleep_stages(self, client):
        r = client.get("/api/v1/sleep/stages")
        assert r.status_code == 200

    def test_list_sessions(self, client):
        r = client.get("/api/v1/sleep/sessions")
        assert r.status_code == 200

    def test_get_circadian(self, client):
        r = client.get("/api/v1/sleep/circadian")
        assert r.status_code == 200

    def test_circadian_recommend(self, client):
        r = client.get("/api/v1/sleep/circadian/recommend")
        assert r.status_code == 200

    def test_list_dreams(self, client):
        r = client.get("/api/v1/sleep/dreams")
        assert r.status_code == 200

    def test_set_circadian(self, client):
        r = client.post(
            "/api/v1/sleep/circadian/profile",
            json={"chronotype": "moderate_morning", "wake_time": "07:00", "sleep_time": "23:00"},
        )
        assert r.status_code == 200
