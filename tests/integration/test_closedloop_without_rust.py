# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop missing-extension runtime test
"""Exercise the closed-loop socket in a real Python-only installation."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET
from fluctara.ws.closedloop import router


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
@pytest.mark.usefixtures("pro_members")
class ClosedLoopWithoutRustRuntimeTests(unittest.TestCase):
    def test_start_returns_a_fail_closed_protocol_error(self) -> None:
        token = create_token("closed-loop-python-user", _AUTH_SECRET)
        app = FastAPI()
        app.include_router(router)
        with (
            TestClient(app) as client,
            client.websocket_connect(f"/ws/closedloop?token={token}") as ws,
        ):
            ws.send_json({"action": "start"})
            response = ws.receive_json()

        self.assertEqual(response, {"type": "error", "msg": "Rust engine not available"})


if __name__ == "__main__":
    unittest.main()
