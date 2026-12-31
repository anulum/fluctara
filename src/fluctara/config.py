# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Config
"""Centralised configuration loaded from environment variables."""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


def sibling_db_path(filename: str) -> str:
    """Return a SQLite file beside the ORM database, or ``:memory:`` in dev/test.

    Auxiliary stores (auth credentials, outcome history, …) live next to the
    main ORM database identified by ``FLUCTARA_DB_PATH``. With no path set —
    the dev/test default — they stay in-memory so each process is isolated.
    """
    base_db = os.environ.get("FLUCTARA_DB_PATH", ":memory:")
    if base_db == ":memory:":
        return ":memory:"
    return str(Path(base_db).parent / filename)


def auth_db_path() -> str:
    """Return the configured SQLite path for auth and account-security state.

    ``FLUCTARA_AUTH_DB_PATH`` is the production override used to keep users,
    password hashes, MFA, refresh tokens, and login guard rows out of the app
    database. When it is unset, the legacy sibling path is preserved so existing
    development and test environments keep working.
    """
    explicit = os.environ.get("FLUCTARA_AUTH_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError("FLUCTARA_AUTH_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true")
    return explicit if explicit else sibling_db_path("auth.db")


def auth_db_in_memory() -> bool:
    """Say whether the auth and account-security stores live in process memory.

    That is the dev and test default (:func:`sibling_db_path`). Such a store shares one SQLite
    connection between every thread, which only request handling may use: a background
    worker would use it beside a request, or find it closed by a store reset, and CPython's
    ``sqlite3`` does not make either safe. Production always names a file.
    """
    return auth_db_path() == ":memory:"


def billing_db_path() -> str:
    """Return the configured SQLite path for durable billing state.

    Consumed by :class:`fluctara.billing.sqlite_store.SQLiteBillingStore`, which
    backs :class:`fluctara.billing.subscriptions.SubscriptionBilling`. The path
    is part of the production contract and deploy environment; exposing it
    through config keeps the billing store from re-reading raw environment
    variables.
    """
    explicit = os.environ.get("FLUCTARA_BILLING_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError(
            "FLUCTARA_BILLING_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true"
        )
    return explicit if explicit else sibling_db_path("billing.db")


def mail_db_path() -> str:
    """Return the configured SQLite path for durable mail state.

    ``FLUCTARA_MAIL_DB_PATH`` isolates the outbox, delivery events, sender
    identities, template approvals, consent, and suppression state from app,
    auth, and billing databases. When unset, it falls back beside the app DB so
    existing development workflows keep the same path contract as other stores.
    """
    explicit = os.environ.get("FLUCTARA_MAIL_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError("FLUCTARA_MAIL_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true")
    return explicit if explicit else sibling_db_path("mail.db")


def rights_db_path() -> str:
    """Return the isolated CTX-RIGHTS journal database path.

    Rights jobs, purpose grants, restrictions, and backup tombstones form a
    security and privacy authority distinct from the application, auth, mail,
    and billing stores. Production must name its path explicitly so a deploy
    cannot silently create a process-local or relative journal that loses
    restart/reconciliation evidence.
    """
    explicit = os.environ.get("FLUCTARA_RIGHTS_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError("FLUCTARA_RIGHTS_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true")
    return explicit if explicit else sibling_db_path("rights.db")


def delivery_db_path() -> str:
    """Return the isolated CTX-EVIDENCE delivery receipt database path.

    Production must name the path explicitly so delivery and synchronisation
    evidence cannot silently disappear into a process-local database.
    """
    explicit = os.environ.get("FLUCTARA_DELIVERY_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError(
            "FLUCTARA_DELIVERY_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true"
        )
    return explicit if explicit else sibling_db_path("delivery.db")


def evidence_graph_db_path() -> str:
    """Return the isolated intervention evidence graph database path.

    Production must name the path explicitly so pseudonym mappings, immutable
    revisions, corrections, exports, and integrity checkpoints participate in
    the same backup and restore boundary as delivery evidence.
    """
    explicit = os.environ.get("FLUCTARA_EVIDENCE_GRAPH_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError(
            "FLUCTARA_EVIDENCE_GRAPH_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true"
        )
    return explicit if explicit else sibling_db_path("evidence-graph.db")


def claim_lifecycle_db_path() -> str:
    """Return the isolated claim lifecycle authority database path.

    Production must name this append-only review store explicitly so claim
    corrections, promotions, revocations and build receipts survive restarts
    and participate in backup and restore.
    """
    explicit = os.environ.get("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH")
    if _production_mode() and not explicit:
        raise RuntimeError(
            "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH must be explicit when FLUCTARA_PRODUCTION=true"
        )
    return explicit if explicit else sibling_db_path("claim-lifecycle.db")


def _production_mode() -> bool:
    return os.environ.get("FLUCTARA_PRODUCTION", "").strip().lower() in {"1", "true", "yes"}


def is_production() -> bool:
    """Return whether the process runs in production mode (``FLUCTARA_PRODUCTION``).

    Public read site for the production flag so layers outside this module — such
    as the PHI at-rest sealing in :mod:`fluctara.db.field_seal` — can fail closed
    in production without re-reading the environment or importing a private helper.

    Returns
    -------
    bool
        ``True`` when ``FLUCTARA_PRODUCTION`` is one of ``1``/``true``/``yes``.
    """
    return _production_mode()


def local_hardware_transports_enabled() -> bool:
    """Return whether user-local hardware device transports may open in this process.

    USB, Bluetooth Low Energy and LAN biosignal transports (such as BrainFlow
    boards and Lab Streaming Layer streams) belong exclusively to a user-local
    runtime (self-hosted local install, desktop host or local edge bridge) and
    must never open on the hosted production service.

    Returns
    -------
    bool
        ``False`` whenever ``FLUCTARA_PRODUCTION`` is active or when
        ``FLUCTARA_LOCAL_HARDWARE_ENABLED`` is explicitly set to a falsy value
        (``0``, ``false``, ``no``); ``True`` otherwise.
    """
    if _production_mode():
        return False
    raw = os.environ.get("FLUCTARA_LOCAL_HARDWARE_ENABLED", "").strip().lower()
    return raw not in {"0", "false", "no"}


def db_path() -> str:
    """Return the main ORM SQLite path (``FLUCTARA_DB_PATH``, default ``fluctara.db``).

    This is the single read site for the literal application-database path. Auxiliary
    stores derive their own paths from :func:`sibling_db_path` rather than re-reading
    the environment, so the database location has one source of truth.

    Returns
    -------
    str
        The configured database path, or ``"fluctara.db"`` when unset.
    """
    return os.environ.get("FLUCTARA_DB_PATH", "fluctara.db")


def auth_secret() -> str | None:
    """Return the shared auth secret (``FLUCTARA_AUTH_SECRET``).

    This secret remains the key-derivation input for stored MFA secrets and partner
    API-key digests, and the verifier for migration-window HMAC tokens. New auth
    tokens use the separate Ed25519 configuration when it is present. The
    process-wide ephemeral fallback used when this variable is unset lives in
    :func:`fluctara.platform.auth.get_auth_secret`.

    Returns
    -------
    str | None
        The configured secret, or ``None`` when unset (dev/test, where the auth
        layer substitutes a per-process ephemeral secret).
    """
    return os.environ.get("FLUCTARA_AUTH_SECRET")


def previous_auth_secrets() -> tuple[str, ...]:
    """Return earlier auth secrets kept for reading MFA secrets after a rotation.

    ``FLUCTARA_AUTH_SECRET_PREVIOUS`` is a comma-separated list, newest first. A
    TOTP secret sealed under one of them is opened and immediately re-sealed under
    the current ``FLUCTARA_AUTH_SECRET``, and a partner API-key digest made under one
    of them is checked and re-keyed under the current secret; nothing else accepts
    these values.

    Returns
    -------
    tuple[str, ...]
        The non-empty entries in order; empty when unset.
    """
    raw = os.environ.get("FLUCTARA_AUTH_SECRET_PREVIOUS", "")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def commerce_token_secret() -> str | None:
    """Return dedicated commerce claim-token key material.

    ``FLUCTARA_COMMERCE_TOKEN_SECRET`` derives replay-stable guest, gift, and
    bounded download-grant bearer tokens. It is deliberately independent of
    authentication signing keys so auth rotation does not strand paid access.

    Returns
    -------
    str | None
        Configured key material, or ``None`` when commerce mutation is disabled.
    """
    return os.environ.get("FLUCTARA_COMMERCE_TOKEN_SECRET")


def commerce_checkout_environment() -> str:
    """Return which provider organisation this deployment transacts against.

    Defaults to ``sandbox``, and switching it is a deliberate act at deploy time
    rather than a code default — nothing in the repository decides that real
    money may be taken. Any value other than the two known ones is refused rather
    than falling back, because a typo silently resolving to sandbox while the
    operator believes it is live is the worst of the three outcomes.
    """
    value = os.environ.get("FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT", "sandbox").strip().lower()
    if value not in {"sandbox", "production"}:
        raise RuntimeError(
            "FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT must be 'sandbox' or 'production'"
        )
    return value


def commerce_polar_access_token() -> str | None:
    """Return the server-only Polar sandbox organization access token."""
    return os.environ.get("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN")


def commerce_polar_webhook_secret() -> str | None:
    """Return the Polar sandbox standard-webhooks signing secret."""
    return os.environ.get("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET")


def _polar_map_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise RuntimeError("commerce Polar product map repeats a SKU")
        result[key] = value
    return result


def commerce_polar_product_map() -> dict[str, str]:
    """Return an unambiguous SKU map for the configured Polar environment.

    Each SKU maps to a distinct existing provider product. Duplicate JSON keys
    and padded identifiers are rejected rather than silently overwritten or trimmed.
    This function never creates or changes a provider product or price.
    """
    raw = os.environ.get("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", "")
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw, object_pairs_hook=_polar_map_pairs)
    except json.JSONDecodeError as exc:
        raise RuntimeError("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON must be valid JSON") from exc
    if not isinstance(value, dict) or not value:
        raise RuntimeError("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON must be a non-empty object")
    result: dict[str, str] = {}
    products: set[str] = set()
    for sku_id, product_id in value.items():
        if (
            not isinstance(sku_id, str)
            or not sku_id
            or len(sku_id) > 128
            or sku_id != sku_id.strip()
        ):
            raise RuntimeError("commerce Polar product-map SKU is invalid")
        if (
            not isinstance(product_id, str)
            or not product_id
            or len(product_id) > 256
            or product_id != product_id.strip()
        ):
            raise RuntimeError("commerce Polar product-map product ID is invalid")
        if product_id in products:
            raise RuntimeError("commerce Polar product map shares a product across SKUs")
        products.add(product_id)
        result[sku_id] = product_id
    return result


def commerce_delivery_assets_map() -> dict[str, tuple[str, ...]]:
    """Return each local SKU's complete immutable private-delivery asset set."""
    raw = os.environ.get("FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON", "")
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON must be valid JSON") from exc
    if not isinstance(value, dict) or not value:
        raise RuntimeError("FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON must be a non-empty object")
    result: dict[str, tuple[str, ...]] = {}
    for sku_id, asset_ids in value.items():
        if not isinstance(sku_id, str) or not sku_id or len(sku_id) > 128:
            raise RuntimeError("commerce delivery-asset SKU is invalid")
        if (
            not isinstance(asset_ids, list)
            or not asset_ids
            or len(asset_ids) > 32
            or any(
                not isinstance(asset_id, str) or not asset_id or len(asset_id) > 128
                for asset_id in asset_ids
            )
        ):
            raise RuntimeError("commerce delivery asset set is invalid")
        normalized = tuple(sorted(asset_ids))
        if len(set(normalized)) != len(normalized):
            raise RuntimeError("commerce delivery asset set contains duplicates")
        result[sku_id] = normalized
    return result


def app_base_url() -> str:
    """Return the app origin for emailed links and subscription checkout returns.

    ``FLUCTARA_APP_BASE_URL`` defaults to ``https://app.fluctara.com``; a trailing slash is
    removed.
    """
    return os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")


def commerce_purchase_download_url() -> str:
    """Return the API directory that serves bounded guest file tickets.

    The default is on the app origin, which serves the API on the same host, so a customer
    follows one host from purchase to download.
    """
    return os.environ.get(
        "FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL",
        f"{app_base_url()}/api/v1/public-purchases/downloads/",
    )


def commerce_purchase_access_url() -> str:
    """Return the customer-facing directory used for emailed access tokens.

    The default is on the app origin, which serves this route on the same host.
    """
    return os.environ.get(
        "FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL",
        f"{app_base_url()}/api/v1/public-purchases/access-link/",
    )


def commerce_withdrawal_url() -> str:
    """Return the address of the form by which a consumer withdraws from a contract."""
    return f"{app_base_url()}/api/v1/public-purchases/withdraw"


def commerce_object_storage_config() -> dict[str, str | int] | None:
    """Return complete private S3-compatible object-delivery configuration."""
    names = {
        "endpoint_url": "FLUCTARA_COMMERCE_OBJECT_ENDPOINT",
        "region": "FLUCTARA_COMMERCE_OBJECT_REGION",
        "bucket": "FLUCTARA_COMMERCE_OBJECT_BUCKET",
        "prefix": "FLUCTARA_COMMERCE_OBJECT_PREFIX",
        "access_key": "FLUCTARA_COMMERCE_OBJECT_ACCESS_KEY",
        "secret_key": "FLUCTARA_COMMERCE_OBJECT_SECRET_KEY",
    }
    values = {key: os.environ.get(name, "").strip() for key, name in names.items()}
    if not any(values.values()):
        return None
    if not all(values.values()):
        raise RuntimeError("private commerce object storage must be configured completely")
    raw_lifetime = os.environ.get("FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS", "300")
    try:
        lifetime = int(raw_lifetime)
    except ValueError as exc:
        raise RuntimeError("private commerce object URL lifetime must be an integer") from exc
    return {**values, "authorization_seconds": lifetime}


def commerce_checkout_success_url() -> str:
    """Return the fixed informational redirect after the selected Polar checkout.

    The default is on the app origin, which serves the confirmation page on the same host.
    """
    return os.environ.get(
        "FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL",
        f"{app_base_url()}/api/v1/public-purchases/confirmation?checkout_id={{CHECKOUT_ID}}",
    )


def commerce_checkout_return_url() -> str:
    """Return the fixed customer return URL for the selected Polar checkout."""
    return os.environ.get(
        "FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL",
        "https://fluctara.com/programmes/",
    )


def commerce_asset_root() -> Path | None:
    """Return the absolute digest-addressed paid-asset custody root.

    Files are resolved as ``<root>/<first-two-digest-chars>/<sha256>``. Relative
    roots are refused so a service working-directory change cannot redirect
    paid delivery into an unrelated tree.
    """
    raw = os.environ.get("FLUCTARA_COMMERCE_ASSET_ROOT", "").strip()
    if not raw:
        return None
    root = Path(raw).expanduser()
    if not root.is_absolute():
        raise RuntimeError("FLUCTARA_COMMERCE_ASSET_ROOT must be an absolute path")
    return root.resolve()


def token_signing_private_key() -> str | None:
    """Return the raw-base64 Ed25519 private seed used to mint auth tokens.

    Returns
    -------
    str | None
        Configured private seed, or ``None`` when asymmetric minting is disabled.
    """
    return os.environ.get("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY")


def token_signing_kid() -> str | None:
    """Return the active Ed25519 key identifier placed in protected headers.

    Returns
    -------
    str | None
        Configured active key identifier, or ``None`` when absent.
    """
    return os.environ.get("FLUCTARA_TOKEN_SIGNING_KID")


def token_verify_keys() -> str | None:
    """Return the JSON ``kid`` to Ed25519-public-key verification map.

    Returns
    -------
    str | None
        Raw JSON configuration, or ``None`` when no additional keys are set.
    """
    return os.environ.get("FLUCTARA_TOKEN_VERIFY_KEYS")


def token_accept_legacy_hmac() -> bool:
    """Return whether legacy two-part HMAC auth tokens remain accepted.

    The migration window defaults open so deploying the asymmetric-capable
    release does not invalidate existing sessions. Operators close it
    explicitly after the maximum old-token lifetime has elapsed.

    Returns
    -------
    bool
        Whether the legacy HMAC verifier is enabled.

    Raises
    ------
    RuntimeError
        If the environment value is not a recognised boolean.
    """
    raw = os.environ.get("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "true").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC must be a boolean (true/false)")


def privacy_hmac_key() -> str | None:
    """Return the configured pseudonymisation HMAC key (``FLUCTARA_PRIVACY_HMAC_KEY``).

    Single read site for the privacy/research-export HMAC key. Each consumer supplies
    its own non-secret development default when this is unset, so the return type is
    deliberately ``None`` (key absent) rather than an empty string.

    Returns
    -------
    str | None
        The configured key, or ``None`` when unset.
    """
    return os.environ.get("FLUCTARA_PRIVACY_HMAC_KEY")


def require_privacy_hmac_key(consumer: str, development_only_key: bytes) -> bytes:
    """Return the pseudonymisation HMAC key as bytes, failing closed in production.

    Server start-up already refuses a production process without the key
    (:func:`load_config`). This read site gives the same answer to every other caller,
    such as a script or worker that builds a privacy or research-export service
    without loading the configuration, so a fixed development key can never
    pseudonymise production data.

    Parameters
    ----------
    consumer : str
        What the key protects, named in the refusal so the operator knows which
        surface stopped.
    development_only_key : bytes
        A non-secret key used only outside production, so development pseudonyms
        stay stable across restarts.

    Returns
    -------
    bytes
        ``FLUCTARA_PRIVACY_HMAC_KEY`` encoded as UTF-8, or ``development_only_key``
        outside production when the key is unset.

    Raises
    ------
    RuntimeError
        In production (``FLUCTARA_PRODUCTION``), when the key is unset or shorter
        than 32 bytes.
    """
    configured = privacy_hmac_key()
    if configured:
        source = configured.encode("utf-8")
    elif _production_mode():
        raise RuntimeError(
            f"FLUCTARA_PRIVACY_HMAC_KEY must be explicit for {consumer} "
            "when FLUCTARA_PRODUCTION=true"
        )
    else:
        return development_only_key
    if _production_mode() and len(source) < 32:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
    return source


def evidence_findings_min_aggregate_subjects() -> int:
    """Return the bounded privacy threshold for evidence-finding aggregates.

    Returns
    -------
    int
        Minimum distinct pseudonymous subjects required for a visible cell.

    Raises
    ------
    RuntimeError
        If the configured value is not an integer from 5 through 100.
    """
    raw = os.environ.get("FLUCTARA_EVIDENCE_FINDINGS_MIN_AGGREGATE_SUBJECTS", "5")
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(
            "FLUCTARA_EVIDENCE_FINDINGS_MIN_AGGREGATE_SUBJECTS must be an integer"
        ) from exc
    if not 5 <= value <= 100:
        raise RuntimeError(
            "FLUCTARA_EVIDENCE_FINDINGS_MIN_AGGREGATE_SUBJECTS must be between 5 and 100"
        )
    return value


def phi_encryption_key() -> str | None:
    """Return the PHI at-rest encryption key material (``FLUCTARA_PHI_ENCRYPTION_KEY``).

    Single read site for the key that seals protected-health-information payloads
    at rest in the ``generic_store`` table (see :mod:`fluctara.db.field_seal`). It
    is dedicated — independent of ``FLUCTARA_AUTH_SECRET`` — so the PHI key can be
    rotated on its own schedule and an auth-secret compromise does not disclose
    stored PHI. When unset (the dev/test default), sealing is disabled and PHI
    stores fall back to plaintext JSON. Production startup requires this key.
    Direct PHI writes also fail closed without it (see
    :func:`fluctara.db.field_seal.ensure_writable`).

    Returns
    -------
    str | None
        The configured key material, or ``None`` when unset.
    """
    return os.environ.get("FLUCTARA_PHI_ENCRYPTION_KEY")


def log_level() -> str:
    """Return the configured root log-level name (``FLUCTARA_LOG_LEVEL``, default ``INFO``).

    Returns
    -------
    str
        A level name such as ``"DEBUG"``, ``"INFO"``, ``"WARNING"`` or ``"ERROR"``.
    """
    return os.environ.get("FLUCTARA_LOG_LEVEL", "INFO")


def _bounded_int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    """Read an integer setting, refusing malformed or out-of-range operator values."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def audio_render_workers() -> int:
    """Return the maximum simultaneous queued audio renders per server process.

    ``FLUCTARA_AUDIO_RENDER_WORKERS`` accepts 1..8 and defaults to 1. The value
    bounds concurrent native work; it is not a measured memory or CPU ceiling.

    Returns
    -------
    int
        Number of workers allowed to process queued audio renders.

    Notes
    -----
    ``ValueError`` — The configured value is malformed or outside 1..8.
    """
    return _bounded_int_env("FLUCTARA_AUDIO_RENDER_WORKERS", 1, 1, 8)


def audio_render_wait_seconds() -> int:
    """Return how long a render request waits for completion before answering 202.

    ``FLUCTARA_AUDIO_RENDER_WAIT_SECONDS`` accepts 0..25 and defaults to 20, which
    stays below common 60-second reverse-proxy read timeouts.

    Returns
    -------
    int
        Maximum request wait for a render, in seconds.

    Notes
    -----
    ``ValueError`` — The configured value is malformed or outside 0..25.
    """
    return _bounded_int_env("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", 20, 0, 25)


def audio_render_shutdown_seconds() -> int:
    """Return how long application shutdown waits for running renders.

    ``FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS`` accepts 0..3600 and defaults to 30.
    Renders still running afterwards keep their stores open; queued work stays
    queued for the next start.

    Returns
    -------
    int
        Shutdown grace period for render workers, in seconds.

    Notes
    -----
    ``ValueError`` — The configured value is malformed or outside 0..3600.
    """
    return _bounded_int_env("FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS", 30, 0, 3600)


def log_format_json() -> bool:
    """Return whether structured JSON logging is requested (``FLUCTARA_LOG_FORMAT=json``).

    Returns
    -------
    bool
        ``True`` for JSON output, ``False`` for the human-readable console renderer
        (the default in development).
    """
    return os.environ.get("FLUCTARA_LOG_FORMAT", "console") == "json"


def metrics_enabled() -> bool:
    """Return whether Prometheus metrics are enabled (``FLUCTARA_METRICS_ENABLED=1``).

    Returns
    -------
    bool
        ``True`` to wire the ``/metrics`` endpoint and request instrumentation,
        ``False`` (the default) to leave the request path unchanged.
    """
    return os.environ.get("FLUCTARA_METRICS_ENABLED", "0") == "1"


def sentry_dsn() -> str | None:
    """Return the Sentry DSN error-sink endpoint (``FLUCTARA_SENTRY_DSN``).

    Returns
    -------
    str | None
        The configured DSN, or ``None`` to disable error tracking (the default).
        Treated as a secret — never defaulted to a value.
    """
    return os.environ.get("FLUCTARA_SENTRY_DSN")


def otel_endpoint() -> str | None:
    """Return the OTLP/HTTP trace endpoint (``FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT``).

    Returns
    -------
    str | None
        The collector endpoint, or ``None`` to disable tracing (the default).
    """
    return os.environ.get("FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT")


def shared_counters_db_path() -> str | None:
    """Return the optional SQLite path for cross-worker rate-limit and quota counters.

    When ``FLUCTARA_SHARED_COUNTERS_DB_PATH`` is set, API workers coordinate
    sliding-window rate limits and daily quotas through that WAL SQLite file.
    When unset, ``FLUCTARA_REDIS_URL`` enables Redis counters; if neither is set,
    counters stay in-process for single-worker deployments and tests.

    Returns
    -------
    str | None
        Configured SQLite path, or ``None`` when unset.
    """
    raw = os.environ.get("FLUCTARA_SHARED_COUNTERS_DB_PATH", "").strip()
    return raw or None


def closedloop_state_db_path() -> str | None:
    """Return the optional SQLite path for cross-worker closed-loop state mirroring.

    When ``FLUCTARA_CLOSEDLOOP_STATE_DB_PATH`` is set, per-account closed-loop
    status, bounded adaptation history, stop signals, and biometric erasures are
    mirrored (sealed at rest under ``FLUCTARA_PHI_ENCRYPTION_KEY``) across API
    worker processes.

    Returns
    -------
    str | None
        Configured SQLite path, or ``None`` when unset.
    """
    raw = os.environ.get("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", "").strip()
    return raw or None


def redis_url() -> str | None:
    """Return the Redis URL for the WebSocket backplane (``FLUCTARA_REDIS_URL``).

    Returns
    -------
    str | None
        The Redis connection URL (e.g. ``redis://localhost:6379/0``), or
        ``None`` to keep WebSocket broadcasts in-process only (the default).
        May carry credentials — treated as a secret, never defaulted.
    """
    return os.environ.get("FLUCTARA_REDIS_URL")


HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range"


def hibp_enabled() -> bool:
    """Return whether password breach screening is enabled.

    Screening is opt-in so development, tests, and offline deployments never
    acquire an accidental network dependency.
    """
    return os.environ.get("FLUCTARA_HIBP_ENABLED", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def hibp_range_url() -> str:
    """Return the HIBP Pwned Passwords range endpoint.

    A custom endpoint supports a controlled local protocol harness and an
    operator-managed HTTPS proxy. Production refuses plaintext transport.
    """
    value = os.environ.get("FLUCTARA_HIBP_RANGE_URL", HIBP_RANGE_URL).rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RuntimeError("FLUCTARA_HIBP_RANGE_URL must be an absolute HTTP(S) URL")
    if _production_mode() and parsed.scheme != "https":
        raise RuntimeError("FLUCTARA_HIBP_RANGE_URL must use HTTPS in production")
    return value


def hibp_timeout_seconds() -> float:
    """Return the bounded HIBP request timeout, defaulting to three seconds.

    Non-finite, non-positive, and above-30-second values fall back to the safe
    default so a configuration typo cannot turn password flows into an
    effectively unbounded external wait.
    """
    try:
        value = float(os.environ.get("FLUCTARA_HIBP_TIMEOUT_SECONDS", "3"))
    except ValueError:
        return 3.0
    return value if math.isfinite(value) and 0 < value <= 30 else 3.0


def webauthn_rp_id() -> str:
    """Return the WebAuthn relying-party identifier.

    Production must name the deployed registrable domain explicitly. Development
    uses ``localhost`` so local browser ceremonies remain possible.
    """
    value = os.environ.get("FLUCTARA_WEBAUTHN_RP_ID", "").strip().lower()
    if not value:
        if _production_mode():
            raise RuntimeError("FLUCTARA_WEBAUTHN_RP_ID must be explicit in production")
        return "localhost"
    domain_pattern = (
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
    )
    if len(value) > 253 or re.fullmatch(domain_pattern, value) is None:
        raise RuntimeError("FLUCTARA_WEBAUTHN_RP_ID must be a bare domain name")
    if _production_mode() and value == "localhost":
        raise RuntimeError("FLUCTARA_WEBAUTHN_RP_ID cannot be localhost in production")
    return value


_ANDROID_APK_KEY_HASH_PREFIX = "android:apk-key-hash:"
# Unpadded canonical base64url of a 32-byte SHA-256 digest (42 chars + 0-padded 43rd char).
_ANDROID_APK_KEY_HASH_RE = re.compile(r"^[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$")
_ZERO_AAGUID = "00000000-0000-0000-0000-000000000000"


def _validate_webauthn_origin(
    value: str,
    *,
    rp_id: str,
    env_name: str,
    allow_native_apk: bool,
) -> str:
    """Validate one WebAuthn browser or native-host origin against ``rp_id``."""
    candidate = value.strip()
    if allow_native_apk and candidate.startswith(_ANDROID_APK_KEY_HASH_PREFIX):
        digest_b64 = candidate[len(_ANDROID_APK_KEY_HASH_PREFIX) :]
        if _ANDROID_APK_KEY_HASH_RE.fullmatch(digest_b64) is None:
            raise RuntimeError(f"{env_name} contains an invalid android:apk-key-hash origin")
        return candidate

    normalised = candidate.rstrip("/")
    parsed = urlsplit(normalised)
    try:
        _port = parsed.port
    except ValueError:
        raise RuntimeError(f"{env_name} contains an invalid port") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError(f"{env_name} must be an absolute origin without a path")
    hostname = parsed.hostname.lower()
    if hostname != rp_id and not hostname.endswith(f".{rp_id}"):
        raise RuntimeError(f"{env_name} host must equal or be below the RP ID")
    if parsed.scheme != "https" and hostname != "localhost":
        raise RuntimeError(f"{env_name} must use HTTPS outside localhost")
    return normalised


def webauthn_origin() -> str:
    """Return and validate the primary browser origin accepted by WebAuthn."""
    value = os.environ.get("FLUCTARA_WEBAUTHN_ORIGIN", "").strip().rstrip("/")
    if not value:
        if _production_mode():
            raise RuntimeError("FLUCTARA_WEBAUTHN_ORIGIN must be explicit in production")
        return "http://localhost"
    return _validate_webauthn_origin(
        value,
        rp_id=webauthn_rp_id(),
        env_name="FLUCTARA_WEBAUTHN_ORIGIN",
        allow_native_apk=False,
    )


def webauthn_allowed_origins() -> list[str]:
    """Return the complete RP-bound origin allow-list for web and native hosts.

    Includes the primary browser origin from :func:`webauthn_origin` plus any
    comma-separated origins listed in ``FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS``.
    Native Android hosts may be authorised using W3C WebAuthn
    ``android:apk-key-hash:<base64url-sha256>`` origins, while web and desktop
    or Apple associated-domain hosts must be HTTPS origins at or beneath
    :func:`webauthn_rp_id`.

    Returns
    -------
    list[str]
        Deduplicated list of permitted WebAuthn client origins.
    """
    rp_id = webauthn_rp_id()
    origins: list[str] = [webauthn_origin()]
    raw = os.environ.get("FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS", "")
    for item in raw.split(","):
        if not item.strip():
            continue
        validated = _validate_webauthn_origin(
            item,
            rp_id=rp_id,
            env_name="FLUCTARA_WEBAUTHN_ALLOWED_ORIGINS",
            allow_native_apk=True,
        )
        if validated not in origins:
            origins.append(validated)
    return origins


def webauthn_mds3_policy_path() -> str | None:
    """Return the optional offline FIDO2 MDS3 metadata JSON file path.

    Returns
    -------
    str | None
        Configured filesystem path, or ``None`` when unset.
    """
    value = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_POLICY_PATH", "").strip()
    return value or None


def webauthn_mds3_policy_sha256() -> str | None:
    """Return the optional pinned SHA-256 hex digest authenticating the offline MDS3 file."""
    value = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256", "").strip().lower()
    if not value:
        return None
    if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise RuntimeError("FLUCTARA_WEBAUTHN_MDS3_POLICY_SHA256 must be a 64-character hex digest")
    return value


def webauthn_mds3_hmac_key() -> bytes | None:
    """Return the optional HMAC-SHA256 secret authenticating signed offline MDS3 envelopes."""
    value = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_HMAC_KEY", "").strip()
    return value.encode("utf-8") if value else None


def webauthn_mds3_public_key_pem() -> bytes | None:
    """Return the optional PEM public key authenticating signed offline MDS3 envelopes."""
    raw_pem = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PEM", "").strip()
    if raw_pem:
        return raw_pem.replace("\\n", "\n").encode("utf-8")
    key_path = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_PUBLIC_KEY_PATH", "").strip()
    if key_path:
        return Path(key_path).read_bytes()
    return None


def webauthn_mds3_min_no() -> int | None:
    """Return the optional minimum MDS3 BLOB sequence number (anti-rollback floor)."""
    raw = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_MIN_NO", "").strip()
    if not raw:
        return None
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise RuntimeError("FLUCTARA_WEBAUTHN_MDS3_MIN_NO must be a positive integer") from exc
    if parsed < 1:
        raise RuntimeError("FLUCTARA_WEBAUTHN_MDS3_MIN_NO must be >= 1")
    return parsed


def webauthn_default_tenant_profile() -> str | None:
    """Return the optional server-authoritative default tenant profile for new accounts."""
    raw = os.environ.get("FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE", "").strip().lower()
    if not raw:
        return None
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", raw):
        raise RuntimeError(
            "FLUCTARA_WEBAUTHN_DEFAULT_TENANT_PROFILE must match [a-z0-9][a-z0-9_-]{0,63}"
        )
    return raw


def webauthn_mds3_required_tenants() -> frozenset[str]:
    """Return normalised tenant profiles requiring FIDO2 MDS3 attestation.

    Reads comma-separated profile identifiers from
    ``FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS`` (for example
    ``"clinical,research"`` or ``"*"`` for every account).

    Returns
    -------
    frozenset[str]
        Lowercase tenant identifiers requiring direct certified attestation.
    """
    raw = os.environ.get("FLUCTARA_WEBAUTHN_MDS3_REQUIRED_TENANTS", "")
    return frozenset(item.strip().lower() for item in raw.split(",") if item.strip())


def webauthn_allowed_aaguids() -> frozenset[str]:
    """Return the optional allow-list of permitted authenticator AAGUIDs.

    Reads comma-separated RFC 4122 UUIDs from
    ``FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS`` and fails closed on malformed values
    or the all-zero AAGUID.

    Returns
    -------
    frozenset[str]
        Canonical lowercase UUID strings.

    Raises
    ------
    RuntimeError
        The configured WebAuthn authenticator allowlist is invalid.
    """
    raw = os.environ.get("FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS", "")
    allowed: set[str] = set()
    for item in raw.split(","):
        stripped = item.strip()
        if not stripped:
            continue
        try:
            normalised = str(uuid.UUID(stripped))
        except ValueError as exc:
            raise RuntimeError(
                "FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS must contain valid UUID values"
            ) from exc
        if normalised == _ZERO_AAGUID:
            raise RuntimeError(
                "FLUCTARA_WEBAUTHN_ALLOWED_AAGUIDS cannot include the all-zero AAGUID"
            )
        allowed.add(normalised)
    return frozenset(allowed)


def webauthn_rp_name() -> str:
    """Return the human-readable WebAuthn relying-party name."""
    value = os.environ.get("FLUCTARA_WEBAUTHN_RP_NAME", "Fluctara").strip()
    if not value or len(value) > 128:
        raise RuntimeError("FLUCTARA_WEBAUTHN_RP_NAME must contain 1 to 128 characters")
    return value


DEFAULT_CORS_ORIGINS = [
    "https://fluctara.com",
    "https://www.fluctara.com",
    "https://app.fluctara.com",
]

DEV_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
]


@dataclass
class FluctaraConfig:
    """Server settings resolved from ``FLUCTARA_*`` environment variables by :func:`load_config`."""

    sample_rate: int = 44100
    server_host: str = "0.0.0.0"  # nosec B104 — deploy bind; override via FLUCTARA_HOST
    server_port: int = 8000
    db_path: str = "fluctara.db"
    auth_db_path: str = "auth.db"
    billing_db_path: str = "billing.db"
    mail_db_path: str = "mail.db"
    rights_db_path: str = "rights.db"
    delivery_db_path: str = "delivery.db"
    evidence_graph_db_path: str = "evidence-graph.db"
    claim_lifecycle_db_path: str = "claim-lifecycle.db"
    log_level: str = "INFO"
    cors_origins: list[str] = field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))
    auth_secret: str | None = None
    trusted_proxies: frozenset[str] = field(default_factory=frozenset)
    privacy_hmac_key: str | None = None
    evidence_findings_min_aggregate_subjects: int = 5
    phi_encryption_key: str | None = None
    stream_token_secret: str | None = None
    stream_token_ttl_seconds: int = 21600
    metrics_enabled: bool = False
    sentry_dsn: str | None = None
    otel_endpoint: str | None = None
    redis_url: str | None = None
    shared_counters_db_path: str | None = None
    closedloop_state_db_path: str | None = None
    hibp_enabled: bool = False
    hibp_range_url: str = HIBP_RANGE_URL
    hibp_timeout_seconds: float = 3.0
    webauthn_rp_id: str = "localhost"
    webauthn_origin: str = "http://localhost"
    webauthn_allowed_origins: tuple[str, ...] = ("http://localhost",)
    webauthn_rp_name: str = "Fluctara"
    webauthn_mds3_policy_path: str | None = None
    webauthn_mds3_required_tenants: frozenset[str] = field(default_factory=frozenset)
    webauthn_allowed_aaguids: frozenset[str] = field(default_factory=frozenset)


def _default_origins() -> list[str]:
    origins = list(DEFAULT_CORS_ORIGINS)
    if os.environ.get("FLUCTARA_DEV_MODE", "") == "1":
        origins.extend(DEV_CORS_ORIGINS)
    return origins


def load_config() -> FluctaraConfig:
    """Load config from FLUCTARA_* environment variables with defaults."""
    origins_raw = os.environ.get("FLUCTARA_CORS_ORIGINS", "")
    origins = [o.strip() for o in origins_raw.split(",") if o.strip()] if origins_raw else None

    proxies_raw = os.environ.get("FLUCTARA_TRUSTED_PROXIES", "")
    proxies = frozenset(p.strip() for p in proxies_raw.split(",") if p.strip())

    # Preserve the established production error order for auxiliary stores,
    # then fail closed before any token secret can fall back to process-local
    # ephemeral material.
    configured_auth_db_path = auth_db_path()
    configured_billing_db_path = billing_db_path()
    configured_mail_db_path = mail_db_path()
    configured_rights_db_path = rights_db_path()
    configured_delivery_db_path = delivery_db_path()
    configured_evidence_graph_db_path = evidence_graph_db_path()
    configured_claim_lifecycle_db_path = claim_lifecycle_db_path()
    configured_auth_secret = auth_secret()
    if _production_mode() and not (configured_auth_secret and configured_auth_secret.strip()):
        raise RuntimeError("FLUCTARA_AUTH_SECRET must be explicit in production")
    configured_privacy_hmac_key = privacy_hmac_key()
    configured_evidence_findings_minimum = evidence_findings_min_aggregate_subjects()
    if _production_mode() and not configured_privacy_hmac_key:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must be explicit in production")
    if (
        _production_mode()
        and configured_privacy_hmac_key is not None
        and len(configured_privacy_hmac_key.encode()) < 32
    ):
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")

    config = FluctaraConfig(
        sample_rate=int(os.environ.get("FLUCTARA_SAMPLE_RATE", "44100")),
        server_host=os.environ.get("FLUCTARA_HOST", "0.0.0.0"),  # nosec B104
        server_port=int(os.environ.get("FLUCTARA_PORT", "8000")),
        db_path=db_path(),
        auth_db_path=configured_auth_db_path,
        billing_db_path=configured_billing_db_path,
        mail_db_path=configured_mail_db_path,
        rights_db_path=configured_rights_db_path,
        delivery_db_path=configured_delivery_db_path,
        evidence_graph_db_path=configured_evidence_graph_db_path,
        claim_lifecycle_db_path=configured_claim_lifecycle_db_path,
        log_level=log_level(),
        cors_origins=origins or _default_origins(),
        auth_secret=configured_auth_secret,
        trusted_proxies=proxies,
        privacy_hmac_key=configured_privacy_hmac_key,
        evidence_findings_min_aggregate_subjects=configured_evidence_findings_minimum,
        phi_encryption_key=phi_encryption_key(),
        stream_token_secret=os.environ.get("FLUCTARA_STREAM_TOKEN_SECRET"),
        stream_token_ttl_seconds=int(os.environ.get("FLUCTARA_STREAM_TOKEN_TTL_SECONDS", "21600")),
        metrics_enabled=metrics_enabled(),
        sentry_dsn=sentry_dsn(),
        otel_endpoint=otel_endpoint(),
        redis_url=redis_url(),
        shared_counters_db_path=shared_counters_db_path(),
        closedloop_state_db_path=closedloop_state_db_path(),
        hibp_enabled=hibp_enabled(),
        hibp_range_url=hibp_range_url(),
        hibp_timeout_seconds=hibp_timeout_seconds(),
        webauthn_rp_id=webauthn_rp_id(),
        webauthn_origin=webauthn_origin(),
        webauthn_allowed_origins=tuple(webauthn_allowed_origins()),
        webauthn_rp_name=webauthn_rp_name(),
        webauthn_mds3_policy_path=webauthn_mds3_policy_path(),
        webauthn_mds3_required_tenants=webauthn_mds3_required_tenants(),
        webauthn_allowed_aaguids=webauthn_allowed_aaguids(),
    )

    # Keep established configuration errors ahead of the new startup guard.
    if _production_mode() and not (config.phi_encryption_key and config.phi_encryption_key.strip()):
        raise RuntimeError("FLUCTARA_PHI_ENCRYPTION_KEY must be explicit in production")
    return config


def generative_model_path() -> str | None:
    """Return the server-configured ONNX path for generative soundscapes.

    Returns
    -------
    str | None
        Trimmed filesystem path from ``FLUCTARA_GENERATIVE_MODEL_PATH``, or
        ``None`` when unset or blank.
    """
    raw = os.environ.get("FLUCTARA_GENERATIVE_MODEL_PATH", "").strip()
    return raw or None


def generative_model_sha256() -> str | None:
    """Return the expected SHA-256 hex digest for the generative ONNX model.

    Returns
    -------
    str | None
        Trimmed digest from ``FLUCTARA_GENERATIVE_MODEL_SHA256``, or ``None``
        when unset or blank.
    """
    raw = os.environ.get("FLUCTARA_GENERATIVE_MODEL_SHA256", "").strip()
    return raw or None


def arcane_model_path() -> str | None:
    """Return the server-configured ONNX path for the local brain coach facade.

    Returns
    -------
    str | None
        Trimmed filesystem path from ``FLUCTARA_ARCANE_MODEL``, or ``None``
        when unset or blank.
    """
    raw = os.environ.get("FLUCTARA_ARCANE_MODEL", "").strip()
    return raw or None


def arcane_model_sha256() -> str | None:
    """Return the expected SHA-256 hex digest for the local brain coach ONNX model.

    Returns
    -------
    str | None
        Trimmed digest from ``FLUCTARA_ARCANE_MODEL_SHA256``, or ``None``
        when unset or blank.
    """
    raw = os.environ.get("FLUCTARA_ARCANE_MODEL_SHA256", "").strip()
    return raw or None
