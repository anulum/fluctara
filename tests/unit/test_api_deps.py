# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the shared authorisation dependencies
"""The token account, the operator role and a client-named account are checked exactly."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException, Request

from fluctara.api.v1.deps import get_current_user_id, require_operator, require_same_account


def _request(**state: object) -> Request:
    """Return a stand-in request whose ``state`` carries ``state``."""
    return cast(Request, SimpleNamespace(state=SimpleNamespace(**state)))


def test_current_user_requires_authentication() -> None:
    """Without a verified user the dependency answers 401."""
    with pytest.raises(HTTPException) as refused:
        get_current_user_id(_request())
    assert refused.value.status_code == 401
    assert get_current_user_id(_request(user_id="alice")) == "alice"


def test_operator_role_is_required() -> None:
    """A signed-in account without the operator role is refused with 403."""
    with pytest.raises(HTTPException) as refused:
        require_operator(_request(user_id="alice", is_operator=False))
    assert refused.value.status_code == 403
    assert require_operator(_request(user_id="ops", is_operator=True)) == "ops"


@pytest.mark.parametrize("claimed", [None, "alice"])
def test_same_account_or_none_acts_on_the_caller(claimed: str | None) -> None:
    """Naming no account or the caller's own returns the caller."""
    assert require_same_account(claimed, "alice") == "alice"


def test_another_account_is_forbidden() -> None:
    """Naming another account is refused with 403."""
    with pytest.raises(HTTPException) as refused:
        require_same_account("bob", "alice")
    assert refused.value.status_code == 403
