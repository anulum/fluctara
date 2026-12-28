# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN missing-extension runtime tests
"""Prove the SCPN bridges fail closed in a real Python-only installation."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.scpn.bridge import SCPNBridge, StochasticSCPNBridge
from fluctara.server import create_app


@unittest.skipIf(
    find_spec("fluctara_engine") is not None,
    "requires a Python environment without fluctara_engine",
)
@pytest.mark.usefixtures("pro_members")
class SCPNWithoutRustRuntimeTests(unittest.TestCase):
    def test_upde_bridge_constructor_fails_closed_without_the_compiled_engine(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "fluctara_engine not available"):
            SCPNBridge()

    def test_stochastic_bridge_constructor_fails_closed_without_the_compiled_engine(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "fluctara_engine not available"):
            StochasticSCPNBridge()

    def test_websocket_runs_reference_solver_and_refuses_native_only_operations(self) -> None:
        """A Python-only socket keeps streaming after SEC and topology are refused."""
        token = create_token("scpn-reference-runtime", get_auth_secret())
        client = TestClient(create_app())
        with client.websocket_connect(f"/ws/scpn?token={token}") as socket:
            socket.send_json({"action": "compile", "seed": 42})
            program = socket.receive_json()
            self.assertEqual(program["type"], "compiled")
            self.assertEqual(program["seed_decimal"], "42")

            socket.send_json({"action": "sec", "dt": 0.01})
            self.assertEqual(
                socket.receive_json(),
                {"type": "error", "msg": "SEC not available for current configuration"},
            )
            socket.send_json({"action": "topology"})
            self.assertEqual(
                socket.receive_json(),
                {
                    "type": "error",
                    "msg": "Topological persistence summary is currently unavailable",
                },
            )

            socket.send_json({"action": "step", "n_steps": 2, "include_topology": True})
            snapshot = socket.receive_json()
            self.assertEqual(snapshot["type"], "compiled_snapshot")
            self.assertEqual(snapshot["data"]["step_count"], 2)
            self.assertEqual(socket.receive_json()["type"], "audio_mapping")
            self.assertEqual(
                socket.receive_json(),
                {
                    "type": "error",
                    "msg": "Topological persistence summary is currently unavailable",
                },
            )
            socket.send_json({"action": "step", "n_steps": 1})
            self.assertEqual(socket.receive_json()["data"]["step_count"], 3)
            self.assertEqual(socket.receive_json()["type"], "audio_mapping")


if __name__ == "__main__":
    unittest.main()
