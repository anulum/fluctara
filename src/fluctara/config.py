# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Config
"""Centralized configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def sibling_db_path(filename: str) -> str:
    """A SQLite file beside the ORM database, or ``:memory:`` in dev/test.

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


def billing_db_path() -> str:
    """Return the configured SQLite path for durable billing state.

    The billing database is not yet used by the in-memory billing engine, but the
    path is part of the production contract and deploy environment. Exposing it
    through config keeps the future durable billing store from re-reading raw
    environment variables.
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


def _production_mode() -> bool:
    return os.environ.get("FLUCTARA_PRODUCTION", "").strip().lower() in {"1", "true", "yes"}


DEFAULT_CORS_ORIGINS = [
    "https://fluctara.com",
    "https://www.fluctara.com",
    "https://app.fluctara.com",
    "http://app.fluctara.com",
]

DEV_CORS_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:8000",
]


@dataclass
class FluctaraConfig:
    sample_rate: int = 44100
    server_host: str = "0.0.0.0"
    server_port: int = 8000
    db_path: str = "fluctara.db"
    auth_db_path: str = "auth.db"
    billing_db_path: str = "billing.db"
    mail_db_path: str = "mail.db"
    log_level: str = "INFO"
    cors_origins: list[str] = field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))
    auth_secret: str | None = None
    trusted_proxies: frozenset[str] = field(default_factory=frozenset)
    privacy_hmac_key: str | None = None
    stream_token_secret: str | None = None
    stream_token_ttl_seconds: int = 21600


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

    return FluctaraConfig(
        sample_rate=int(os.environ.get("FLUCTARA_SAMPLE_RATE", "44100")),
        server_host=os.environ.get("FLUCTARA_HOST", "0.0.0.0"),
        server_port=int(os.environ.get("FLUCTARA_PORT", "8000")),
        db_path=os.environ.get("FLUCTARA_DB_PATH", "fluctara.db"),
        auth_db_path=auth_db_path(),
        billing_db_path=billing_db_path(),
        mail_db_path=mail_db_path(),
        log_level=os.environ.get("FLUCTARA_LOG_LEVEL", "INFO"),
        cors_origins=origins or _default_origins(),
        auth_secret=os.environ.get("FLUCTARA_AUTH_SECRET"),
        trusted_proxies=proxies,
        privacy_hmac_key=os.environ.get("FLUCTARA_PRIVACY_HMAC_KEY"),
        stream_token_secret=os.environ.get("FLUCTARA_STREAM_TOKEN_SECRET"),
        stream_token_ttl_seconds=int(os.environ.get("FLUCTARA_STREAM_TOKEN_TTL_SECONDS", "21600")),
    )
