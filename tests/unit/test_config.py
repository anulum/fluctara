# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.config import DEFAULT_CORS_ORIGINS, FluctaraConfig, load_config


def test_defaults():
    cfg = FluctaraConfig()
    assert cfg.sample_rate == 44100
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"
    assert cfg.log_level == "INFO"
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS


def test_load_defaults(monkeypatch):
    monkeypatch.delenv("FLUCTARA_PORT", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    cfg = load_config()
    assert cfg.server_port == 8000
    assert cfg.db_path == "fluctara.db"


def test_load_from_env(monkeypatch):
    monkeypatch.setenv("FLUCTARA_PORT", "9000")
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/tmp/fluctara.db")
    monkeypatch.setenv("FLUCTARA_SAMPLE_RATE", "48000")
    monkeypatch.setenv("FLUCTARA_LOG_LEVEL", "DEBUG")
    cfg = load_config()
    assert cfg.server_port == 9000
    assert cfg.db_path == "/tmp/fluctara.db"
    assert cfg.sample_rate == 48000
    assert cfg.log_level == "DEBUG"


def test_cors_origins_from_env(monkeypatch):
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "https://a.com, https://b.com")
    cfg = load_config()
    assert cfg.cors_origins == ["https://a.com", "https://b.com"]


def test_cors_origins_default_when_empty(monkeypatch):
    monkeypatch.setenv("FLUCTARA_CORS_ORIGINS", "")
    cfg = load_config()
    assert cfg.cors_origins == DEFAULT_CORS_ORIGINS
