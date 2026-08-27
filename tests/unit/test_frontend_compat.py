# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frontend Compat Middleware Tests
"""Tests for the URL-rewriting middleware that bridges SvelteKit frontend
URL patterns to the FastAPI backend routes."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from starlette.types import Message, Scope

from fluctara.middleware.frontend_compat import _RULES, FrontendCompatMiddleware


def _rewrite(path: str) -> str:
    """Apply rewrite rules and return the rewritten path (or original)."""
    for pattern, replacement in _RULES:
        new = pattern.sub(replacement, path)
        if new != path:
            return new
    return path


# ── Positive rewrites: frontend URL → backend URL ────────────────────


class TestAnalyticsRewrites:
    def test_history_with_uid(self) -> None:
        assert _rewrite("/api/v1/analytics/history/abc123") == "/api/v1/analytics/history"

    def test_goals_uid_goal_id(self) -> None:
        assert _rewrite("/api/v1/analytics/goals/uid1/gid1") == "/api/v1/analytics/goals/gid1"

    def test_insights_dismiss(self) -> None:
        assert (
            _rewrite("/api/v1/analytics/insights/uid1/ins1/dismiss")
            == "/api/v1/analytics/insights/ins1/dismiss"
        )

    def test_history_no_uid_preserved(self) -> None:
        assert _rewrite("/api/v1/analytics/history") == "/api/v1/analytics/history"


class TestBillingRewrites:
    def test_subscription(self) -> None:
        assert _rewrite("/api/v1/billing/subscription/user1") == "/api/v1/billing/subscription"

    def test_subscription_cancel_preserved(self) -> None:
        assert (
            _rewrite("/api/v1/billing/subscription/cancel") == "/api/v1/billing/subscription/cancel"
        )

    def test_tier(self) -> None:
        assert _rewrite("/api/v1/billing/tier/user1") == "/api/v1/billing/tier"

    def test_invoices(self) -> None:
        assert _rewrite("/api/v1/billing/invoices/user1") == "/api/v1/billing/invoices"


class TestNotificationsRewrites:
    def test_list(self) -> None:
        assert _rewrite("/api/v1/notifications/user1") == "/api/v1/notifications"

    def test_unread_count(self) -> None:
        assert (
            _rewrite("/api/v1/notifications/user1/unread_count")
            == "/api/v1/notifications/unread_count"
        )

    def test_read_all(self) -> None:
        assert _rewrite("/api/v1/notifications/user1/read_all") == "/api/v1/notifications/read_all"

    def test_templates_preserved(self) -> None:
        assert _rewrite("/api/v1/notifications/templates") == "/api/v1/notifications/templates"

    def test_rules_preserved(self) -> None:
        assert _rewrite("/api/v1/notifications/rules") == "/api/v1/notifications/rules"

    def test_preferences_preserved(self) -> None:
        assert _rewrite("/api/v1/notifications/preferences") == "/api/v1/notifications/preferences"

    def test_send_preserved(self) -> None:
        assert _rewrite("/api/v1/notifications/send") == "/api/v1/notifications/send"


class TestSleepRewrites:
    def test_circadian(self) -> None:
        assert _rewrite("/api/v1/sleep/circadian/user1") == "/api/v1/sleep/circadian"

    def test_circadian_recommend(self) -> None:
        assert (
            _rewrite("/api/v1/sleep/circadian/user1/recommend")
            == "/api/v1/sleep/circadian/recommend"
        )

    def test_circadian_profile_preserved(self) -> None:
        assert _rewrite("/api/v1/sleep/circadian/profile") == "/api/v1/sleep/circadian/profile"


class TestTherapyRewrites:
    def test_mood_entries(self) -> None:
        assert _rewrite("/api/v1/therapy/mood/entries/u1") == "/api/v1/therapy/mood/entries"

    def test_mood_summary(self) -> None:
        assert _rewrite("/api/v1/therapy/mood/summary/u1") == "/api/v1/therapy/mood/summary"

    def test_profile(self) -> None:
        assert _rewrite("/api/v1/therapy/profile/u1") == "/api/v1/therapy/profile"

    def test_assessment_progress(self) -> None:
        assert (
            _rewrite("/api/v1/therapy/assessments/phq9/progress/u1")
            == "/api/v1/therapy/assessments/phq9/progress"
        )


class TestGamificationRewrites:
    def test_progress(self) -> None:
        assert _rewrite("/api/v1/gamification/progress/u1") == "/api/v1/gamification/progress"

    def test_achievements_user(self) -> None:
        assert (
            _rewrite("/api/v1/gamification/achievements/user/u1")
            == "/api/v1/gamification/achievements/user"
        )

    def test_leaderboard_friends(self) -> None:
        assert (
            _rewrite("/api/v1/gamification/leaderboard/friends/u1")
            == "/api/v1/gamification/leaderboard/friends"
        )

    def test_summary(self) -> None:
        assert _rewrite("/api/v1/gamification/summary/u1") == "/api/v1/gamification/summary"


class TestTemporalRewrites:
    @pytest.mark.parametrize("sub", ["patterns", "rhythms", "optimal", "forecast"])
    def test_temporal_uid_strip(self, sub: str) -> None:
        assert _rewrite(f"/api/v1/temporal/{sub}/user1") == f"/api/v1/temporal/{sub}"


class TestPersonalisationRewrites:
    @pytest.mark.parametrize(
        "sub", ["profile", "recommend", "preferences", "validate", "personalize"]
    )
    def test_uid_strip(self, sub: str) -> None:
        assert _rewrite(f"/api/v1/personalization/{sub}/user1") == f"/api/v1/personalization/{sub}"


class TestPrivacyRewrites:
    def test_consent(self) -> None:
        assert _rewrite("/api/v1/privacy/consent/user1") == "/api/v1/privacy/consent"

    def test_consent_withdraw(self) -> None:
        assert (
            _rewrite("/api/v1/privacy/consent/user1/withdraw/marketing")
            == "/api/v1/privacy/consent/withdraw/marketing"
        )

    def test_consent_withdraw_static_preserved(self) -> None:
        assert (
            _rewrite("/api/v1/privacy/consent/withdraw/marketing")
            == "/api/v1/privacy/consent/withdraw/marketing"
        )

    def test_export(self) -> None:
        assert _rewrite("/api/v1/privacy/export/user1") == "/api/v1/privacy/export"

    def test_audit(self) -> None:
        assert _rewrite("/api/v1/privacy/audit/user1") == "/api/v1/privacy/audit"


class TestDataCollectionRewrites:
    def test_user(self) -> None:
        assert _rewrite("/api/v1/data/user/user1") == "/api/v1/data/export"

    def test_export(self) -> None:
        assert _rewrite("/api/v1/data/export/user1") == "/api/v1/data/export"

    def test_consent(self) -> None:
        assert _rewrite("/api/v1/data/consent/user1") == "/api/v1/data/consent"

    def test_consent_check(self) -> None:
        assert (
            _rewrite("/api/v1/data/consent/user1/check/analytics")
            == "/api/v1/data/consent/check/analytics"
        )

    def test_outcomes(self) -> None:
        assert _rewrite("/api/v1/data/outcomes/user1") == "/api/v1/data/outcomes"

    def test_reports(self) -> None:
        assert _rewrite("/api/v1/data/reports/user1") == "/api/v1/data/reports"

    def test_grant_preserved(self) -> None:
        assert _rewrite("/api/v1/data/consent/grant") == "/api/v1/data/consent/grant"

    def test_revoke_preserved(self) -> None:
        assert _rewrite("/api/v1/data/consent/revoke") == "/api/v1/data/consent/revoke"


class TestDiscoveryRewrites:
    def test_insights(self) -> None:
        assert _rewrite("/api/v1/discovery/insights/user1") == "/api/v1/discovery/insights"

    def test_dose(self) -> None:
        assert _rewrite("/api/v1/discovery/dose/user1") == "/api/v1/discovery/dose"

    def test_dose_timing(self) -> None:
        assert (
            _rewrite("/api/v1/discovery/dose/user1/optimal-timing")
            == "/api/v1/discovery/dose/prior-timing"
        )
        assert (
            _rewrite("/api/v1/discovery/dose/prior-timing") == "/api/v1/discovery/dose/prior-timing"
        )


class TestAdvancedAiRewrites:
    def test_biorhythm(self) -> None:
        assert _rewrite("/api/v1/advancedai/biorhythm/user1") == "/api/v1/advancedai/biorhythm"

    def test_biorhythm_forecast(self) -> None:
        assert (
            _rewrite("/api/v1/advancedai/biorhythm/user1/forecast")
            == "/api/v1/advancedai/biorhythm/forecast"
        )

    def test_set_birthdate_preserved(self) -> None:
        assert (
            _rewrite("/api/v1/advancedai/biorhythm/set-birthdate")
            == "/api/v1/advancedai/biorhythm/set-birthdate"
        )

    def test_learn_patterns(self) -> None:
        assert (
            _rewrite("/api/v1/advancedai/learn/patterns/user1")
            == "/api/v1/advancedai/learn/patterns"
        )


class TestMiscRewrites:
    def test_voiceai_history(self) -> None:
        assert _rewrite("/api/v1/voiceai/voice/history/u1") == "/api/v1/voiceai/voice/history"

    def test_genus_results(self) -> None:
        assert _rewrite("/api/v1/genus/results/u1") == "/api/v1/genus/results"

    def test_protocolgen_recommendations(self) -> None:
        assert (
            _rewrite("/api/v1/protocolgen/recommendations/u1")
            == "/api/v1/protocolgen/recommendations"
        )

    def test_community_profiles(self) -> None:
        assert _rewrite("/api/v1/community/profiles/user1") == "/api/v1/community/profiles"

    def test_community_follow_preserved(self) -> None:
        assert _rewrite("/api/v1/community/profiles/follow") == "/api/v1/community/profiles/follow"

    def test_community_unfollow_preserved(self) -> None:
        assert (
            _rewrite("/api/v1/community/profiles/unfollow") == "/api/v1/community/profiles/unfollow"
        )

    def test_sync_backups(self) -> None:
        assert _rewrite("/api/v1/sync/backups/u1") == "/api/v1/sync/backups"

    def test_marketplace_installs(self) -> None:
        assert _rewrite("/api/v1/marketplace/installs/u1") == "/api/v1/marketplace/installs"


# ── Negative tests: paths that must NOT be rewritten ─────────────────


class TestNoRewrite:
    """These paths should pass through unchanged."""

    @pytest.mark.parametrize(
        "path",
        [
            "/health",
            "/api/v1/auth/login",
            "/api/v1/entrainment/protocols",
            "/api/v1/gamification/levels",
            "/api/v1/notifications/templates",
            "/api/v1/analytics/metrics",
            "/api/v1/billing/mode",
            "/api/v1/sleep/stages",
            "/api/v1/therapy/frameworks",
        ],
    )
    def test_no_rewrite(self, path: str) -> None:
        assert _rewrite(path) == path


# ── Rule count sanity ────────────────────────────────────────────────


def test_rule_count() -> None:
    """Ensure we have the expected number of rewrite rules."""
    assert len(_RULES) >= 50, f"Expected >=50 rules, got {len(_RULES)}"


def _run_middleware(scope: Scope) -> Scope:
    received: list[Scope] = []

    async def downstream(forwarded: Scope, receive: Any, send: Any) -> None:
        received.append(forwarded)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        return None

    asyncio.run(FrontendCompatMiddleware(downstream)(scope, receive, send))
    return received[0]


class TestAsgiMiddleware:
    """Exercise the public ASGI surface, including scope-copy boundaries."""

    def test_rewrite_updates_path_and_raw_path(self) -> None:
        original: Scope = {
            "type": "http",
            "path": "/api/v1/discovery/dose/user-1/optimal-timing",
            "raw_path": b"/api/v1/discovery/dose/user-1/optimal-timing",
        }
        forwarded = _run_middleware(original)

        assert forwarded["path"] == "/api/v1/discovery/dose/prior-timing"
        assert forwarded["raw_path"] == b"/api/v1/discovery/dose/prior-timing"
        assert original["path"] == "/api/v1/discovery/dose/user-1/optimal-timing"

    def test_rewrite_without_raw_path(self) -> None:
        forwarded = _run_middleware({"type": "http", "path": "/api/v1/discovery/dose/user-1"})
        assert forwarded["path"] == "/api/v1/discovery/dose"
        assert "raw_path" not in forwarded

    def test_http_without_match_passes_through(self) -> None:
        scope: Scope = {"type": "http", "path": "/health"}
        assert _run_middleware(scope) is scope

    def test_non_http_scope_passes_through(self) -> None:
        scope: Scope = {"type": "lifespan"}
        assert _run_middleware(scope) is scope
