# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Config

from __future__ import annotations

import pytest

from fluctara.config import (
    DEFAULT_CORS_ORIGINS,
    FluctaraConfig,
    auth_db_path,
    auth_secret,
    billing_db_path,
    claim_lifecycle_db_path,
    commerce_token_secret,
    db_path,
    delivery_db_path,
    evidence_graph_db_path,
    hibp_enabled,
    hibp_range_url,
    hibp_timeout_seconds,
    load_config,
    log_format_json,
    log_level,
    mail_db_path,
    privacy_hmac_key,
    rights_db_path,
    sibling_db_path,
    token_accept_legacy_hmac,
    token_signing_kid,
    token_signing_private_key,
    token_verify_keys,
)


def test_commerce_token_secret_is_dedicated_and_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_COMMERCE_TOKEN_SECRET", raising=False)
    assert commerce_token_secret() is None
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "commerce-only-secret")
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "different-auth-secret")
    assert commerce_token_secret() == "commerce-only-secret"


def test_defaults() -> None:
    cfg = FluctaraConfig()
    assert cfg.sample_rate == 44100
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"
    assert cfg.auth_db_path == "auth.db"
    assert cfg.billing_db_path == "billing.db"
    assert cfg.mail_db_path == "mail.db"
    assert cfg.rights_db_path == "rights.db"
    assert cfg.delivery_db_path == "delivery.db"
    assert cfg.evidence_graph_db_path == "evidence-graph.db"
    assert cfg.claim_lifecycle_db_path == "claim-lifecycle.db"
    assert cfg.log_level == "INFO"
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_load_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PORT", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_RIGHTS_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_DELIVERY_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", raising=False)
    cfg = load_config()
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"
    assert cfg.auth_db_path == ":memory:"
    assert cfg.billing_db_path == ":memory:"
    assert cfg.mail_db_path == ":memory:"
    assert cfg.rights_db_path == ":memory:"
    assert cfg.delivery_db_path == ":memory:"
    assert cfg.evidence_graph_db_path == ":memory:"
    assert cfg.claim_lifecycle_db_path == ":memory:"


def test_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PORT", "9000")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/tmp/fluctara.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/secure/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/secure/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/secure/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/secure/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/secure/delivery.db")
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", "/secure/evidence-graph.db")
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", "/secure/claim-lifecycle.db")
    monkeypatch.setenv("FLUCTARA_SAMPLE_RATE", "48000")
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "DEBUG")
    cfg = load_config()
    assert cfg.server_port == 9000
    assert cfg.db_path == "/tmp/fluctara.db"
    assert cfg.auth_db_path == "/secure/auth.db"
    assert cfg.billing_db_path == "/secure/billing.db"
    assert cfg.mail_db_path == "/secure/mail.db"
    assert cfg.rights_db_path == "/secure/rights.db"
    assert cfg.delivery_db_path == "/secure/delivery.db"
    assert cfg.evidence_graph_db_path == "/secure/evidence-graph.db"
    assert cfg.claim_lifecycle_db_path == "/secure/claim-lifecycle.db"
    assert cfg.sample_rate == 48000
    assert cfg.log_level == "DEBUG"


def test_cors_origins_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "https://a.com, https://b.com")
    cfg = load_config()
    assert cfg.cors_origins == ["https://a.com", "https://b.com"]


def test_cors_origins_default_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "")
    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    cfg = load_config()
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_dev_mode_adds_local_cors_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_CORS_ORIGINS", raising=False)
    monkeypatch.setenv("FLUCTARA_DEV_MODE", "1")

    cfg = load_config()

    assert "http://localhost:3000" in cfg.cors_origins
    assert "http://localhost:5173" in cfg.cors_origins


def test_sibling_db_path_in_memory_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    assert sibling_db_path("outcomes.db") == ":memory:"


def test_sibling_db_path_explicit_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    assert sibling_db_path("auth.db") == ":memory:"


