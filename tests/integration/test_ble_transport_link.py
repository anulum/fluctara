# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth LE discovery and link lifecycle
"""Run the installed Linux Bleak driver against a live private D-Bus service."""

from __future__ import annotations

import asyncio
import os
import select
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from bleak import BleakClient

from fluctara.devices.wearables.ble_sig_profiles import (
    BLE_DEVICE_INFO_SERVICE_UUID,
    BLE_DIS_MODEL_NUMBER_UUID,
)
from fluctara.devices.wearables.ble_transport import BLETransport, bluetooth_uuid
from tests.device_python import run_device_python

if TYPE_CHECKING:
    from tests.ble_peripheral import Peripheral

_PREFIX = "unix:abstract=fluctara-gatt-"
_INFO = "0000180a-0000-1000-8000-00805f9b34fb"
_BATTERY = "0000180f-0000-1000-8000-00805f9b34fb"
# The default duration of the transport gives a busy computer room to pass the adverts on.
_SCAN_S = 5.0


@contextmanager
def _private_bus() -> Iterator[str]:
    """Wait for a dedicated daemon and reap it even when the driver process fails."""
    program = shutil.which("dbus-daemon")
    if program is None:
        pytest.fail("Install dbus-daemon to run the Linux Bluetooth LE driver test.")
    address = _PREFIX + uuid4().hex
    command = [program, "--session", "--nofork", "--print-address=1", f"--address={address}"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as daemon:
        try:
            assert daemon.stdout is not None
            assert select.select([daemon.stdout], [], [], 300)[0], "D-Bus did not start"
            assert daemon.stdout.readline().decode().strip().split(",")[0] == address
            yield address
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=120)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait(timeout=120)


if sys.platform == "linux":

    def test_bleak_linux_link() -> None:
        """Isolate the system bus address to the child that runs the Linux driver."""
        with _private_bus() as address:
            run_device_python(
                __file__, pythonpath=os.pathsep.join(sys.path), DBUS_SYSTEM_BUS_ADDRESS=address
            )


async def _read_model(transport: BLETransport, peer: Peripheral) -> None:
    """Keep one link during concurrent opens and read the live characteristic twice."""
    results = await asyncio.gather(
        transport.connect(peer.address), transport.connect(peer.address), return_exceptions=True
    )
    clients = [item for item in results if isinstance(item, BleakClient)]
    refusals = [item for item in results if isinstance(item, RuntimeError)]
    assert len(clients) == len(refusals) == 1, results
    client, refusal = clients[0], refusals[0]
    assert "Disconnect the current BLE client" in str(refusal)
    assert peer.connected.is_set() and transport.is_connected and client.is_connected
    model = bluetooth_uuid(BLE_DIS_MODEL_NUMBER_UUID)
    assert await client.read_gatt_char(model) == b"Recorder-24"
    peer.model = b"Recorder-25"
    assert await client.read_gatt_char(model) == peer.model
    await transport.disconnect()
    await peer.disconnected.wait()
    assert not peer.connected.is_set() and not transport.is_connected and not client.is_connected


async def _cancel_setup(transport: BLETransport, peer: Peripheral) -> None:
    """Cancel with a connection open but its services still unavailable."""
    async with asyncio.TaskGroup() as tasks:
        opening = tasks.create_task(transport.connect(peer.address))
        await peer.connected.wait()
        assert opening.cancel()
        with pytest.raises(asyncio.CancelledError):
            await opening
        await peer.disconnected.wait()
        assert not peer.connected.is_set() and not transport.is_connected


async def _exercise_link() -> None:
    """Discover two namesakes, read from one and interrupt setup on the other."""
    from bleak.backends.bluezdbus.client import BleakClientBlueZDBus
    from bleak.backends.bluezdbus.scanner import BleakScannerBlueZDBus

    from tests.ble_peripheral import Peripheral, publish

    address = os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
    assert address.startswith(_PREFIX)
    recorder = Peripheral("FA:BC:DE:34:56:78", "Recorder", _INFO, -57)
    recorder.model = b"Recorder-24"
    other = Peripheral("FA:BC:DE:34:56:79", "Recorder", _BATTERY, -83)
    async with asyncio.timeout(120), publish(address, recorder, other) as adapter:
        devices = await BLETransport("Record").scan(_SCAN_S)
        assert {d["address"] for d in devices} == {recorder.address, other.address}, devices
        transport = BLETransport(
            "Record",
            BLE_DEVICE_INFO_SERVICE_UUID,
            scanner_backend=BleakScannerBlueZDBus,
            client_backend=BleakClientBlueZDBus,
        )
        try:
            matches = await transport.scan(_SCAN_S)
            assert matches == [{"address": recorder.address, "name": "Recorder", "rssi": -57}], (
                matches
            )
            assert adapter.broadcast is None
            await _read_model(transport, recorder)
            await _cancel_setup(transport, other)
            client = await transport.connect(recorder.address)
            assert client.is_connected and recorder.connected.is_set()
            await client.disconnect()
            await recorder.disconnected.wait()
            assert not transport.is_connected
        finally:
            await transport.disconnect()


if __name__ == "__main__":
    asyncio.run(_exercise_link())
