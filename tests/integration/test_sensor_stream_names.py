# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the limit on sensor stream names
"""A sensor stream too many is refused, and the socket that sent it goes on."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI

from tests.integration.test_ws_devices import _live_ble_rr_frame_payload
from tests.served_app_support import ask, open_socket, served

pytestmark = pytest.mark.usefixtures("pro_members")


def _reading(action: str, stream: str, sequence: int = 1) -> dict[str, Any]:
    """Build the message that carries one reading of a named stream."""
    frame = _live_ble_rr_frame_payload(sequence)
    return {"action": action, "frame": {**frame, "stream_id": stream}}


@pytest.mark.parametrize(
    ("path", "action"), [("/ws/devices", "ingest_frame"), ("/ws/closedloop", "ingest")]
)
def test_one_stream_name_too_many_is_refused_on_an_open_socket(
    app: FastAPI, grant_biometrics: Callable[[str], None], path: str, action: str
) -> None:
    """The 129th name gets an error frame, and a known stream is still taken afterwards."""
    account = uuid.uuid4().hex
    grant_biometrics(account)
    with served(app) as address, open_socket(address, account, path) as sensors:
        for number in range(128):
            ask(sensors, _reading(action, f"sensor-{number}"))
        refused = ask(sensors, _reading(action, "sensor-128"))
        known = ask(sensors, _reading(action, "sensor-0", sequence=2))
    assert refused == {"type": "error", "msg": "sensor stream name capacity (128) exhausted"}
    assert (known["admitted"], known["reason"]) == (True, "contiguous")
