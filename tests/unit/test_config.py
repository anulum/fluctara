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
    billing_db_path,
    load_config,
    mail_db_path,
    sibling_db_path,
)


def test_defaults() -> None:
    cfg = FluctaraConfig()
    assert cfg.sample_rate == 44100
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"
    assert cfg.auth_db_path == "auth.db"
    assert cfg.billing_db_path == "billing.db"
    assert cfg.mail_db_path == "mail.db"
    assert cfg.log_level == "INFO"
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_load_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_PORT", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)
    cfg = load_config()
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"
    assert cfg.auth_db_path == ":memory:"
    assert cfg.billing_db_path == ":memory:"
    assert cfg.mail_db_path == ":memory:"


def test_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_PORT", "9000")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/tmp/fluctara.db")
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/secure/auth.db")
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/secure/billing.db")
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/secure/mail.db")
    monkeypatch.setenv("FLUCTARA_SAMPLE_RATE", "48000")
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "DEBUG")
    cfg = load_config()
    assert cfg.server_port == 9000
    assert cfg.db_path == "/tmp/fluctara.db"
    assert cfg.auth_db_path == "/secure/auth.db"
    assert cfg.billing_db_path == "/secure/billing.db"
    assert cfg.mail_db_path == "/secure/mail.db"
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

    assert auth_db_path() == "/var/lib/fluctara/auth.db"
    assert billing_db_path() == "/var/lib/fluctara/billing.db"
    assert mail_db_path() == "/var/lib/fluctara/mail.db"


def test_auth_and_billing_db_paths_fall_back_beside_app_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)

    assert auth_db_path() == "/var/lib/fluctara/auth.db"
    assert billing_db_path() == "/var/lib/fluctara/billing.db"
    assert mail_db_path() == "/var/lib/fluctara/mail.db"


def test_production_mode_requires_explicit_auxiliary_db_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production refuses implicit sibling auth, billing, and mail database paths."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/lib/fluctara/app.db")
    monkeypatch.delenv("FLUCTARA_AUTH_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_BILLING_DB_PATH", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_DB_PATH", raising=False)

    with pytest.raises(RuntimeError, match="FLUCTARA_AUTH_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", "/var/lib/fluctara/auth.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_BILLING_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", "/var/lib/fluctara/billing.db")
    with pytest.raises(RuntimeError, match="FLUCTARA_MAIL_DB_PATH"):
        load_config()

    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", "/var/lib/fluctara/mail.db")
    assert load_config().mail_db_path == "/var/lib/fluctara/mail.db"
