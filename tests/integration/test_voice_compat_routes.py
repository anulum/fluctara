# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Compat Routes Tests
"""Integration tests for the /api/v3/voice/* compat routes (``voicecompat``).

Relocated from the dissolved test_batch_a_compat_routes.py bucket, which was the
sole cover of this module's five route handlers.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestVoiceCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["intents"] > 0

    def test_parse(self, client: TestClient) -> None:
        r = client.post("/api/v3/voice/parse", json={"text": "start a session"})
        assert r.status_code == 200
        body = r.json()
        assert "intent" in body
        assert "command_id" in body
        assert 0.0 <= body["confidence"] <= 1.0

    def test_execute(self, client: TestClient) -> None:
        r = client.post("/api/v3/voice/execute", json={"text": "stop session"})
        assert r.status_code == 200
        body = r.json()
        assert body["executed"] is True

    def test_suggestions(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/suggestions")
        assert r.status_code == 200
        assert "suggestions" in r.json()

    def test_history(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/history")
        assert r.status_code == 200
        assert "history" in r.json()
