# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator Role Resolution Tests
"""Unit tests for operator-role resolution and the require_operator dependency.

Operators are the caller identities on the ``FLUCTARA_OPERATOR_USERS`` env
allowlist; every other authenticated caller is a non-operator. These tests pin
the allowlist parsing (whitespace, blanks, unset = fail-closed) and the
dependency's 401/403/pass branches on a stubbed request.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from fluctara.api.v1.deps import require_operator
from fluctara.platform.roles import OPERATOR_ENV, is_operator, operator_ids


def _request(**state: object) -> Request:
    """A real ASGI request whose ``request.state`` carries the given attributes.

    Starlette derives ``request.state`` from ``scope["state"]``, so this is the
    genuine ``Request`` the dependency receives at runtime — no stub, no cast.
    """
    return Request({"type": "http", "headers": [], "state": dict(state)})


class TestOperatorIds:
    def test_unset_is_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(OPERATOR_ENV, raising=False)
        assert operator_ids() == frozenset()

    def test_blank_is_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(OPERATOR_ENV, "   ,  , ")
        assert operator_ids() == frozenset()

    def test_parses_and_strips(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(OPERATOR_ENV, " ops_a , ops_b ,,ops_a ")
        assert operator_ids() == frozenset({"ops_a", "ops_b"})

    def test_is_operator_membership(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(OPERATOR_ENV, "ops_a")
        assert is_operator("ops_a") is True
        assert is_operator("someone_else") is False


class TestRequireOperator:
    def test_unauthenticated_is_401(self) -> None:
        with pytest.raises(HTTPException) as excinfo:
            require_operator(_request())  # no user_id
        assert excinfo.value.status_code == 401

    def test_authenticated_non_operator_is_403(self) -> None:
        with pytest.raises(HTTPException) as excinfo:
            require_operator(_request(user_id="alice", is_operator=False))
        assert excinfo.value.status_code == 403
        assert excinfo.value.detail == "Operator role required"

    def test_operator_returns_user_id(self) -> None:
        assert require_operator(_request(user_id="ops_a", is_operator=True)) == "ops_a"

    def test_missing_flag_defaults_closed(self) -> None:
        # A request that reached the dep without the middleware flag (e.g. a
        # non-standard mount) fails closed rather than granting operator access.
        with pytest.raises(HTTPException) as excinfo:
            require_operator(_request(user_id="alice"))
        assert excinfo.value.status_code == 403
