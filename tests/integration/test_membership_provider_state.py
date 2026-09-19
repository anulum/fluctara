# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership verification over real provider HTTP.
"""Unverified provider membership state must not downgrade a customer to Free."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from tests.integration.test_checkout_admission import client as client
from tests.integration.test_membership_provider_quotes import _configure, _provider

_INVALID_STATES: list[object] = [
    None,
    [],
    {},
    {"active_subscriptions": None},
    {"active_subscriptions": {}},
    {"active_subscriptions": "invalid"},
]


@pytest.mark.parametrize(
    "payload", [b"invalid JSON"] + [json.dumps(state).encode() for state in _INVALID_STATES]
)
@pytest.mark.parametrize(
    "path",
    ["/api/v1/billing/subscription", "/api/v1/billing/tier", "/api/v1/membership/listening"],
)
def test_unverified_provider_state_is_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, payload: bytes, path: str
) -> None:
    with _provider(payload) as (base, requests):
        _configure(monkeypatch, base)
        response = client.get(path)
    assert response.status_code == 503
    assert "tier" not in response.json()
    assert len(requests) == 1
    assert requests[0]["path"].endswith("/customers/external/checkout-test/state")


def test_verified_empty_membership_state_remains_free(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _provider(b'{"active_subscriptions": []}') as (base, requests):
        _configure(monkeypatch, base)
        response = client.get("/api/v1/membership/listening")
    assert response.status_code == 200
    assert response.json()["policy"]["tier"] == "FREE"
    assert response.json()["usage"]["used"] == 0
    assert len(requests) == 1