def test_sibling_db_path_beside_orm_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/opt/fluctara/data/fluctara.db")
    assert sibling_db_path("outcomes.db") == "/opt/fluctara/data/outcomes.db"
    assert sibling_db_path("auth.db") == "/opt/fluctara/data/auth.db"


def test_auth_and_billing_db_paths_prefer_explicit_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/var/lib/fluctara/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/var/lib/fluctara/delivery.db")
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "/var/lib/fluctara/evidence-graph.db",
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        "/var/lib/fluctara/claim-lifecycle.db",
    )

    assert auth_db_path() == "/var/lib/fluctara/auth.db"
    assert billing_db_path() == "/var/lib/fluctara/billing.db"
    assert mail_db_path() == "/var/lib/fluctara/mail.db"
    assert rights_db_path() == "/var/lib/fluctara/rights.db"
    assert delivery_db_path() == "/var/lib/fluctara/delivery.db"
    assert evidence_graph_db_path() == "/var/lib/fluctara/evidence-graph.db"
    assert claim_lifecycle_db_path() == "/var/lib/fluctara/claim-lifecycle.db"


def test_auth_and_billing_db_paths_fall_back_beside_app_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_RIGHTS_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_DELIVERY_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", raising=False)

    assert auth_db_path() == "/var/lib/fluctara/auth.db"
    assert billing_db_path() == "/var/lib/fluctara/billing.db"
    assert mail_db_path() == "/var/lib/fluctara/mail.db"
    assert rights_db_path() == "/var/lib/fluctara/rights.db"
    assert delivery_db_path() == "/var/lib/fluctara/delivery.db"
    assert evidence_graph_db_path() == "/var/lib/fluctara/evidence-graph.db"
    assert claim_lifecycle_db_path() == "/var/lib/fluctara/claim-lifecycle.db"


def test_production_mode_requires_explicit_auxiliary_db_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production refuses every implicit auxiliary database path."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_RIGHTS_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_DELIVERY_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", raising=False)

    with pytest.raises(RuntimeError, match="FLUCTARA_AUTH_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_BILLING_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_MAIL_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_RIGHTS_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/var/lib/fluctara/rights.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_DELIVERY_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/var/lib/fluctara/delivery.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_EVIDENCE_GRAPH_DB_PATH"):
        load_config()

    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "/var/lib/fluctara/evidence-graph.db",
    )
    with pytest.raises(RuntimeError, match="FLUCTARA_CLAIM_LIFECYCLE_DB_PATH"):
        load_config()

    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        "/var/lib/fluctara/claim-lifecycle.db",
    )
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "production-secret")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "p" * 32)
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.com")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://fluctara.com")
    assert load_config().mail_db_path == "/var/lib/fluctara/mail.db"
    assert load_config().rights_db_path == "/var/lib/fluctara/rights.db"
    assert load_config().delivery_db_path == "/var/lib/fluctara/delivery.db"
    assert load_config().evidence_graph_db_path == "/var/lib/fluctara/evidence-graph.db"
    assert load_config().claim_lifecycle_db_path == "/var/lib/fluctara/claim-lifecycle.db"


def test_production_mode_requires_explicit_auth_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/var/lib/fluctara/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/var/lib/fluctara/delivery.db")
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "/var/lib/fluctara/evidence-graph.db",
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        "/var/lib/fluctara/claim-lifecycle.db",
    )
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "   ")

    with pytest.raises(RuntimeError, match="FLUCTARA_AUTH_SECRET"):
        load_config()


def test_production_mode_requires_strong_privacy_hmac_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/var/lib/fluctara/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/var/lib/fluctara/delivery.db")
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "/var/lib/fluctara/evidence-graph.db",
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        "/var/lib/fluctara/claim-lifecycle.db",
    )
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "production-secret")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)

    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY"):
        load_config()

    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "too-short")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        load_config()


