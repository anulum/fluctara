# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — User-store provider tests
"""Tests for the process-wide user-store provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from fluctara.platform import user_store_provider as provider


@pytest.fixture(autouse=True)
def _clean_provider() -> None:
    provider.reset_user_store()
    yield
    provider.reset_user_store()


def test_returns_a_singleton(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    first = provider.get_user_store()
    second = provider.get_user_store()
    assert first is second


def test_reset_rebuilds_the_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    first = provider.get_user_store()
    provider.reset_user_store()
    assert provider.get_user_store() is not first


def test_in_memory_path_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_PATH", raising=False)
    assert provider._resolve_db_path() == ":memory:"


def test_in_memory_path_when_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", ":memory:")
    assert provider._resolve_db_path() == ":memory:"


def test_auth_db_sits_beside_the_orm_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_DB_PATH", "/var/data/fluctara.db")
    assert provider._resolve_db_path() == str(Path("/var/data/auth.db"))
