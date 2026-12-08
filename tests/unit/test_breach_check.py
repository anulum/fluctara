# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test breached password screening

from __future__ import annotations

import hashlib
import logging

import pytest

from fluctara.platform.breach_check import (
    BreachedPasswordError,
    ensure_password_not_breached,
    password_breach_count,
)
from tests.fixtures.hibp_server import expected_prefix, run_hibp_server


def test_range_query_sends_only_five_character_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = "breached-and-private-password"
    with run_hibp_server(password, count=73) as server:
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)

        assert password_breach_count(password) == 73

    assert len(server.requests) == 1
    request = server.requests[0]
    assert request.path == f"/range/{expected_prefix(password)}"
    assert request.headers["add-padding"] == "true"
    assert request.headers["user-agent"].startswith("Fluctara-")
    full_digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    request_material = f"{request.path} {request.headers}"
    assert password not in request_material
    assert full_digest not in request_material
    assert full_digest[5:] not in request_material


def test_nonmatching_range_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    with run_hibp_server("different-password") as server:
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        assert password_breach_count("safe-password") == 0


def test_provider_failure_fails_open_with_operator_signal(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with run_hibp_server("password", status_code=503) as server:
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        caplog.set_level(logging.WARNING)
        assert password_breach_count("password") is None

    assert "HIBP password screening unavailable" in caplog.text


def test_malformed_matching_count_fails_open(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with run_hibp_server("password", malformed_count=True) as server:
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        caplog.set_level(logging.WARNING)
        assert password_breach_count("password") is None

    assert "invalid match count" in caplog.text


def test_invalid_range_url_fails_open_without_echoing_url(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", "not-a-url")
    caplog.set_level(logging.WARNING)

    assert password_breach_count("password") is None
    assert "RuntimeError" in caplog.text
    assert "not-a-url" not in caplog.text


def test_enabled_check_rejects_match(monkeypatch: pytest.MonkeyPatch) -> None:
    with run_hibp_server("password") as server:
        monkeypatch.setenv("FLUCTARA_HIBP_ENABLED", "true")
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        with pytest.raises(BreachedPasswordError):
            ensure_password_not_breached("password")


def test_enabled_check_allows_nonmatching_password(monkeypatch: pytest.MonkeyPatch) -> None:
    with run_hibp_server("different-password") as server:
        monkeypatch.setenv("FLUCTARA_HIBP_ENABLED", "true")
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        ensure_password_not_breached("safe-password")


def test_disabled_check_has_no_network_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled screening makes no request even to a reachable provider that would fail open."""
    monkeypatch.delenv("FLUCTARA_HIBP_ENABLED", raising=False)
    with run_hibp_server("password", status_code=503) as server:
        monkeypatch.setenv("FLUCTARA_HIBP_RANGE_URL", server.range_url)
        ensure_password_not_breached("password")
    assert server.requests == []
