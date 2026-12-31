# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Quota Manager Middleware
"""Usage quota enforcement — per-user request/resource quotas by tier."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fluctara.middleware.rate_limiter import client_network

if TYPE_CHECKING:
    from fluctara.middleware.shared_counters import SharedCounterStore

logger = logging.getLogger(__name__)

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

#: Paths never metered. The liveness probe must keep answering whatever other traffic did,
#: and payment-provider webhooks are authenticated by their signature inside the endpoint,
#: so an exhausted budget must never make a provider's delivery fail.
QUOTA_EXEMPT_PATHS: frozenset[str] = frozenset(
    {
        "/health",
        "/live",
        "/ready",
        "/api/v1/billing/webhook",
        "/api/v1/order-checkout/webhooks/polar",
        "/api/v1/health-data/oura/webhook",
        "/api/v1/health-data/polar/webhook",
        "/api/v1/health-data/whoop/webhook",
        "/api/v1/health-data/withings/webhook",
        "/api/v1/health-data/google-health/webhook",
        "/api/v2/terra/webhook",
    }
)

#: How long a resolved default-tier answer is reused before billing is asked again, so a
#: member who upgrades after reaching the cap is served without waiting for the daily reset.
DEFAULT_TIER_RECHECK_SECONDS = 300.0

#: How long a resolved paid-tier answer is reused before billing is asked again (since
#: 2026-12-01; it was kept until the daily reset). A refunded, cancelled or revoked
#: subscription or grant therefore loses its paid budget within a minute. Billing reads
#: the stored rows on every call, so this bounds the staleness without an invalidation hook.
PAID_TIER_RECHECK_SECONDS = 60.0

#: Header binding two-second ambient chunks to an active owning listening admission
#: so multi-hour continuous sessions meter against their admitted duration rather
#: than exhausting the daily HTTP request budget.
LISTENING_ADMISSION_HEADER = "X-Fluctara-Listening-Admission"


def _meter_admitted_ambient_chunk(
    request: Request,
    user_id: str,
    admission_id: str,
) -> bool:
    """Meter one ambient chunk against the application's listening ledger."""
    try:
        from fluctara.api.v1.listening import get_listening_store

        return get_listening_store(request).meter_ambient_chunk(admission_id, user_id)
    except Exception:
        logger.warning("ambient listening-admission metering failed", exc_info=True)
        return False


def _has_active_sleep_admission(
    request: Request,
    user_id: str,
    admission_id: str,
) -> bool:
    """Check whether the caller owns an active listening admission before rendering a slice."""
    try:
        from fluctara.api.v1.listening import get_listening_store

        return get_listening_store(request).has_active_listening_admission(admission_id, user_id)
    except Exception:
        logger.warning("sleep listening-admission check failed", exc_info=True)
        return False


def _meter_admitted_sleep_chunk(
    request: Request,
    user_id: str,
    admission_id: str,
    chunk_seconds: float,
) -> bool:
    """Meter the validated rendered sleep-audio slice duration against the active admission."""
    try:
        from fluctara.api.v1.listening import get_listening_store

        return get_listening_store(request).meter_listening_chunk(
            admission_id, user_id, chunk_seconds=chunk_seconds
        )
    except Exception:
        logger.warning("sleep listening-admission metering failed", exc_info=True)
        return False


def _validated_sleep_slice_seconds(request: Request, headers: Headers) -> float | None:
    """Extract the validated rendered sleep-audio slice duration from a 2xx render response."""
    raw = getattr(request.state, "sleep_rendered_seconds", None)
    if raw is None:
        raw = headers.get("x-fluctara-sleep-slice-seconds")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except TypeError, ValueError:
        return None
    if not (val > 0.0 and val <= 60.0) or val != val:
        return None
    return val


def _resource_limit(tier: str, resource: str) -> int:
    """Return a tier's daily limit for one resource (unknown tiers count as free)."""
    return RESOURCE_QUOTAS.get(tier, RESOURCE_QUOTAS["free"]).get(resource, 999999)


def resolve_billing_tier(user_id: str) -> str:
    """Return an account's effective tier from billing, as a quota tier name.

    Uses the same resolution as listening admission (unexpired paid subscription or
    operator grant, whichever is higher).

    Parameters
    ----------
    user_id : str
        Authenticated account identifier.

    Returns
    -------
    str
        ``"free"``, ``"premium"``, ``"pro"`` or ``"enterprise"``; a tier without a quota
        entry counts as ``"free"``.

    Notes
    -----
    ``BillingProviderError`` — Billing cannot resolve the account safely; the caller
    keeps the default tier.
    """
    from fluctara.api.v1.billing import billing_engine

    name = billing_engine().user_tier(user_id).lower()
    return name if name in TIER_QUOTAS else "free"


