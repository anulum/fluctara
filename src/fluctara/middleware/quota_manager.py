# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Quota Manager Middleware
"""Usage quota enforcement — per-user request/resource quotas by tier."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# Tier-based quotas: requests per day
TIER_QUOTAS: dict[str, int] = {
    "free": 10000,
    "premium": 10000,
    "pro": 50000,
    "enterprise": 500000,
}

# Resource-specific quotas per day
RESOURCE_QUOTAS: dict[str, dict[str, int]] = {
    "free": {"audio_generations": 100, "exports": 50, "sessions": 200},
    "premium": {"audio_generations": 500, "exports": 100, "sessions": 500},
    "pro": {"audio_generations": 2000, "exports": 500, "sessions": 1000},
    "enterprise": {"audio_generations": 10000, "exports": 1000, "sessions": 5000},
}

# Paths that consume per-process request quotas. Export units are not counted here:
# deliverable exports reserve durable units in fluctara.api.v1.export_accounting, and
# personal-data exports and reads never consume one.
RESOURCE_PATHS: dict[str, str] = {
    "/api/v1/sessions": "sessions",
    "/api/v1/entrainment/start": "sessions",
}


class QuotaManagerMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, default_tier: str = "free") -> None:
        super().__init__(app)
        self._default_tier = default_tier
        self._counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._reset_times: dict[str, float] = {}
        self._day_seconds = 86400
        self._last_sweep = 0.0

    def _sweep(self, now: float) -> None:
        """Evict counters for users not seen within two reset windows, so memory
        tracks active users rather than every user_id ever seen."""
        stale_after = self._day_seconds * 2
        stale = [uid for uid, t in self._reset_times.items() if now - t > stale_after]
        for uid in stale:
            self._counters.pop(uid, None)
            self._reset_times.pop(uid, None)
        self._last_sweep = now

    async def dispatch(self, request: Request, call_next: Callable[[Request], Any]) -> Response:
        from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH

        user_id = getattr(request.state, "user_id", None) or "anonymous"
        tier = getattr(request.state, "tier", None) or self._default_tier

        now = time.monotonic()
        if now - self._last_sweep > self._day_seconds:
            self._sweep(now)
        self._maybe_reset(user_id)

        # Global request quota
        max_requests = TIER_QUOTAS.get(tier, TIER_QUOTAS["free"])
        self._counters[user_id]["_total"] += 1
        if self._counters[user_id]["_total"] > max_requests:
            return JSONResponse(
                {"detail": "Daily request quota exceeded", "tier": tier, "limit": max_requests},
                status_code=429,
            )

        # Resource-specific quotas
        path = request.url.path
        resource_limits = RESOURCE_QUOTAS.get(tier, RESOURCE_QUOTAS["free"])
        for prefix, resource_name in RESOURCE_PATHS.items():
            if path != AMBIENT_CHUNK_PATH and path.startswith(prefix):
                self._counters[user_id][resource_name] += 1
                limit = resource_limits.get(resource_name, 999999)
                if self._counters[user_id][resource_name] > limit:
                    return JSONResponse(
                        {
                            "detail": f"Daily {resource_name} quota exceeded",
                            "tier": tier,
                            "resource": resource_name,
                            "limit": limit,
                        },
                        status_code=429,
                    )
                break

        response: Response = await call_next(request)
        return response

    def _maybe_reset(self, user_id: str) -> None:
        now = time.monotonic()
        last_reset = self._reset_times.get(user_id, 0)
        if now - last_reset > self._day_seconds:
            self._counters[user_id] = defaultdict(int)
            self._reset_times[user_id] = now
