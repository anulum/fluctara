# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace Route Authz
"""Ownership guards and the public projection for the marketplace routes.

Exercises the route-layer helpers directly against a stub engine so every
branch of the authorization logic — missing, unowned, orphaned, and owned — is
covered without standing up an app or a database.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from fastapi import HTTPException

from fluctara.api.v1.marketplace import (
    _owned_developer,
    _owned_plugin,
    _public_developer,
)
from fluctara.marketplace.orm_store import ORMPluginStore


class _StubEngine:
    """Minimal engine exposing only the lookups the guards call."""

    def __init__(
        self,
        developers: dict[str, dict[str, Any]] | None = None,
        plugins: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self._developers = developers or {}
        self._plugins = plugins or {}

    def get_developer(self, developer_id: str) -> dict[str, Any] | None:
        return self._developers.get(developer_id)

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        return self._plugins.get(plugin_id)


def _engine(
    developers: dict[str, dict[str, Any]] | None = None,
    plugins: dict[str, dict[str, Any]] | None = None,
) -> ORMPluginStore:
    # The guards only ever call get_developer/get_plugin, which the stub provides.
    return cast(ORMPluginStore, _StubEngine(developers, plugins))


class TestPublicDeveloper:
    def test_strips_the_private_account_earnings_and_grant_fields(self) -> None:
        redacted = _public_developer(
            {
                "developer_id": "d1",
                "display_name": "Dev",
                "tier": "free",
                "plugin_count": 3,
                "user_id": "secret-owner",
                "total_revenue": 4200,
                "tier_grants": [{"tier": "free", "granted_by": "operator-1"}],
            }
        )
        assert redacted == {
            "developer_id": "d1",
            "display_name": "Dev",
            "tier": "free",
            "plugin_count": 3,
        }

    def test_is_a_copy_that_keeps_all_public_fields(self) -> None:
        source = {"developer_id": "d1", "display_name": "Dev"}
        result = _public_developer(source)
        assert result == source
        assert result is not source


class TestOwnedDeveloper:
    def test_missing_developer_is_404(self) -> None:
        with pytest.raises(HTTPException) as exc:
            _owned_developer(_engine(), "nope", "alice")
        assert exc.value.status_code == 404

    def test_unowned_developer_is_403(self) -> None:
        eng = _engine(developers={"d1": {"developer_id": "d1", "user_id": "alice"}})
        with pytest.raises(HTTPException) as exc:
            _owned_developer(eng, "d1", "mallory")
        assert exc.value.status_code == 403

    def test_owner_gets_the_developer_back(self) -> None:
        dev = {"developer_id": "d1", "user_id": "alice"}
        assert _owned_developer(_engine(developers={"d1": dev}), "d1", "alice") is dev


class TestOwnedPlugin:
    def test_missing_plugin_is_404(self) -> None:
        with pytest.raises(HTTPException) as exc:
            _owned_plugin(_engine(), "nope", "alice")
        assert exc.value.status_code == 404

    def test_orphan_plugin_whose_developer_is_gone_is_403(self) -> None:
        # The developer row was removed but the plugin lingers: no owner resolves,
        # so nobody may push versions to it.
        eng = _engine(plugins={"p1": {"plugin_id": "p1", "developer_id": "d1"}})
        with pytest.raises(HTTPException) as exc:
            _owned_plugin(eng, "p1", "alice")
        assert exc.value.status_code == 403

    def test_plugin_owned_by_another_developer_is_403(self) -> None:
        eng = _engine(
            developers={"d1": {"developer_id": "d1", "user_id": "alice"}},
            plugins={"p1": {"plugin_id": "p1", "developer_id": "d1"}},
        )
        with pytest.raises(HTTPException) as exc:
            _owned_plugin(eng, "p1", "mallory")
        assert exc.value.status_code == 403

    def test_owner_gets_the_plugin_back(self) -> None:
        plugin = {"plugin_id": "p1", "developer_id": "d1"}
        eng = _engine(
            developers={"d1": {"developer_id": "d1", "user_id": "alice"}},
            plugins={"p1": plugin},
        )
        assert _owned_plugin(eng, "p1", "alice") is plugin