#: Upper bound on tracked quota keys; beyond it the least recently reset keys are dropped,
#: so many distinct clients cannot grow the counters without bound between daily sweeps.
MAX_TRACKED_KEYS = 100_000


def anonymous_key(host: str | None) -> str:
    """Return the quota key of an unauthenticated client.

    Each client network gets its own budget instead of one bucket shared by every
    anonymous request, where a single client could exhaust it for everyone (including
    sign-in and checkout) for a day. IPv6 clients are grouped by their /64, because one
    subscriber normally holds a whole /64 and could otherwise rotate addresses within it;
    IPv4-mapped IPv6 addresses count as their IPv4 address.

    Parameters
    ----------
    host : str | None
        The client address as the server sees it (behind the proxy, the forwarded client).

    Returns
    -------
    str
        ``"anonymous:<address or /64 network>"``, or ``"anonymous:unknown"`` when the
        address is missing or not an IP address.
    """
    return f"anonymous:{client_network(host)}"


@dataclass(frozen=True)
class _SleepAdmission:
    """An active listening admission whose rendered sleep audio is metered, not counted."""

    user_id: str
    admission_id: str


class QuotaManagerMiddleware:
    """Daily request and resource budgets per account or anonymous client network.

    An authenticated account starts at the tier AuthMiddleware set (the default tier
    unless allowlisted). Only when it reaches that tier's budget is its paid tier read
    from billing, so ordinary requests never touch the billing store.
    """

    def __init__(
        self,
        app: ASGIApp,
        default_tier: str = "free",
        tier_resolver: Callable[[str], str] | None = None,
        *,
        counter_store: SharedCounterStore | None = None,
    ) -> None:
        """Initialise process-local quota counters and billing tier resolution.

        Use the supplied resolver when provided. The default resolver
        reads billing when an authenticated account reaches its default budget.
        """
        self.app = app
        self._default_tier = default_tier
        self._tier_resolver = tier_resolver or resolve_billing_tier
        self._counter_store = counter_store
        self._resolved_tiers: dict[str, tuple[str, float]] = {}
        self._counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._reset_times: dict[str, float] = {}
        self._day_seconds = 86400
        self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        """Evict counters and cached tiers older than two reset windows."""
        stale_after = self._day_seconds * 2
        stale = [uid for uid, t in self._reset_times.items() if now - t > stale_after]
        for uid in stale:
            self._counters.pop(uid, None)
            self._reset_times.pop(uid, None)
            self._resolved_tiers.pop(uid, None)
        self._last_sweep = now

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer an exhausted budget, or hand the request on under its budget."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        decision = await self._decide(request)
        if isinstance(decision, JSONResponse):
            await decision(scope, receive, send)
        elif decision is None:
            await self.app(scope, receive, send)
        else:
            await self._meter_sleep_audio(request, decision, receive, send)

    async def _meter_sleep_audio(
        self, request: Request, admission: _SleepAdmission, receive: Receive, send: Send
    ) -> None:
        """Charge the rendered seconds to the admission before the audio leaves the server.

        A slice that the admission does not cover any more is replaced by a 429 answer.
        """
        replaced = False

        async def metered_send(message: Message) -> None:
            """Meter a successful answer when it starts; drop it after a refusal."""
            nonlocal replaced
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                seconds = _validated_sleep_slice_seconds(request, Headers(raw=message["headers"]))
                if seconds is not None and not await run_in_threadpool(
                    _meter_admitted_sleep_chunk,
                    request,
                    admission.user_id,
                    admission.admission_id,
                    seconds,
                ):
                    replaced = True
                    refusal = JSONResponse(
                        {"detail": "Listening admission duration exhausted"}, status_code=429
                    )
                    await refusal(request.scope, receive, send)
            if not replaced:
                await send(message)

        await self.app(request.scope, receive, metered_send)

    async def _listening_admission(
        self, request: Request, user_id: str, path: str
    ) -> _SleepAdmission | bool:
        """Say whether an active listening admission covers this request instead of the budget.

        An ambient chunk is metered here (``True``); sleep audio is metered when its length is
        known, so its admission is returned. ``False`` leaves the request to the daily budget.
        """
        from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH
        from fluctara.sleep.tmr import SLEEP_AUDIO_RENDER_PATH

        if path not in {AMBIENT_CHUNK_PATH, SLEEP_AUDIO_RENDER_PATH}:
            return False
        admission_id = request.headers.get(LISTENING_ADMISSION_HEADER, "").strip()
        if not admission_id:
            return False
        if path == AMBIENT_CHUNK_PATH:
            return await run_in_threadpool(
                _meter_admitted_ambient_chunk, request, user_id, admission_id
            )
        active = await run_in_threadpool(
            _has_active_sleep_admission, request, user_id, admission_id
        )
        return _SleepAdmission(user_id, admission_id) if active else False

    async def _decide(self, request: Request) -> JSONResponse | _SleepAdmission | None:
        """Apply daily request and resource budgets to the resolved identity.

        Use the authenticated account or anonymous client network as the
        counter key. Return a 429 answer when the applicable budget is exhausted and
        ``None`` when the request may pass. Account for requests governed by a
        listening admission separately.
        """
        path: str = request.scope["path"]  # what the router matches, unlike ``request.url``
        if path in QUOTA_EXEMPT_PATHS:
            return None
        user_id = getattr(request.state, "user_id", None) or anonymous_key(
            request.client.host if request.client else None
        )
        tier = getattr(request.state, "tier", None) or self._default_tier

        now = time.monotonic()
        if self._counter_store is None:
            self._open_window(user_id, now)

        authenticated = bool(getattr(request.state, "user_id", None))
        if authenticated:
            admission = await self._listening_admission(request, str(user_id), path)
            if admission:
                return None if admission is True else admission
        return await self._spend(path, user_id, tier, authenticated, now)

    def _open_window(self, user_id: str, now: float) -> None:
        """Keep the local counters bounded and give this caller a current daily window."""
        if now - self._last_sweep > self._day_seconds:
            self._sweep(now)
        self._maybe_reset(user_id, now)
        if len(self._reset_times) > MAX_TRACKED_KEYS:
            self._evict_oldest()

    async def _spend(
        self, path: str, user_id: str, tier: str, authenticated: bool, now: float
    ) -> JSONResponse | None:
        """Count one request against the daily budgets; answer 429 beyond one of them."""
        from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH

        # Global request quota
        total = await self._increment_bucket(user_id, "_total")
        max_requests = TIER_QUOTAS.get(tier, TIER_QUOTAS["free"])
        if total > max_requests and authenticated and tier == self._default_tier:
            tier = await self._effective_tier(user_id, now)
            max_requests = TIER_QUOTAS.get(tier, TIER_QUOTAS["free"])
        if total > max_requests:
            return JSONResponse(
                {"detail": "Daily request quota exceeded", "tier": tier, "limit": max_requests},
                status_code=429,
            )

        # Resource-specific quotas
        for prefix, resource_name in RESOURCE_PATHS.items():
            if path != AMBIENT_CHUNK_PATH and path.startswith(prefix):
                used = await self._increment_bucket(user_id, resource_name)
                limit = _resource_limit(tier, resource_name)
                if used > limit and authenticated and tier == self._default_tier:
                    tier = await self._effective_tier(user_id, now)
                    limit = _resource_limit(tier, resource_name)
                if used > limit:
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
        return None

    async def _increment_bucket(self, subject_key: str, bucket: str) -> int:
        """Increment one quota counter in the shared backend or local memory."""
        if self._counter_store is not None:
            return await run_in_threadpool(
                self._counter_store.increment_quota,
                subject_key=subject_key,
                bucket=bucket,
                window_seconds=self._day_seconds,
            )
        self._counters[subject_key][bucket] += 1
        return self._counters[subject_key][bucket]

    async def _effective_tier(self, user_id: str, now: float) -> str:
        """Resolve an account's billing tier once it reaches the default tier's budget.

        A paid answer is asked again after ``PAID_TIER_RECHECK_SECONDS`` and a default-tier
        answer after ``DEFAULT_TIER_RECHECK_SECONDS``. When billing cannot answer, the
        default tier applies to this request and nothing is cached.
        """
        cached = self._resolved_tiers.get(user_id)
        if cached is not None:
            tier, resolved_at = cached
            max_age = (
                DEFAULT_TIER_RECHECK_SECONDS
                if tier == self._default_tier
                else PAID_TIER_RECHECK_SECONDS
            )
            if now - resolved_at < max_age:
                return tier
        try:
            tier = await run_in_threadpool(self._tier_resolver, user_id)
        except Exception:
            logger.warning("quota tier lookup failed; the default tier applies", exc_info=True)
            return self._default_tier
        self._resolved_tiers[user_id] = (tier, now)
        return tier

    def _evict_oldest(self) -> None:
        """Drop the least recently reset keys until a tenth of the cap is free again."""
        keep = MAX_TRACKED_KEYS - MAX_TRACKED_KEYS // 10
        oldest = sorted(self._reset_times, key=self._reset_times.__getitem__)
        for key in oldest[: len(oldest) - keep]:
            self._counters.pop(key, None)
            self._reset_times.pop(key, None)
            self._resolved_tiers.pop(key, None)

    def _maybe_reset(self, user_id: str, now: float | None = None) -> None:
        """Initialise or roll over a subject's daily counter window."""
        current = time.monotonic() if now is None else now
        last_reset = self._reset_times.get(user_id)
        if last_reset is None or current - last_reset > self._day_seconds:
            self._counters[user_id] = defaultdict(int)
            self._reset_times[user_id] = current
            self._resolved_tiers.pop(user_id, None)
