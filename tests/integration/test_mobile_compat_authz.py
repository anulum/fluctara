# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Push-Token Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/mobile/device/*/push-token.

A push token routes notifications to a physical device. Before the
owner-namespacing fix the tokens lived in a single process-global dict keyed
only by the caller-chosen path ``device_id`` behind the global
``AuthMiddleware``: any authenticated account could overwrite (hijack / clobber)
another account's device push routing simply by posting to the same
``device_id``. These tests pin the boundary — each account only writes tokens
under its own namespace, so the same ``device_id`` string held by two accounts
resolves to two independent tokens.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.mobilecompat as mobile_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v3/mobile/device"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    mobile_module._push_tokens.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


class TestPushTokenConfinement:
    def test_foreign_write_does_not_clobber_another_users_device_token(
        self, app_client: TestClient
    ) -> None:
        app_client.post(
            f"{_E}/dev_shared/push-token",
            json={"push_token": "alice_real_token"},
            headers=_auth("alice"),
        )
        # Bob posts to the SAME device_id — under the flat store this hijacked
        # alice's slot; namespaced, it lands only in bob's own namespace.
        app_client.post(
            f"{_E}/dev_shared/push-token",
            json={"push_token": "bob_attacker_token"},
            headers=_auth("bob"),
        )
        assert mobile_module._push_tokens["alice"]["dev_shared"] == "alice_real_token"
        assert mobile_module._push_tokens["bob"]["dev_shared"] == "bob_attacker_token"

    def test_two_accounts_keep_independent_device_namespaces(self, app_client: TestClient) -> None:
        app_client.post(
            f"{_E}/dev_x/push-token",
            json={"push_token": "alice_x"},
            headers=_auth("alice"),
        )
        app_client.post(
            f"{_E}/dev_x/push-token",
            json={"push_token": "bob_x"},
            headers=_auth("bob"),
        )
        assert set(mobile_module._push_tokens) == {"alice", "bob"}
        assert mobile_module._push_tokens["alice"] == {"dev_x": "alice_x"}
        assert mobile_module._push_tokens["bob"] == {"dev_x": "bob_x"}


class TestUnauthenticated:
    def test_push_token_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_E}/dev_abc/push-token", json={"push_token": "t"})
        assert r.status_code == 401
