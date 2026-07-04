# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Compat Routes Tests
"""Integration test for the gap-fill /api/v3/mobile/* push-token route."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.mobilecompat as mobile_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    mobile_module._push_tokens.clear()


class TestPushToken:
    def test_update_push_token_success(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/mobile/device/dev_abc/push-token",
            json={"push_token": "fcm_token_xyz"},
        )
        assert r.status_code == 200
        assert r.json() == {"success": True}
        assert mobile_module._push_tokens["test_user"]["dev_abc"] == "fcm_token_xyz"

    def test_update_push_token_overwrites(self, client: TestClient) -> None:
        client.post(
            "/api/v3/mobile/device/dev_abc/push-token",
            json={"push_token": "first"},
        )
        client.post(
            "/api/v3/mobile/device/dev_abc/push-token",
            json={"push_token": "second"},
        )
        assert mobile_module._push_tokens["test_user"]["dev_abc"] == "second"

    def test_update_push_token_missing_field(self, client: TestClient) -> None:
        r = client.post("/api/v3/mobile/device/dev_abc/push-token", json={})
        assert r.status_code == 422

    def test_update_push_token_per_device(self, client: TestClient) -> None:
        client.post(
            "/api/v3/mobile/device/dev_a/push-token",
            json={"push_token": "token_a"},
        )
        client.post(
            "/api/v3/mobile/device/dev_b/push-token",
            json={"push_token": "token_b"},
        )
        assert mobile_module._push_tokens["test_user"]["dev_a"] == "token_a"
        assert mobile_module._push_tokens["test_user"]["dev_b"] == "token_b"
