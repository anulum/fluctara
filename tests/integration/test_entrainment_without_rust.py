# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment missing-extension runtime test
"""Exercise the entrainment socket in a real Python-only installation."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.entrainment import router as rest_router
from fluctara.middleware.auth import AuthMiddleware
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET
from fluctara.ws.entrainment import router as websocket_router


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
class EntrainmentWithoutRustRuntimeTests(unittest.TestCase):
    @staticmethod
    def _rest_app() -> FastAPI:
        app = FastAPI()
        app.add_middleware(AuthMiddleware, secret=_AUTH_SECRET)
        app.include_router(rest_router)
        return app

    def test_protocol_catalogue_returns_service_unavailable(self) -> None:
        with TestClient(self._rest_app()) as client:
            response = client.get("/api/v1/entrainment/protocols")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Rust engine not available")

    def test_brainwave_bands_return_service_unavailable(self) -> None:
        with TestClient(self._rest_app()) as client:
            response = client.get("/api/v1/entrainment/bands")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Rust engine not available")

    def test_frequency_classification_returns_service_unavailable(self) -> None:
        with TestClient(self._rest_app()) as client:
            response = client.post("/api/v1/entrainment/classify", json={"hz": 10.0})

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Rust engine not available")

    def test_rest_start_returns_service_unavailable(self) -> None:
        token = create_token("entrainment-python-user", _AUTH_SECRET)
        with TestClient(self._rest_app()) as client:
            response = client.post(
                "/api/v1/entrainment/start",
                json={"protocol_id": "instant_calm", "session_id": "python-only"},
                headers={"Authorization": f"Bearer {token}"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Rust engine not available")

    def test_start_returns_a_fail_closed_protocol_error(self) -> None:
        token = create_token("entrainment-python-user", _AUTH_SECRET)
        app = FastAPI()
        app.include_router(websocket_router)
        with (
            TestClient(app) as client,
            client.websocket_connect(f"/ws/entrainment?token={token}") as ws,
        ):
            ws.send_json({"action": "start", "protocol_id": "instant_calm"})
            response = ws.receive_json()

        # The build instructions stay in the server log; the caller reads the REST sentence.
        self.assertEqual(response, {"type": "error", "msg": "Rust engine not available"})


if __name__ == "__main__":
    unittest.main()
