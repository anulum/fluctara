# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Classic start of the SCPN socket with and without the native engine
"""Check the answer of `/ws/scpn` to a classic start in the build that runs the test.

The suite runs once with the native engine and once without it, so both answers are measured.
"""

from __future__ import annotations

from importlib.util import find_spec

from starlette.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.solver_adapter import SCPN_ENGINE_UNAVAILABLE
from fluctara.server import _AUTH_SECRET, create_app


def test_a_classic_start_names_a_missing_engine_and_keeps_the_socket(pro_members: None) -> None:
    """Without the engine the start is refused by its code, and the next command still works."""
    token = create_token("scpn-engine-choice", _AUTH_SECRET)
    with (
        TestClient(create_app()) as client,
        client.websocket_connect(f"/ws/scpn?token={token}") as ws,
    ):
        ws.send_json({"action": "init"})
        if find_spec("fluctara_engine") is None:
            assert ws.receive_json() == {
                "type": "error",
                "code": "scpn_engine_unavailable",
                "msg": SCPN_ENGINE_UNAVAILABLE,
            }
            ws.send_json({"action": "step"})
            answer = ws.receive_json()
            assert answer["type"] == "error"
            assert "code" not in answer
        else:
            assert ws.receive_json().keys() == {"type"}
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}
