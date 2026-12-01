# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Config
"""Configuration helpers read their defaults and ``FLUCTARA_*`` overrides, failing closed."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from fluctara.config import (
    DEFAULT_CORS_ORIGINS,
    FluctaraConfig,
    audio_render_shutdown_seconds,
    audio_render_wait_seconds,
    audio_render_workers,
    auth_db_path,
    auth_secret,
    billing_db_path,
    claim_lifecycle_db_path,
    commerce_asset_root,
    commerce_checkout_environment,
    commerce_checkout_return_url,
    commerce_checkout_success_url,
    commerce_delivery_assets_map,
    commerce_object_storage_config,
    commerce_polar_access_token,
    commerce_polar_product_map,
    commerce_polar_webhook_secret,
    commerce_purchase_access_url,
    commerce_purchase_download_url,
    commerce_token_secret,
    db_path,
    delivery_db_path,
    evidence_findings_min_aggregate_subjects,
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
    webauthn_origin,
    webauthn_rp_id,
    webauthn_rp_name,
)


def test_commerce_token_secret_is_dedicated_and_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The commerce token secret is optional and read from its own variable, not the auth secret."""
    monkeypatch.delenv("FLUCTARA_COMMERCE_TOKEN_SECRET", raising=False)
    assert commerce_token_secret() is None
    monkeypatch.setenv("FLUCTARA_COMMERCE_TOKEN_SECRET", "commerce-only-secret")
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "different-auth-secret")
    assert commerce_token_secret() == "commerce-only-secret"


