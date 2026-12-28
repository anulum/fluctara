# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Software Bluetooth peripherals
"""Publish live device and GATT interfaces on a private Linux message bus."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated

from dbus_fast import DBusError, PropertyAccess, RequestNameReply
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import (
    DBusBool,
    DBusBytes,
    DBusDict,
    DBusInt16,
    DBusObjectPath,
    DBusSignature,
    DBusStr,
)
from dbus_fast.service import ServiceInterface, dbus_method, dbus_property

_ADAPTER = "/org/bluez/hci0"
_Strings = Annotated[list[str], DBusSignature("as")]


class Peripheral(ServiceInterface):
    """A peripheral advertising one service, with its own connection lifecycle."""

    def __init__(self, address: str, name: str, service: str, rssi: int) -> None:
        """Assign a BlueZ device path and set the initial signal strength."""
        super().__init__("org.bluez.Device1")
        self.address = address
        self.path = f"{_ADAPTER}/dev_{address.replace(':', '_')}"
        self.local_name = name
        self.service = service
        self.signal = rssi
        self.connected = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.model: bytes | None = None

    @dbus_property(PropertyAccess.READ, name="Adapter")
    def adapter(self) -> DBusObjectPath:
        """Identify the adapter publishing the device."""
        return _ADAPTER

    @dbus_property(PropertyAccess.READ, name="Address")
    def device_address(self) -> DBusStr:
        """Return the Bluetooth address."""
        return self.address

    @dbus_property(PropertyAccess.READ, name="Alias")
    def alias(self) -> DBusStr:
        """Expose the peripheral's name to the system scanner."""
        return self.local_name

    @dbus_property(PropertyAccess.READ, name="UUIDs")
    def services(self) -> _Strings:
        """List the advertised service UUIDs."""
        return [self.service]

    @dbus_property(PropertyAccess.READ, name="RSSI")
    def rssi(self) -> DBusInt16:
        """Expose the current signal strength in dBm."""
        return self.signal

    @dbus_property(PropertyAccess.READ, name="Connected")
    def active(self) -> DBusBool:
        """Report the current link state."""
        return self.connected.is_set()

    @dbus_property(PropertyAccess.READ, name="ServicesResolved")
    def resolved(self) -> DBusBool:
        """Discovery completes when the model characteristic is available."""
        return self.connected.is_set() and self.model is not None

    @dbus_method(name="Connect")
    def connect(self) -> None:
        """Establish a single connection and publish the available services."""
        if self.connected.is_set():
            raise DBusError("org.bluez.Error.AlreadyConnected", self.address)
        self.disconnected.clear()
        self.connected.set()
        self.emit_properties_changed({"Connected": True, "ServicesResolved": self.resolved})

    @dbus_method(name="Disconnect")
    def disconnect(self) -> None:
        """Close the link and notify subscribers at both ends."""
        self.connected.clear()
        self.disconnected.set()
        self.emit_properties_changed({"Connected": False, "ServicesResolved": False})


class _Service(ServiceInterface):
    """Publish a GATT service below its owning device."""

    def __init__(self, device: Peripheral) -> None:
        """Bind this service to a peripheral."""
        super().__init__("org.bluez.GattService1")
        self.device = device
        self.path = f"{device.path}/service0001"

    @dbus_property(PropertyAccess.READ, name="Device")
    def owner(self) -> DBusObjectPath:
        """Identify the parent device."""
        return self.device.path

    @dbus_property(PropertyAccess.READ, name="UUID")
    def uuid(self) -> DBusStr:
        """Return the advertised service UUID."""
        return self.device.service


class _ModelNumber(ServiceInterface):
    """Serve a readable model number from the connected peripheral."""

    def __init__(self, service: _Service) -> None:
        """Bind the characteristic to the device information service."""
        super().__init__("org.bluez.GattCharacteristic1")
        self.service = service

    @dbus_property(PropertyAccess.READ, name="Service")
    def owner(self) -> DBusObjectPath:
        """Identify the parent service."""
        return self.service.path

    @dbus_property(PropertyAccess.READ, name="UUID")
    def uuid(self) -> DBusStr:
        """Expose the assigned Model Number String UUID."""
        return "00002a24-0000-1000-8000-00805f9b34fb"

    @dbus_property(PropertyAccess.READ, name="Flags")
    def flags(self) -> _Strings:
        """Allow reads only."""
        return ["read"]

    @dbus_method(name="ReadValue")
    def read_value(self, options: DBusDict) -> DBusBytes:
        """Read the current model, respecting the requested offset."""
        peer = self.service.device
        if not peer.connected.is_set() or peer.model is None:
            raise DBusError("org.bluez.Error.NotConnected", peer.address)
        return peer.model[options["offset"].value :] if "offset" in options else peer.model


class Adapter(ServiceInterface):
    """Publish the matching peripherals for each active discovery request."""

    def __init__(self, *devices: Peripheral) -> None:
        """Keep the available devices and the current discovery filter."""
        super().__init__("org.bluez.Adapter1")
        self.devices = devices
        self.filters: set[str] = set()
        self.broadcast: asyncio.TimerHandle | None = None

    @dbus_property(PropertyAccess.READ, name="Roles")
    def roles(self) -> _Strings:
        """Offer a central role for discovery and connection."""
        return ["central"]

    @dbus_property(PropertyAccess.READ, name="Powered")
    def powered(self) -> DBusBool:
        """Keep this software adapter available while the bus is open."""
        return True

    @dbus_method(name="SetDiscoveryFilter")
    def set_filter(self, options: DBusDict) -> None:
        """Accept the scanner's advertised service filter."""
        self.filters = set(options["UUIDs"].value) if "UUIDs" in options else set()

    @dbus_method(name="StartDiscovery")
    def start(self) -> None:
        """Broadcast signal strengths for devices accepted by the current filter."""
        if self.broadcast is None:
            self.advertise()

    def advertise(self) -> None:
        """Continue advertising for listeners that join a scan in progress."""
        self.broadcast = asyncio.get_running_loop().call_later(0.05, self.advertise)
        for device in self.devices:
            if not self.filters or device.service in self.filters:
                device.emit_properties_changed({"RSSI": device.signal})

    @dbus_method(name="StopDiscovery")
    def stop(self) -> None:
        """End the current scan."""
        if self.broadcast is not None:
            self.broadcast.cancel()
            self.broadcast = None


@asynccontextmanager
async def publish(address: str, *devices: Peripheral) -> AsyncIterator[Adapter]:
    """Own the Bluetooth service and export the peripherals on a private bus."""
    async with AsyncExitStack() as cleanup:
        bus = await MessageBus(bus_address=address).connect()
        cleanup.push_async_callback(bus.wait_for_disconnect)
        cleanup.callback(bus.disconnect)
        reply = await bus.request_name("org.bluez")
        assert reply == RequestNameReply.PRIMARY_OWNER
        adapter = Adapter(*devices)
        cleanup.callback(adapter.stop)
        bus.export(_ADAPTER, adapter)
        for device in devices:
            bus.export(device.path, device)
            if device.model is not None:
                service = _Service(device)
                bus.export(service.path, service)
                bus.export(f"{service.path}/char0002", _ModelNumber(service))
        yield adapter
