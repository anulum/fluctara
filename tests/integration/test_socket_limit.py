# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the number of sensor sockets of an account
"""An account holds twenty sensor sockets open; one more is refused and named."""

from __future__ import annotations

import json
import uuid
from contextlib import ExitStack, suppress

import pytest
from fastapi import FastAPI
from websockets.exceptions import ConnectionClosed

from tests.served_app_support import HANG_S, answer, ask, open_socket, served

PATHS = ("/ws/devices", "/ws/closedloop")


@pytest.mark.parametrize("path", PATHS)
def test_the_twenty_first_socket_is_refused_until_another_one_closes(
    app: FastAPI, path: str
) -> None:
    """Both paths share the places, other accounts have their own, and a place comes back."""
    account = uuid.uuid4().hex
    with served(app) as address, ExitStack() as tabs:
        first = open_socket(address, account, path)
        with first:
            for number in range(19):
                tab = tabs.enter_context(open_socket(address, account, PATHS[number % 2]))
                assert ask(tab, {"action": "status"})["type"] == "status"
            assert ask(first, {"action": "status"})["type"] == "status"
            with open_socket(address, account, path) as extra:
                with suppress(ConnectionClosed):
                    extra.send(json.dumps({"action": "status"}))
                refusal = answer(extra)
                assert (refusal["type"], refusal["code"]) == ("error", "socket_limit_reached")
                assert (refusal["limit"], "20" in refusal["msg"]) == (20, True)
                with pytest.raises(ConnectionClosed):
                    extra.recv(timeout=HANG_S)
                assert (extra.close_code, extra.close_reason) == (1013, "socket_limit_reached")
            with open_socket(address, uuid.uuid4().hex, path) as other:
                assert ask(other, {"action": "status"})["type"] == "status"
        while True:
            with open_socket(address, account, path) as again:
                with suppress(ConnectionClosed):
                    again.send(json.dumps({"action": "status"}))
                if answer(again)["type"] == "status":
                    break