def test_commerce_checkout_environment_is_normalized_and_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The checkout environment defaults to sandbox, is normalised and rejects unknown values."""
    monkeypatch.delenv("FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT", raising=False)
    assert commerce_checkout_environment() == "sandbox"

    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT", "  PRODUCTION  ")
    assert commerce_checkout_environment() == "production"

    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_ENVIRONMENT", "live")
    with pytest.raises(RuntimeError, match="must be 'sandbox' or 'production'"):
        commerce_checkout_environment()


def test_commerce_provider_and_customer_urls_are_centralized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider credentials and customer URLs have their defaults and read their overrides."""
    for name in (
        "FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN",
        "FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET",
        "FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL",
        "FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL",
        "FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL",
        "FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    assert commerce_polar_access_token() is None
    assert commerce_polar_webhook_secret() is None
    assert (
        commerce_purchase_access_url()
        == "https://app.fluctara.com/api/v1/public-purchases/access-link/"
    )
    assert "{CHECKOUT_ID}" in commerce_checkout_success_url()
    assert commerce_checkout_return_url() == "https://fluctara.com/programmes/"
    assert commerce_purchase_download_url().startswith("https://app.fluctara.com/")

    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN", "polar-token")
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET", "polar-secret")
    monkeypatch.setenv("FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL", "https://example.test/access/")
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL", "https://example.test/success")
    monkeypatch.setenv("FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL", "https://example.test/return")
    monkeypatch.setenv(
        "FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL",
        "https://example.test/downloads/",
    )
    assert commerce_polar_access_token() == "polar-token"
    assert commerce_polar_webhook_secret() == "polar-secret"
    assert commerce_purchase_access_url() == "https://example.test/access/"
    assert commerce_checkout_success_url() == "https://example.test/success"
    assert commerce_checkout_return_url() == "https://example.test/return"
    assert commerce_purchase_download_url() == "https://example.test/downloads/"


@pytest.mark.parametrize(
    ("function", "environment", "invalid_values", "valid_value"),
    [
        (
            commerce_polar_product_map,
            "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON",
            [
                "{",
                "[]",
                "{}",
                '{"": "product"}',
                f'{{"{"s" * 129}": "product"}}',
                '{"sku": 1}',
                '{"sku": ""}',
                '{"sku": "product", "sku": "other"}',
                '{"sku": "product", "other": "product"}',
                '{" sku": "product"}',
                '{"sku": "product "}',
                f'{{"sku": "{"p" * 257}"}}',
            ],
            '{"sku": "product"}',
        ),
        (
            commerce_delivery_assets_map,
            "FLUCTARA_COMMERCE_DELIVERY_ASSETS_JSON",
            [
                "{",
                "[]",
                "{}",
                '{"": "asset"}',
                f'{{"{"s" * 129}": "asset"}}',
                '{"sku": "asset"}',
                '{"sku": []}',
                '{"sku": [""]}',
                '{"sku": ["asset", "asset"]}',
                f'{{"sku": ["{"a" * 129}"]}}',
            ],
            '{"sku": ["asset-b", "asset-a"]}',
        ),
    ],
)
def test_commerce_maps_reject_every_incomplete_shape(
    monkeypatch: pytest.MonkeyPatch,
    function: Callable[[], dict[str, str] | dict[str, tuple[str, ...]]],
    environment: str,
    invalid_values: list[str],
    valid_value: str,
) -> None:
    """SKU maps are empty when unset, refuse every malformed JSON shape and accept a valid map."""
    monkeypatch.delenv(environment, raising=False)
    assert function() == {}
    for invalid in invalid_values:
        monkeypatch.setenv(environment, invalid)
        with pytest.raises(RuntimeError):
            function()
    monkeypatch.setenv(environment, valid_value)
    assert function() == (
        {"sku": "product"} if "POLAR" in environment else {"sku": ("asset-a", "asset-b")}
    )


def test_private_object_storage_configuration_is_all_or_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Object storage is disabled when unset, refused when partial, and needs an integer TTL."""
    names = {
        "FLUCTARA_COMMERCE_OBJECT_ENDPOINT": "https://s3.eu-central-1.example.invalid",
        "FLUCTARA_COMMERCE_OBJECT_REGION": "eu-central-1",
        "FLUCTARA_COMMERCE_OBJECT_BUCKET": "private-bucket",
        "FLUCTARA_COMMERCE_OBJECT_PREFIX": "paid/v1",
        "FLUCTARA_COMMERCE_OBJECT_ACCESS_KEY": "access",
        "FLUCTARA_COMMERCE_OBJECT_SECRET_KEY": "secret",
    }
    for name in names:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS", raising=False)
    assert commerce_object_storage_config() is None

    monkeypatch.setenv("FLUCTARA_COMMERCE_OBJECT_REGION", "eu-central-1")
    with pytest.raises(RuntimeError, match="configured completely"):
        commerce_object_storage_config()
    for name, value in names.items():
        monkeypatch.setenv(name, f"  {value}  ")
    monkeypatch.setenv("FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS", "invalid")
    with pytest.raises(RuntimeError, match="integer"):
        commerce_object_storage_config()
    monkeypatch.setenv("FLUCTARA_COMMERCE_OBJECT_URL_TTL_SECONDS", "120")
    configured = commerce_object_storage_config()
    assert configured is not None
    assert configured["endpoint_url"] == "https://s3.eu-central-1.example.invalid"
    assert configured["authorization_seconds"] == 120


def test_legacy_asset_root_is_absolute_or_disabled(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The asset root is disabled when unset and must be an absolute path."""
    monkeypatch.delenv("FLUCTARA_COMMERCE_ASSET_ROOT", raising=False)
    assert commerce_asset_root() is None
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", "relative")
    with pytest.raises(RuntimeError, match="absolute path"):
        commerce_asset_root()
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", str(tmp_path))
    assert commerce_asset_root() == tmp_path


def test_defaults() -> None:
    """A default configuration carries the documented values."""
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
    assert cfg.evidence_findings_min_aggregate_subjects == 5
    assert cfg.claim_lifecycle_db_path == "claim-lifecycle.db"
    assert cfg.log_level == "INFO"
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_load_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loading without overrides keeps the main database and puts auxiliary stores in memory."""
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
    """Every database path, port, sample rate and log level is read from the environment."""
    monkeypatch.setenv("FLUCTARA_PORT", "9000")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/tmp/fluctara.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/secure/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/secure/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/secure/mail.db")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", "/secure/rights.db")
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", "/secure/delivery.db")
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", "/secure/evidence-graph.db")
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", "/secure/claim-lifecycle.db")
    monkeypatch.setenv("FLUCTARA_EVIDENCE_FINDINGS_MIN_AGGREGATE_SUBJECTS", "12")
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
    assert cfg.evidence_findings_min_aggregate_subjects == 12
    assert cfg.sample_rate == 48000
    assert cfg.log_level == "DEBUG"


@pytest.mark.parametrize("value", ["4", "101", "not-an-integer"])
def test_evidence_finding_aggregate_threshold_is_bounded(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """The privacy threshold accepts only integers from five through one hundred."""
    monkeypatch.setenv("FLUCTARA_EVIDENCE_FINDINGS_MIN_AGGREGATE_SUBJECTS", value)
    with pytest.raises(RuntimeError, match="must be"):
        evidence_findings_min_aggregate_subjects()


def test_cors_origins_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A comma-separated CORS list is split and trimmed."""
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "https://a.com, https://b.com")
    cfg = load_config()
    assert cfg.cors_origins == ["https://a.com", "https://b.com"]


