# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Server
"""Fluctara FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from importlib import import_module
from pathlib import Path
from typing import Any, cast

import anyio
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from fluctara import __version__
from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS
from fluctara.config import auth_db_in_memory, is_production, load_config
from fluctara.config import auth_secret as _configured_auth_secret
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.capability_policy import CapabilityPolicyMiddleware
from fluctara.middleware.frontend_compat import FrontendCompatMiddleware
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.middleware.quota_manager import QuotaManagerMiddleware
from fluctara.middleware.rate_limiter import RateLimiterMiddleware
from fluctara.middleware.security_headers import SecurityHeadersMiddleware
from fluctara.platform.auth import get_auth_secret
from fluctara.platform.route_warmup import materialise_included_routers
from fluctara.size_limits import MAX_EXPERIENCE_BYTES

_log = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).parent / "static"

# OpenAPI document metadata. The generated /openapi.json — and the Swagger/ReDoc
# UIs and any SDK codegen built from it — carries the project's real contact and
# the dual AGPL/commercial licence terms, instead of an unattributed one-line
# spec. The description is the factual project summary (no marketing claims, no
# endpoint counts that drift out of date).
_API_DESCRIPTION = (
    "Rust-first SCPN audio engine with biometric feedback, grounded in "
    "Self-Consistent Phenomenological Network coupled-oscillator dynamics. "
    "It generates personalised binaural and isochronic audio protocols from "
    "biometric feedback, clinical parameters, and 16-layer phase dynamics — "
    "computed in Rust, orchestrated in Python, and served over this versioned "
    "REST and WebSocket API."
)
_API_CONTACT = {
    "name": "ANULUM — Fortis Studio",
    "url": "https://www.anulum.li",
    "email": "protoscience@anulum.li",
}
# OpenAPI 3.1 licence object: an SPDX ``identifier`` (mutually exclusive with a
# ``url``) plus a human-readable ``name`` that surfaces the commercial option.
_API_LICENSE = {
    "name": "AGPL-3.0-or-later (commercial licence available)",
    "identifier": "AGPL-3.0-or-later",
}

_AUTH_RATE_LIMIT_PATHS = (
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/refresh",
    "/api/v1/auth/mfa",
    "/api/v1/auth/password-reset",
    "/api/v1/auth/email/verify",
    "/api/v1/auth/email/resend-verification",
    "/api/v1/auth/email/change",
    "/api/v1/auth/passkeys/authentication/verify",
    "/api/v1/auth/passkeys/registration",
    "/api/v1/auth/passkeys/signup",
    "/api/v1/auth/passkeys/reauthentication",
    "/api/v1/auth/passkeys/recovery",
)
_PURCHASE_INITIATION_PATHS = frozenset(
    {
        "/api/v1/public-purchases",
        "/api/v1/public-purchases/checkout",
        "/api/v1/public-purchases/recovery",
        "/api/v1/public-purchases/recover",
    }
)
_WITHDRAWAL_PATH = "/api/v1/public-purchases/withdraw"
_PURCHASE_DELIVERY_PATHS = (
    "/api/v1/public-purchases/access/assets/",
    "/api/v1/public-purchases/vault/assets/",
    "/api/v1/public-purchases/downloads/",
)


class _UnitAnnotatedAPI(FastAPI):
    """An application whose OpenAPI document states the unit of every numeric field."""

    def openapi(self) -> dict[str, Any]:
        """Return the cached document, annotated with units when it is first built."""
        if self.openapi_schema is None:
            from fluctara.api.field_units import annotate_units

            document = super().openapi()
            # Cache only a fully annotated document, so a missing unit fails every time.
            self.openapi_schema = None
            self.openapi_schema = annotate_units(document)
        return self.openapi_schema


class _AuthSecretProxy:
    """Legacy dynamic auth-secret adapter for older import sites."""

    def __str__(self) -> str:
        return get_auth_secret()

    def __repr__(self) -> str:
        return repr(get_auth_secret())

    def __bool__(self) -> bool:
        return bool(get_auth_secret())

    def __len__(self) -> int:
        return len(get_auth_secret())

    def __eq__(self, other: object) -> bool:
        return str(self) == str(other)

    def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
        return get_auth_secret().encode(encoding, errors)


_AUTH_SECRET = cast(str, _AuthSecretProxy())


if not _configured_auth_secret() and not is_production():
    import warnings

    warnings.warn(
        "FLUCTARA_AUTH_SECRET not set — generating ephemeral secret. "
        "Legacy tokens and MFA secrets will NOT survive restarts. "
        "Set this env var in production.",
        stacklevel=1,
    )


def _open_process_database() -> None:
    """Create the process engine before the first request is served.

    ``/health`` only probes the database. When that probe is also the first
    ``get_engine`` call, it runs ``create_all`` for the whole schema and the
    closed-loop flock test measures that DDL as a stalled health check.
    Any failure, including a malformed pool setting, is logged by exception
    class alone. Startup finishes, and ``/health`` reports the database
    degraded, as it did before this open moved into the lifespan.
    """
    try:
        from fluctara.db.engine import get_engine

        get_engine()
    except Exception as exc:
        _log.warning("process database open failed: %s", type(exc).__name__)


def _load_numerical_kernels() -> None:
    """Resolve the deferred DSP and analysis imports on a worker thread."""
    import_module("scipy.signal")
    import_module("scipy.stats")
    import_module("scipy.special")


def _numerical_warm_up() -> Callable[[], Awaitable[None]]:
    """Return the warm-up that a successful readiness probe starts once per application."""
    started = False

    async def warm_after_ready() -> None:
        """Claim the first successful probe on this loop before yielding."""
        nonlocal started
        if started:
            return
        started = True
        try:
            await anyio.to_thread.run_sync(_load_numerical_kernels)
        except ImportError:
            _log.exception("Numerical kernel warm-up failed after readiness")

    return warm_after_ready


def _compose_lifespan(redis_url: str | None) -> Any:
    """Build the app lifespan: route warm-up always, backplane when configured.

    The warm-up runs during lifespan startup — under uvicorn that is BEFORE
    the socket binds, so an opened port again means "ready to serve" instead
    of "about to stall on FastAPI's lazy include_router build" (see
    fluctara.platform.route_warmup).
    """

    @asynccontextmanager
    async def _lifespan(app_: FastAPI) -> AsyncIterator[dict[str, object]]:
        """Keep shared stores until every server and its owned threads have stopped."""
        from fluctara.platform.service_storage import drain_worker, service_storage
        from fluctara.privacy.cleanup_recovery import cleanup_worker

        with service_storage():
            async with (
                drain_worker("recovery") as submit,
                _running(app_, submit) as state,
                cleanup_worker(),
            ):
                yield state

    @asynccontextmanager
    async def _running(
        app_: FastAPI, submit: Callable[[Callable[[], object]], asyncio.Future[object]]
    ) -> AsyncIterator[dict[str, object]]:
        """Warm the application and stop the periodic workers before storage teardown."""
        from fluctara.api.v1.audio_render_queue import resume_render_queue, stop_render_queue
        from fluctara.api.v1.auth_passkeys import drain_pending_passkey_recovery_handoffs
        from fluctara.commerce.recovery_worker import commerce_recovery_worker
        from fluctara.platform.security_notice_drain import security_notice_worker
        from fluctara.studio.export_lifecycle import resume_studio_exports, stop_studio_exports

        materialise_included_routers(app_.routes)
        await anyio.to_thread.run_sync(_open_process_database)
        # Queued renders admitted before a restart continue once workers start.
        resume_render_queue(app_)
        resume_studio_exports(app_)

        async def _drain_passkey_recovery() -> None:
            """Drain recovery handoffs on this lifespan's thread unless auth lives in memory.

            An in-memory auth database shares one connection with the requests that drain it.
            """
            if not auth_db_in_memory():
                await submit(drain_pending_passkey_recovery_handoffs)

        # Drain any committed passkey recovery handoffs deferred before restart.
        await _drain_passkey_recovery()
        drain_interval = max(
            1.0, _float_env("FLUCTARA_PASSKEY_RECOVERY_DRAIN_INTERVAL_SECONDS", 15.0)
        )

        async def _passkey_recovery_drain_loop() -> None:
            """Reuse this lifespan’s recovery thread until cancellation."""
            while True:
                await asyncio.sleep(drain_interval)
                await _drain_passkey_recovery()

        recovery_drain_task = asyncio.create_task(_passkey_recovery_drain_loop())
        poll_interval = _float_env("FLUCTARA_SECURITY_NOTICE_POLL_SECONDS", 2.0)
        recovery_interval = max(1.0, _float_env("FLUCTARA_COMMERCE_RECOVERY_SECONDS", 60.0))
        try:
            async with (
                security_notice_worker(poll_interval) as worker_ready,
                commerce_recovery_worker(recovery_interval) as recovery_ready,
            ):
                # ASGI copies lifespan state into the requests it serves.
                state: dict[str, object] = {
                    "security_notice_ready": worker_ready,
                    "commerce_recovery_ready": recovery_ready,
                    "warm_after_ready": _numerical_warm_up(),
                }
                if redis_url:
                    from fluctara.ws.backplane import make_lifespan

                    async with make_lifespan(redis_url)(app_):
                        yield state
                else:
                    yield state
        finally:
            recovery_drain_task.cancel()
            with suppress(asyncio.CancelledError):
                await recovery_drain_task
            await anyio.to_thread.run_sync(stop_studio_exports, app_)
            await anyio.to_thread.run_sync(stop_render_queue, app_)
            listening_store = getattr(app_.state, "listening_store", None)
            if listening_store is not None:
                listening_store.close()
                del app_.state.listening_store
            shared_counters = getattr(app_.state, "shared_counters", None)
            if shared_counters is not None:
                shared_counters.close()
                del app_.state.shared_counters

    return _lifespan


def _int_env(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _float_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _withdrawal_refusal() -> Response:
    """Answer a crowded withdrawal form with the page that names the way by email."""
    from fluctara.api.v1.withdrawal_pages import withdrawal_unavailable
    from fluctara.middleware.security_headers import PAGE_HEADERS

    page = withdrawal_unavailable(status_code=429)
    # The page keeps its own, stricter referrer policy, as it does behind the middleware.
    page.headers.update({**PAGE_HEADERS, "Referrer-Policy": page.headers["Referrer-Policy"]})
    return page


def create_app(cors_origins: list[str] | None = None) -> FastAPI:
    """Build the configured Fluctara ASGI application.

    Parameters
    ----------
    cors_origins : list[str] | None
        Optional explicit CORS origins overriding environment configuration.

    Returns
    -------
    FastAPI
        Fully wired application with routes, middleware, and lifespan hooks.

    Notes
    -----
    ``RuntimeError`` — If production storage/auth configuration or token-signing
    configuration fails closed during startup.
    """
    from fluctara.logging import configure_logging
    from fluctara.middleware.observability import (
        AccessLogMiddleware,
        RequestIDMiddleware,
        TraceparentMiddleware,
    )
    from fluctara.platform.token_signing import validate_token_signing_configuration

    cfg = load_config()
    validate_token_signing_configuration()
    # Honour the configured level (FLUCTARA_LOG_LEVEL) instead of the hard default.
    configure_logging(level=cfg.log_level)
    # Error tracking — only imported and initialised when a DSN is configured, so
    # the default (and every test) neither imports the SDK nor pays its cost.
    if cfg.sentry_dsn:
        from fluctara.telemetry import init_error_tracking

        init_error_tracking(
            cfg.sentry_dsn, environment="production" if is_production() else "development"
        )
    # Distributed tracing — same gating: only imported and initialised when an
    # OTLP endpoint is configured. ``tracing_on`` drives the request middleware
    # below (added only when a tracer provider was actually installed).
    tracing_on = False
    if cfg.otel_endpoint:
        from fluctara.telemetry import init_tracing

        tracing_on = init_tracing(cfg.otel_endpoint)
    # Startup lifespan: always warm the lazy router tables before the socket
    # binds; additionally run the WebSocket Redis backplane when a Redis URL
    # is configured (the subscriber task starts per worker; without the URL
    # broadcasts stay in-process exactly as before). TestClient without a
    # `with` block never enters the lifespan, so tests stay lazy and cheap.
    lifespan = _compose_lifespan(cfg.redis_url)
    # Single source shared with the login/register routes
    # (fluctara.platform.auth) so minted tokens verify against middleware.
    auth_secret = get_auth_secret()
    # The generated document is the complete API surface of an unreleased
    # product — every route, model shape, and feature name. Its public serving
    # was withdrawn until launch (owner decision 2026-07-13; the Pages workflow
    # no longer publishes it either), so production mounts no /openapi.json,
    # /docs, or /redoc at all. Development and tests keep them.
    expose_schema = not is_production()
    from fluctara.privacy.cleanup_reads import protect_pending_reads

    app = _UnitAnnotatedAPI(
        dependencies=[Depends(protect_pending_reads)],
        title="Fluctara",
        version=__version__,
        description=_API_DESCRIPTION,
        contact=_API_CONTACT,
        license_info=_API_LICENSE,
        openapi_url="/openapi.json" if expose_schema else None,
        docs_url="/docs" if expose_schema else None,
        redoc_url="/redoc" if expose_schema else None,
        lifespan=lifespan,
    )

    # The default 422 handler echoes the offending input; a non-finite float
    # (JSON NaN/Infinity rejected by a bounded or allow_inf_nan=False field)
    # made that echo unserialisable and turned every such 422 into a 500.
    async def purchase_validation_error(request: Request, exc: Exception) -> Response:
        from fluctara.api.v1.purchase_pages import purchase_validation_error as render_error

        return await render_error(request, exc)

    async def purchase_http_error(request: Request, exc: Exception) -> Response:
        # Preserve the lazy server import: purchase custody loads only on demand.
        from fluctara.api.v1.purchase_pages import purchase_http_error as render_error

        return await render_error(request, cast(StarletteHTTPException, exc))

    app.add_exception_handler(RequestValidationError, purchase_validation_error)
    app.add_exception_handler(StarletteHTTPException, purchase_http_error)

    from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

    async def provider_integration_unavailable(request: Request, exc: Exception) -> Response:
        """Answer a refused provider operation with 501 and what it would need."""
        from fastapi.responses import JSONResponse

        return JSONResponse(
            status_code=501, content=cast(ProviderIntegrationUnavailable, exc).payload()
        )

    app.add_exception_handler(ProviderIntegrationUnavailable, provider_integration_unavailable)

    # Input key material for signed audio-stream URLs. The stream-token module
    # derives the HMAC key with HKDF and refuses tokens signed with this value raw.
    # Falls back to the Bearer secret when a dedicated one is not configured.
    app.state.stream_secret = cfg.stream_token_secret or auth_secret
    app.state.stream_token_ttl = cfg.stream_token_ttl_seconds
    # Browser WebSocket handshakes must come from the same origins CORS admits
    # (fluctara.ws.auth.authenticate_ws); clients without an Origin header pass.
    app.state.websocket_origins = tuple(cors_origins or cfg.cors_origins)
    dev_mode = os.environ.get("FLUCTARA_DEV_MODE", "") == "1"
    auth_rate_limit_default = 1000 if dev_mode else 10
    # The aggregate budget protects the process, not individual accounts (per-client budgets and
    # the per-account login guard do that). One PBKDF2-SHA256 600k verification takes about
    # 0.35 s per core on the 4-core production host (measured 2026-11-18), about 3,400 per
    # 300 s at full saturation; 600 keeps sign-in CPU near a sixth of that. The former 100 was
    # filled by ten client networks and then refused sign-in to everyone.
    auth_global_rate_limit_default = 10000 if dev_mode else 600
    auth_rate_window_default = 300
    # Passkey-first /login asks for authentication options on every load. That request
    # mints a challenge but does not run PBKDF2, so it must not spend the sign-in budget.
    # 60 per client network covers a shared NAT refreshing the page. There is no
    # process-wide cap: a few networks must not refuse options to everyone else.
    passkey_options_rate_limit_default = 1000 if dev_mode else 60
    # Review helpful-vote throttle: generous enough for any legitimate reader
    # (30 votes/min/IP), tight enough to make bulk vote-stuffing impractical.
    vote_rate_limit_default = 1000 if dev_mode else 30
    purchase_rate_limit_default = 1000 if dev_mode else 10
    purchase_global_rate_limit_default = 10000 if dev_mode else 100
    withdrawal_rate_limit_default = 1000 if dev_mode else 60
    purchase_delivery_rate_limit_default = 1000 if dev_mode else 60
    purchase_delivery_global_rate_limit_default = 10000 if dev_mode else 600

    # Middleware stack (outermost first — Starlette processes bottom-to-top)
    # Imported here, not at module level: importing the server stays within its module budget.
    from fluctara.middleware.choice_admission import ChoiceAdmissionMiddleware
    from fluctara.middleware.response_cache import ResponseCacheMiddleware
    from fluctara.middleware.validation_errors import JsonUnicodeBoundaryMiddleware

    app.add_middleware(ChoiceAdmissionMiddleware)
    app.add_middleware(JsonUnicodeBoundaryMiddleware)
    app.add_middleware(ResponseCacheMiddleware, path_prefix="/api/v1/")
    app.add_middleware(CapabilityPolicyMiddleware)
    app.add_middleware(FrontendCompatMiddleware)  # Rewrite before capability lookup.
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=True)
    app.add_middleware(
        InputValidatorMiddleware,
        max_body_bytes=1_048_576,
        streamed_zip_paths={"/api/v1/studio/experience-bundles/import": MAX_EXPERIENCE_BYTES},
    )
    # QuotaManager must sit INSIDE AuthMiddleware so it runs *after* auth in the
    # request phase and can read request.state.user_id / .tier. Registered before
    # AuthMiddleware here because add_middleware inserts outermost-last, so an
    # earlier registration is the more inner layer. If it were registered outside
    # auth, every request would be metered under a single "anonymous" bucket at the
    # "free" tier — collapsing all users into one shared quota and ignoring tier.
    shared_counters = None
    if cfg.shared_counters_db_path or cfg.redis_url:
        from fluctara.middleware.shared_counters import create_shared_counter_store

        shared_counters = create_shared_counter_store(
            db_path=cfg.shared_counters_db_path,
            redis_url=cfg.redis_url,
        )
    app.state.shared_counters = shared_counters
    app.add_middleware(
        QuotaManagerMiddleware,
        default_tier="free",
        counter_store=shared_counters,
    )
    app.add_middleware(AuthMiddleware, secret=auth_secret)
    # One pure-ASGI limiter. The first policy is the outermost check. Vote
    # prefixes share one budget. The native review route also dedups per user;
    # the v3 shim has no in-module abuse detection, so this is its throttle.
    from fluctara.middleware.rate_limiter import RateLimitPolicy

    app.add_middleware(
        RateLimiterMiddleware,
        policies=(
            RateLimitPolicy(
                requests_per_window=_int_env(
                    "FLUCTARA_VOTE_RATE_LIMIT_REQUESTS", vote_rate_limit_default
                ),
                window_seconds=_int_env("FLUCTARA_VOTE_RATE_LIMIT_WINDOW_SECONDS", 60),
                path_prefix=("/api/v1/marketplace/reviews", "/api/v3/marketplace/reviews"),
                namespace="marketplace_votes",
            ),
            RateLimitPolicy(
                requests_per_window=30,
                window_seconds=60,
                path_prefix="/api/v1/audio",
                excluded_paths=frozenset({"/api/v1/audio/ambient/chunks"}),
                namespace="audio",
            ),
            RateLimitPolicy(
                requests_per_window=_int_env(
                    "FLUCTARA_PURCHASE_DELIVERY_RATE_LIMIT_REQUESTS",
                    purchase_delivery_rate_limit_default,
                ),
                global_requests_per_window=_int_env(
                    "FLUCTARA_PURCHASE_DELIVERY_GLOBAL_RATE_LIMIT_REQUESTS",
                    purchase_delivery_global_rate_limit_default,
                ),
                window_seconds=_int_env("FLUCTARA_PURCHASE_DELIVERY_RATE_LIMIT_WINDOW_SECONDS", 60),
                path_prefix=_PURCHASE_DELIVERY_PATHS,
                methods=frozenset({"GET", "POST"}),
                namespace="purchase_delivery",
            ),
            RateLimitPolicy(
                requests_per_window=_int_env(
                    "FLUCTARA_PURCHASE_RATE_LIMIT_REQUESTS", purchase_rate_limit_default
                ),
                global_requests_per_window=_int_env(
                    "FLUCTARA_PURCHASE_GLOBAL_RATE_LIMIT_REQUESTS",
                    purchase_global_rate_limit_default,
                ),
                window_seconds=_int_env("FLUCTARA_PURCHASE_RATE_LIMIT_WINDOW_SECONDS", 300),
                exact_paths=_PURCHASE_INITIATION_PATHS,
                methods=frozenset({"POST"}),
                namespace="purchase_initiation",
            ),
            # The law gives the consumer this form. Neither purchases of others nor a crowd of
            # clients may close it, so it has a budget of its own and none for all clients.
            RateLimitPolicy(
                requests_per_window=withdrawal_rate_limit_default,
                window_seconds=300,
                exact_paths=frozenset({_WITHDRAWAL_PATH}),
                methods=frozenset({"POST"}),
                namespace="withdrawal",
                refusal=_withdrawal_refusal,
            ),
            RateLimitPolicy(
                requests_per_window=_int_env(
                    "FLUCTARA_PASSKEY_OPTIONS_RATE_LIMIT_REQUESTS",
                    passkey_options_rate_limit_default,
                ),
                window_seconds=_int_env(
                    "FLUCTARA_PASSKEY_OPTIONS_RATE_LIMIT_WINDOW_SECONDS",
                    auth_rate_window_default,
                ),
                exact_paths=frozenset({"/api/v1/auth/passkeys/authentication/options"}),
                methods=frozenset({"POST"}),
                namespace="passkey_options",
            ),
            RateLimitPolicy(
                requests_per_window=_int_env(
                    "FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", auth_rate_limit_default
                ),
                global_requests_per_window=_int_env(
                    "FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS",
                    auth_global_rate_limit_default,
                ),
                window_seconds=_int_env(
                    "FLUCTARA_AUTH_RATE_LIMIT_WINDOW_SECONDS", auth_rate_window_default
                ),
                path_prefix=_AUTH_RATE_LIMIT_PATHS,
                namespace="auth",
            ),
        ),
        trusted_proxies=cfg.trusted_proxies,
        counter_store=shared_counters,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Fluctara-Account-ID",
            "X-Fluctara-Listening-Admission",
            "Range",
            "X-CSRF-Token",
            "X-Fluctara-Delivery-Token",
            "traceparent",
        ],
        expose_headers=[
            "Accept-Ranges",
            "Content-Digest",
            "Content-Disposition",
            "Content-Range",
            "ETag",
            "Retry-After",
            "X-Fluctara-Operation-ID",
            "X-Fluctara-Operation-State",
            "X-Fluctara-Failure-Recorded",
            "X-Fluctara-Integrated-LUFS",
            "X-Fluctara-True-Peak-dBTP",
            "X-Fluctara-LAeq-dBA",
            "X-Fluctara-Claim-Stage",
            "X-Fluctara-Carrier-Hz",
            "X-Fluctara-Carrier-Level-dBFS",
            "X-Fluctara-Auth-Error",
            "X-Fluctara-Sleep-Evidence-Class",
            "X-Fluctara-Sleep-Peak-dBFS",
            "X-Fluctara-Sleep-Slice-Seconds",
            "traceparent",
        ],
    )
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(TraceparentMiddleware)
    from fluctara.middleware.ws_epoch import WebSocketEpochGuard

    app.add_middleware(WebSocketEpochGuard)

    # Prometheus metrics: only imported and wired when enabled and the SDK is
    # present, so the default request path — and every test — is unchanged and
    # pays no import cost. Registered outermost to time the full stack.
    metrics = None
    if cfg.metrics_enabled:
        from fluctara.telemetry import MetricsMiddleware, MetricsRegistry

        candidate = MetricsRegistry()
        if candidate.enabled:
            metrics = candidate
            app.state.metrics = candidate
            app.add_middleware(MetricsMiddleware, registry=candidate)
    if tracing_on:
        from fluctara.telemetry import TracingMiddleware, get_tracer

        app.add_middleware(TracingMiddleware, tracer=get_tracer())

    from fluctara.ops.service_health import probe_router

    # Dispatch probes before scanning or building unrelated application routers.
    app.include_router(probe_router(redis_configured=bool(cfg.redis_url)))

    from fluctara.api.v1.head_requests import refuse_undeclared_head
    from fluctara.api.v1.plan_access import require_plan

    # Every route asks the table of paid routes; a route outside it runs on every plan. The table
    # knows a route by its method, so a HEAD request that no route declares is refused first.
    route_checks = [Depends(refuse_undeclared_head), Depends(require_plan)]
    for lazy in ROUTERS + WS_ROUTERS:
        app.include_router(lazy.load(), dependencies=route_checks)

    if metrics is not None:
        from fluctara.telemetry import refresh_runtime_metrics

        @app.get("/metrics", include_in_schema=False)
        async def metrics_endpoint(request: Request) -> Response:
            """Serve the metrics registry to the host's local collector."""
            headers = {"Cache-Control": "no-store"}
            if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
                return Response(status_code=404, headers=headers)
            refresh_runtime_metrics(app, metrics)
            payload, content_type = metrics.exposition()
            return Response(content=payload, media_type=content_type, headers=headers)

    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR), html=True), name="static")

        @app.get("/", include_in_schema=False)
        async def root() -> RedirectResponse:
            return RedirectResponse("/static/index.html")

    return app
