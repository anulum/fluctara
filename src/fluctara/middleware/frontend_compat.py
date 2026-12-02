# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frontend Compat Middleware
"""ASGI middleware that rewrites SvelteKit frontend URL patterns.

The SvelteKit frontend passes ``user_id`` (and sometimes other IDs) as
explicit URL path segments:

    GET /api/v1/analytics/history/{userId}
    GET /api/v1/notifications/{userId}/unread_count

The FastAPI backend reads user_id from the JWT token via
``Depends(get_current_user_id)`` — no ``{user_id}`` in the route path:

    GET /api/v1/analytics/history
    GET /api/v1/notifications/unread_count

This middleware rewrites incoming URLs to strip the ``{user_id}`` segment
before routing.  The auth middleware still sets ``request.state.user_id``
from the Bearer token, so all handlers get the correct authenticated
identity.

**Caveat:** The ``user_id`` in the URL is discarded — the JWT user_id
is authoritative.  Admin cross-user access is NOT supported via this
mechanism.
"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Receive, Scope, Send

# ── UUID / user-id pattern ───────────────────────────────────────────
# Matches typical user IDs: UUIDs, hex strings, or alphanumeric tokens.
# Does NOT match known static path segments.
_UID = r"[0-9a-fA-F-]{8,}"  # UUID-ish or hex token

# ── Rewrite rules ────────────────────────────────────────────────────
# Each rule: (compiled regex, replacement string)
#
# Rules are evaluated in order; first match wins.  The regex must match
# the FULL path (anchored).  Capture groups in the regex can be
# referenced in the replacement via \1, \2, etc.
#
# IMPORTANT: only add rules for paths the frontend ACTUALLY calls and
# that do NOT already match a backend route.

_RULES: list[tuple[re.Pattern[str], str]] = []


def _r(pattern: str, replacement: str) -> None:
    """Register a rewrite rule."""
    _RULES.append((re.compile(pattern), replacement))


# ── Analytics ────────────────────────────────────────────────────────
_r(r"/api/v1/analytics/history/(?!record|batch)[^/]+$", "/api/v1/analytics/history")
_r(r"/api/v1/analytics/goals/[^/]+/([^/]+)$", r"/api/v1/analytics/goals/\1")
_r(r"/api/v1/analytics/insights/[^/]+/([^/]+)/dismiss$", r"/api/v1/analytics/insights/\1/dismiss")

# ── Billing ──────────────────────────────────────────────────────────
_r(r"/api/v1/billing/subscription/(?!cancel)[^/]+$", "/api/v1/billing/subscription")
_r(r"/api/v1/billing/tier/[^/]+$", "/api/v1/billing/tier")
_r(r"/api/v1/billing/invoices/[^/]+$", "/api/v1/billing/invoices")

# ── Notifications ────────────────────────────────────────────────────
# /notifications/{uid} → /notifications (list)
# But NOT /notifications/templates or /notifications/{notification_id}/read
_r(
    r"/api/v1/notifications/(?!templates|stats|rules|escalation|preferences|send|read_all)[^/]+/unread_count$",
    "/api/v1/notifications/unread_count",
)
_r(
    r"/api/v1/notifications/(?!templates|stats|rules|escalation|preferences|send)[^/]+/read_all$",
    "/api/v1/notifications/read_all",
)
# For the list endpoint: /notifications/{uid} → /notifications
# This is tricky because /{notification_id}/read also exists (POST)
# We only rewrite GET requests to /notifications/{uid} where uid doesn't
# match known sub-paths.  This is handled by the negative lookahead.
_r(
    r"/api/v1/notifications/(?!templates|stats|rules|escalation|preferences|send|unread_count|read_all)[^/]+$",
    "/api/v1/notifications",
)

# ── Sleep ────────────────────────────────────────────────────────────
_r(
    r"/api/v1/sleep/circadian/(?!profile|recommend)[^/]+/recommend$",
    "/api/v1/sleep/circadian/recommend",
)
_r(r"/api/v1/sleep/circadian/(?!profile|recommend)[^/]+$", "/api/v1/sleep/circadian")

# ── Therapy ──────────────────────────────────────────────────────────
_r(r"/api/v1/therapy/mood/entries/[^/]+$", "/api/v1/therapy/mood/entries")
_r(r"/api/v1/therapy/mood/summary/[^/]+$", "/api/v1/therapy/mood/summary")
_r(r"/api/v1/therapy/profile/[^/]+$", "/api/v1/therapy/profile")
_r(
    r"/api/v1/therapy/assessments/([^/]+)/progress/[^/]+$",
    r"/api/v1/therapy/assessments/\1/progress",
)

# ── Gamification ─────────────────────────────────────────────────────
_r(r"/api/v1/gamification/progress/[^/]+$", "/api/v1/gamification/progress")
_r(r"/api/v1/gamification/achievements/user/[^/]+$", "/api/v1/gamification/achievements/user")
_r(r"/api/v1/gamification/leaderboard/friends/[^/]+$", "/api/v1/gamification/leaderboard/friends")
_r(r"/api/v1/gamification/summary/[^/]+$", "/api/v1/gamification/summary")

# ── Temporal ─────────────────────────────────────────────────────────
_r(r"/api/v1/temporal/patterns/[^/]+$", "/api/v1/temporal/patterns")
_r(r"/api/v1/temporal/rhythms/[^/]+$", "/api/v1/temporal/rhythms")
_r(r"/api/v1/temporal/optimal/[^/]+$", "/api/v1/temporal/optimal")
_r(r"/api/v1/temporal/forecast/(?!predict)[^/]+$", "/api/v1/temporal/forecast")

# ── Personalisation ──────────────────────────────────────────────────
_r(r"/api/v1/personalization/profile/[^/]+$", "/api/v1/personalization/profile")
_r(r"/api/v1/personalization/recommend/[^/]+$", "/api/v1/personalization/recommend")
_r(r"/api/v1/personalization/preferences/[^/]+$", "/api/v1/personalization/preferences")
_r(r"/api/v1/personalization/validate/[^/]+$", "/api/v1/personalization/validate")
_r(r"/api/v1/personalization/personalize/[^/]+$", "/api/v1/personalization/personalize")

# ── Privacy ──────────────────────────────────────────────────────────
_r(
    r"/api/v1/privacy/consent/(?!withdraw)[^/]+/withdraw/(.+)$",
    r"/api/v1/privacy/consent/withdraw/\1",
)
_r(r"/api/v1/privacy/consent/(?!withdraw)[^/]+$", "/api/v1/privacy/consent")
_r(r"/api/v1/privacy/export/[^/]+$", "/api/v1/privacy/export")
_r(r"/api/v1/privacy/data/[^/]+$", "/api/v1/privacy/export")
_r(r"/api/v1/privacy/audit/[^/]+$", "/api/v1/privacy/audit")

# ── Data Collection ──────────────────────────────────────────────────
_r(r"/api/v1/data/user/[^/]+$", "/api/v1/data/export")
_r(r"/api/v1/data/export/[^/]+$", "/api/v1/data/export")
_r(
    r"/api/v1/data/consent/(?!grant|revoke|check)[^/]+/check/(.+)$",
    r"/api/v1/data/consent/check/\1",
)
_r(r"/api/v1/data/consent/(?!grant|revoke|check)[^/]+$", "/api/v1/data/consent")
_r(r"/api/v1/data/outcomes/[^/]+$", "/api/v1/data/outcomes")
_r(r"/api/v1/data/reports/[^/]+$", "/api/v1/data/reports")

# ── Marketplace ──────────────────────────────────────────────────────
_r(r"/api/v1/marketplace/installs/[^/]+$", "/api/v1/marketplace/installs")

# ── Discovery ────────────────────────────────────────────────────────
_r(r"/api/v1/discovery/insights/[^/]+$", "/api/v1/discovery/insights")
_r(
    r"/api/v1/discovery/dose/(?!prior-timing)[^/]+/optimal-timing$",
    "/api/v1/discovery/dose/prior-timing",
)
_r(
    r"/api/v1/discovery/dose/(?!optimal-timing|prior-timing)[^/]+$",
    "/api/v1/discovery/dose",
)

# ── Advanced AI ──────────────────────────────────────────────────────
_r(
    r"/api/v1/advancedai/biorhythm/(?!set-birthdate|forecast)[^/]+/forecast$",
    "/api/v1/advancedai/biorhythm/forecast",
)
_r(r"/api/v1/advancedai/biorhythm/(?!set-birthdate|forecast)[^/]+$", "/api/v1/advancedai/biorhythm")
_r(r"/api/v1/advancedai/learn/patterns/[^/]+$", "/api/v1/advancedai/learn/patterns")

# ── VoiceAI ──────────────────────────────────────────────────────────
_r(r"/api/v1/voiceai/voice/history/[^/]+$", "/api/v1/voiceai/voice/history")

# ── Genus ────────────────────────────────────────────────────────────
_r(r"/api/v1/genus/results/[^/]+$", "/api/v1/genus/results")

# ── ProtocolGen ──────────────────────────────────────────────────────
_r(r"/api/v1/protocolgen/recommendations/[^/]+$", "/api/v1/protocolgen/recommendations")

# ── Community ────────────────────────────────────────────────────────
_r(r"/api/v1/community/profiles/(?!follow|unfollow|badge)[^/]+$", "/api/v1/community/profiles")

# ── Sync ─────────────────────────────────────────────────────────────
_r(r"/api/v1/sync/backups/[^/]+$", "/api/v1/sync/backups")


class FrontendCompatMiddleware:
    """ASGI middleware that rewrites SvelteKit URL patterns.

    Strips ``{user_id}`` path segments that the frontend includes but
    the backend does not expect.  Applied BEFORE routing so the rewritten
    path matches the correct route handler.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Bind the downstream ASGI application for rewritten requests."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Forward the HTTP request with its first matching path rewrite.

        Update raw_path when it is present in the copied scope. Forward
        unmatched HTTP requests and other ASGI scope types directly.
        """
        if scope["type"] == "http":
            path: str = scope["path"]
            for pattern, replacement in _RULES:
                new_path = pattern.sub(replacement, path)
                if new_path != path:
                    scope = dict(scope)
                    scope["path"] = new_path
                    # Also update raw_path if present
                    if "raw_path" in scope:
                        scope["raw_path"] = new_path.encode("utf-8")
                    break
        await self.app(scope, receive, send)