def test_cors_origins_default_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty CORS variable falls back to the production origins."""
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "")
    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    cfg = load_config()
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_dev_mode_adds_local_cors_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Development mode adds the local origins."""
    monkeypatch.delenv("FLUCTARA_CORS_ORIGINS", raising=False)
    monkeypatch.setenv("FLUCTARA_DEV_MODE", "1")

    cfg = load_config()

    assert "http://localhost:3000" in cfg.cors_origins
    assert "http://localhost:5173" in cfg.cors_origins


def test_sibling_db_path_in_memory_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a main database path, sibling stores are in memory."""
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    assert sibling_db_path("outcomes.db") == ":memory:"


def test_sibling_db_path_explicit_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    """An in-memory main database keeps sibling stores in memory."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    assert sibling_db_path("auth.db") == ":memory:"


def test_sibling_db_path_beside_orm_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sibling stores are placed in the main database's directory."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/opt/fluctara/data/fluctara.db")
    assert sibling_db_path("outcomes.db") == "/opt/fluctara/data/outcomes.db"
    assert sibling_db_path("auth.db") == "/opt/fluctara/data/auth.db"


def test_auth_and_billing_db_paths_prefer_explicit_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit auxiliary database paths win over derived ones."""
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
    """Unset auxiliary database paths are derived beside the application database."""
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
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", " synthetic-phi-key ")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.com")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://fluctara.com")
    assert load_config().mail_db_path == "/var/lib/fluctara/mail.db"
    assert load_config().rights_db_path == "/var/lib/fluctara/rights.db"
    assert load_config().delivery_db_path == "/var/lib/fluctara/delivery.db"
    assert load_config().evidence_graph_db_path == "/var/lib/fluctara/evidence-graph.db"
    assert load_config().claim_lifecycle_db_path == "/var/lib/fluctara/claim-lifecycle.db"
    assert load_config().phi_encryption_key == " synthetic-phi-key "


def test_production_mode_requires_explicit_auth_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production refuses to start without an explicit auth secret."""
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
    """Production refuses to start without a privacy HMAC key."""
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
    """Breached-password checks are off by default and read a trimmed endpoint and the timeout."""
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
    """Out-of-range or unparsable timeouts fall back to three seconds."""
    monkeypatch.setenv("FLUCTARA_HIBP_TIMEOUT_SECONDS", value)
    assert hibp_timeout_seconds() == 3.0


def test_production_hibp_endpoint_requires_https(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production refuses a plain-HTTP breached-password endpoint."""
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


def test_hibp_endpoint_requires_an_absolute_http_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A breached-password endpoint that is not an absolute URL is refused."""
    monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", "not-an-origin")
    with pytest.raises(RuntimeError, match="absolute HTTP"):
        hibp_range_url()


def test_webauthn_relying_party_id_is_explicit_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The RP ID is a lower-cased bare domain, explicit and not localhost in production."""
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_ID", raising=False)
    assert webauthn_rp_id() == "localhost"
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "Login.Fluctara.COM")
    assert webauthn_rp_id() == "login.fluctara.com"
    for invalid in ("-bad.example", "bad_.example", "a" * 254):
        monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", invalid)
        with pytest.raises(RuntimeError, match="bare domain"):
            webauthn_rp_id()

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_ID", raising=False)
    with pytest.raises(RuntimeError, match="explicit in production"):
        webauthn_rp_id()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "localhost")
    with pytest.raises(RuntimeError, match="cannot be localhost"):
        webauthn_rp_id()


@pytest.mark.parametrize(
    "origin",
    [
        "ftp://fluctara.com",
        "https:///missing-host",
        "https://user@fluctara.com",
        "https://user:pass@fluctara.com",
        "https://fluctara.com/path",
        "https://fluctara.com?query=1",
        "https://fluctara.com#fragment",
    ],
)
def test_webauthn_origin_rejects_every_non_origin_shape(
    monkeypatch: pytest.MonkeyPatch,
    origin: str,
) -> None:
    """An origin with another scheme, no host, credentials, path, query or fragment fails."""
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.com")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", origin)
    with pytest.raises(RuntimeError, match="absolute origin"):
        webauthn_origin()


def test_webauthn_origin_enforces_port_host_transport_and_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The origin needs a valid port, a host within the RP ID, HTTPS, and a production value."""
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_ID", raising=False)
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ORIGIN", raising=False)
    assert webauthn_origin() == "http://localhost"

    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_ID", "fluctara.com")
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://fluctara.com:invalid")
    with pytest.raises(RuntimeError, match="invalid port"):
        webauthn_origin()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://other.example")
    with pytest.raises(RuntimeError, match="equal or be below"):
        webauthn_origin()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "http://fluctara.com")
    with pytest.raises(RuntimeError, match="HTTPS outside"):
        webauthn_origin()
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_ORIGIN", "https://login.fluctara.com/")
    assert webauthn_origin() == "https://login.fluctara.com"

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_ORIGIN", raising=False)
    with pytest.raises(RuntimeError, match="explicit in production"):
        webauthn_origin()


