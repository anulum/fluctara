# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One spelling for every address a guard compares exactly
"""A line break after an address must not reach the operation past its guard.

The purchase rate limit, the passkey rate limit, the capability policy and the public list of the
authentication compare the complete path. The router once matched the same path with a trailing line
break as well, so such a request ran the operation while each of these guards saw another address.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.platform.capability_routes import OPERATION_ROUTES
from fluctara.server import _AUTH_SECRET, create_app

GUARDED = sorted(
    {
        *OPERATION_ROUTES,
        ("GET", "/health"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/passkeys/authentication/options"),
        ("POST", "/api/v1/public-purchases/checkout"),
        ("POST", "/api/v1/public-purchases/recovery"),
    }
)


@pytest.fixture(scope="module")
def api() -> Iterator[TestClient]:
    """Serve the complete application to a signed-in account."""
    token = create_token("guarded-addresses", _AUTH_SECRET)
    with TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


@pytest.mark.parametrize(("method", "path"), GUARDED)
def test_a_line_break_is_not_another_spelling_of_a_guarded_address(
    api: TestClient, method: str, path: str
) -> None:
    """The plain address reaches its operation; the one with a line break reaches none."""
    body: dict[str, str] | None = None if method == "GET" else {}
    assert api.request(method, path, json=body).status_code not in {404, 405}
    refused = api.request(method, f"{path}%0A", json=body)
    assert refused.status_code == 404, refused.text