def test_hibp_config_defaults_and_explicit_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_HIBP_ENABLED", raising=False)
    monkeypatch.delenv("FLUCTARA_HIBP_RANGE_URL", raising=False)
    monkeypatch.delenv("FLUCTARA_HIBP_TIMEOUT_SECONDS", raising=False)
    assert hibp_enabled() is False
    assert hibp_range_url() == "https://api.pwnedpasswords.com/range"
    assert hibp_timeout_seconds() == 3.0

    monkeypatch.setenv("FLUCTARA_HIBP_ENABLED", "yes")
    monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", "https://hibp-proxy.example/range/")
    monkeypatch.setenv("FLUCTARA_HIBP_TIMEOUT_SECONDS", "1.5")
    cfg = load_config()
    assert cfg.hibp_enabled is True
    assert cfg.hibp_range_url == "https://hibp-proxy.example/range"
    assert cfg.hibp_timeout_seconds == 1.5


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "31", "not-a-number"])
def test_hibp_timeout_rejects_unbounded_or_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("FLUCTARA_HIBP_TIMEOUT_SECONDS", value)
    assert hibp_timeout_seconds() == 3.0


def test_production_hibp_endpoint_requires_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/var/lib/fluctara/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/var/lib/fluctara/delivery.db")
    monkeypatch.setenv(
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "/var/lib/fluctara/evidence-graph.db",
    )
    monkeypatch.setenv(
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
        "/var/lib/fluctara/claim-lifecycle.db",
    )
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "production-secret")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "p" * 32)
    monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", "http://hibp-proxy.example/range")

    with pytest.raises(RuntimeError, match="must use HTTPS"):
        load_config()


# --- Single-read-site field helpers (the os.environ-bypass fix) ------------------
#
# Every leaf consumer of these four config-mirrored values now routes through one
# read site in ``config``. The tests pin both the default (env unset) and the
# explicit (env set) branch of each helper so the centralisation cannot silently
# regress to a hard-coded value or a stale default.


def test_db_path_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    assert db_path() == "fluctara.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    assert db_path() == "/var/lib/fluctara/app.db"


def test_auth_secret_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_AUTH_SECRET", raising=False)
    assert auth_secret() is None
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "s3cret")
    assert auth_secret() == "s3cret"


def test_token_signing_helpers_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_VERIFY_KEYS", raising=False)
    assert token_signing_private_key() is None
    assert token_signing_kid() is None
    assert token_verify_keys() is None

    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "private")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "active")
    monkeypatch.setenv("FLUCTARA_TOKEN_VERIFY_KEYS", '{"old":"public"}')
    assert token_signing_private_key() == "private"
    assert token_signing_kid() == "active"
    assert token_verify_keys() == '{"old":"public"}'


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE"])
def test_legacy_hmac_flag_true_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", value)
    assert token_accept_legacy_hmac() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "FALSE"])
def test_legacy_hmac_flag_false_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", value)
    assert token_accept_legacy_hmac() is False


def test_legacy_hmac_flag_defaults_true_and_rejects_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", raising=False)
    assert token_accept_legacy_hmac() is True
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "sometimes")
    with pytest.raises(RuntimeError, match="must be a boolean"):
        token_accept_legacy_hmac()


def test_privacy_hmac_key_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    assert privacy_hmac_key() is None
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "hmac-key")
    assert privacy_hmac_key() == "hmac-key"


def test_log_level_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_LOG_LEVEL", raising=False)
    assert log_level() == "INFO"
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "DEBUG")
    assert log_level() == "DEBUG"


def test_log_format_json_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_LOG_FORMAT", raising=False)
    assert log_format_json() is False
    monkeypatch.setenv("FLUCTARA_LOG_FORMAT", "console")
    assert log_format_json() is False
    monkeypatch.setenv("FLUCTARA_LOG_FORMAT", "json")
    assert log_format_json() is True


def test_load_config_threads_field_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dataclass is populated from the same helpers leaf modules read."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "cfg-secret")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "cfg-hmac")
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "WARNING")

    cfg = load_config()

    assert cfg.db_path == db_path()
    assert cfg.auth_secret == auth_secret() == "cfg-secret"
    assert cfg.privacy_hmac_key == privacy_hmac_key() == "cfg-hmac"
    assert cfg.log_level == log_level() == "WARNING"