def test_webauthn_relying_party_name_is_nonempty_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The relying-party name defaults to Fluctara, is trimmed, and must be 1 to 128 characters."""
    monkeypatch.delenv("FLUCTARA_WEBAUTHN_RP_NAME", raising=False)
    assert webauthn_rp_name() == "Fluctara"
    monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_NAME", "  Fluctara Research  ")
    assert webauthn_rp_name() == "Fluctara Research"
    for invalid in ("", "x" * 129):
        monkeypatch.setenv("FLUCTARA_WEBAUTHN_RP_NAME", invalid)
        with pytest.raises(RuntimeError, match="1 to 128"):
            webauthn_rp_name()


# --- Single-read-site field helpers (the os.environ-bypass fix) ------------------
#
# Every leaf consumer of these four config-mirrored values now routes through one
# read site in ``config``. The tests pin both the default (env unset) and the
# explicit (env set) branch of each helper so the centralisation cannot silently
# regress to a hard-coded value or a stale default.


def test_db_path_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The application database path has a default and reads its override."""
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    assert db_path() == "fluctara.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    assert db_path() == "/var/lib/fluctara/app.db"


def test_auth_secret_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The auth secret is unset by default and reads its variable."""
    monkeypatch.delenv("FLUCTARA_AUTH_SECRET", raising=False)
    assert auth_secret() is None
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", "s3cret")
    assert auth_secret() == "s3cret"


def test_token_signing_helpers_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Signing key, key ID and verification keys are unset by default and read their variables."""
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
    """Accepted true spellings enable legacy HMAC tokens."""
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", value)
    assert token_accept_legacy_hmac() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "FALSE"])
def test_legacy_hmac_flag_false_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Accepted false spellings disable legacy HMAC tokens."""
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", value)
    assert token_accept_legacy_hmac() is False


def test_legacy_hmac_flag_defaults_true_and_rejects_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy HMAC tokens are accepted by default and a non-boolean value is refused."""
    monkeypatch.delenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", raising=False)
    assert token_accept_legacy_hmac() is True
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "sometimes")
    with pytest.raises(RuntimeError, match="must be a boolean"):
        token_accept_legacy_hmac()


def test_privacy_hmac_key_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The privacy HMAC key is unset by default and reads its variable."""
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    assert privacy_hmac_key() is None
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "hmac-key")
    assert privacy_hmac_key() == "hmac-key"


def test_log_level_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The log level defaults to INFO and reads its override."""
    monkeypatch.delenv("FLUCTARA_LOG_LEVEL", raising=False)
    assert log_level() == "INFO"
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "DEBUG")
    assert log_level() == "DEBUG"


def test_log_format_json_default_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Log output is console by default and JSON only when requested."""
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


@pytest.mark.parametrize(
    "accessor,name,default,maximum",
    [
        (audio_render_workers, "FLUCTARA_AUDIO_RENDER_WORKERS", 1, 8),
        (audio_render_wait_seconds, "FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", 20, 25),
        (audio_render_shutdown_seconds, "FLUCTARA_AUDIO_RENDER_SHUTDOWN_SECONDS", 30, 3600),
    ],
)
def test_audio_render_queue_settings_are_bounded(
    monkeypatch: pytest.MonkeyPatch,
    accessor: Callable[[], int],
    name: str,
    default: int,
    maximum: int,
) -> None:
    """Queue settings default conservatively, accept their bounds and refuse anything else."""
    monkeypatch.delenv(name, raising=False)
    assert accessor() == default
    monkeypatch.setenv(name, "  ")
    assert accessor() == default
    monkeypatch.setenv(name, str(maximum))
    assert accessor() == maximum
    for invalid in (str(maximum + 1), "-1", "1.5", "many"):
        monkeypatch.setenv(name, invalid)
        with pytest.raises(ValueError, match=name):
            accessor()
    minimum = 1 if name.endswith("WORKERS") else 0
    monkeypatch.setenv(name, str(minimum))
    assert accessor() == minimum
    if minimum:
        monkeypatch.setenv(name, "0")
        with pytest.raises(ValueError, match="between 1 and 8"):
            accessor()
