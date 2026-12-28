# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth connection interruptions
"""Interrupt the installed Bleak client during a private bus connection."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import socket
import sys
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

import pytest

from fluctara.devices.wearables.ble_transport import BLETransport
from tests.device_driver_installation import check_installation
from tests.device_python import run_device_python

_ADDRESS = "FA:BC:DE:34:56:78"
_BUS_PREFIX = "unix:abstract=fluctara-ble-"
_CASES = ["absent"]
if sys.platform == "linux":
    _CASES.extend(["refused", "cancelled"])


@pytest.mark.parametrize("case", _CASES)
def test_interrupted_connection(case: str, tmp_path: Path) -> None:
    """Use a separate installation or a private Linux socket, never a host controller."""
    if case == "absent":
        check_installation(tmp_path, case, __file__, driver="bleak")
        return
    run_device_python(
        __file__,
        case,
        pythonpath=os.pathsep.join(sys.path),
        DBUS_SYSTEM_BUS_ADDRESS=_BUS_PREFIX + uuid4().hex,
    )


async def _cancel_opening(transport: BLETransport, listener: socket.socket) -> None:
    """Wait for actual bus traffic before cancelling, then require the peer to close."""
    loop = asyncio.get_running_loop()
    listener.listen(1)
    listener.setblocking(False)
    async with asyncio.TaskGroup() as tasks:
        pending = tasks.create_task(transport.connect(_ADDRESS))
        peer, _ = await loop.sock_accept(listener)
        with peer:
            peer.setblocking(False)
            # The listener never replies. Bleak cannot complete discovery on this socket.
            assert await loop.sock_recv(peer, 4096)
            assert pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            # Drain any remaining initial traffic up to EOF.
            while await loop.sock_recv(peer, 4096):
                continue


async def _interrupt(case: str) -> None:
    """Distinguish the client's disconnect request from closure of the discovery bus."""
    address = os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
    assert sys.platform == "linux" and address.startswith(_BUS_PREFIX)
    # The discovery bus also closes on its own. Observe the real client driver's
    # public operations separately, without depending on the text of its messages.
    calls = io.StringIO()
    handler = logging.StreamHandler(calls)
    handler.setFormatter(logging.Formatter("%(funcName)s"))
    driver = logging.getLogger("bleak.backends.bluezdbus.client")
    driver.addHandler(handler)
    driver.setLevel(logging.DEBUG)
    transport = BLETransport()
    async with asyncio.timeout(120):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind("\0" + address.removeprefix("unix:abstract="))
            if case == "cancelled":
                await _cancel_opening(transport, listener)
            else:
                assert case == "refused"
                with pytest.raises(ConnectionRefusedError):
                    await transport.connect(_ADDRESS)
        assert not transport.is_connected
        operations = calls.getvalue().splitlines()
        assert "connect" in operations, operations
        assert "disconnect" in operations, operations
        assert operations.index("connect") < operations.index("disconnect")
        await transport.disconnect()
        assert calls.getvalue().splitlines() == operations


if __name__ == "__main__":
    if sys.argv[1] == "absent":
        assert find_spec("bleak") is None
        with pytest.raises(RuntimeError, match="BLE transport requires bleak"):
            BLETransport()
    else:
        asyncio.run(_interrupt(sys.argv[1]))
