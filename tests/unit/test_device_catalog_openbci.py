# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — OpenBCI Transport Catalogue Tests
"""Verify OpenBCI local and browser transport catalogue metadata and channel maps."""

from __future__ import annotations

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.orchestrator import DeviceOrchestrator


def test_openbci_local_dongle_requirements_and_shared_inputs() -> None:
    """A Ganglion MAC can narrow selection but cannot replace the dongle port."""
    for model in (
        DeviceType.OPENBCI_CYTON,
        DeviceType.OPENBCI_CYTON_DAISY,
        DeviceType.OPENBCI_GANGLION,
    ):
        info = DEVICE_CATALOG[model]
        (path,) = (p for p in info.paths if p.transport is DeviceTransport.BRAINFLOW_LOCAL)
        assert path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        assert "dongle serial port is required" in path.requirement
        optional_mac = "MAC address is optional" in path.requirement
        assert optional_mac == (model is DeviceType.OPENBCI_GANGLION)
        assert "defaults to EEG" in path.requirement
        assert "EMG, ECG or EOG" in path.requirement


def test_openbci_cyton_and_daisy_declare_webserial_webusb_and_channel_maps() -> None:
    """OpenBCI Cyton (8-ch) and Daisy (16-ch) expose browser transports and 10-20 maps."""
    cyton = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    assert len(cyton.channel_map) == 8
    assert cyton.channel_map == ("Fp1", "Fp2", "C3", "C4", "P7", "P8", "O1", "O2")
    cyton_paths = {p.transport: p.status for p in cyton.paths}
    assert (
        cyton_paths[DeviceTransport.WEB_SERIAL] is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    )
    assert cyton_paths[DeviceTransport.WEB_USB] is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    assert cyton.server_connectable is True  # via BRAINFLOW_LOCAL

    daisy = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON_DAISY]
    assert len(daisy.channel_map) == 16
    assert daisy.channel_map[:8] == cyton.channel_map
    daisy_paths = {p.transport: p.status for p in daisy.paths}
    assert (
        daisy_paths[DeviceTransport.WEB_SERIAL] is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    )
    assert daisy_paths[DeviceTransport.WEB_USB] is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED


def test_openbci_ganglion_declares_webble_and_four_channel_map() -> None:
    """OpenBCI Ganglion exposes Chromium WebBluetooth status and 4-channel 10-20 map."""
    ganglion = DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]
    assert ganglion.sample_rate == 200
    assert ganglion.channel_map == ("Fp1", "Fp2", "O1", "O2")
    paths = {p.transport: p.status for p in ganglion.paths}
    assert paths[DeviceTransport.WEB_BLUETOOTH] is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED


def test_orchestrator_list_catalog_projects_channel_map_and_web_usb() -> None:
    """DeviceOrchestrator.list_catalog serialises channel_map and web_usb cleanly."""
    orchestrator = DeviceOrchestrator()
    catalog = {entry["device_type"]: entry for entry in orchestrator.list_catalog()}
    cyton = catalog["openbci_cyton"]
    assert cyton["authority"] == "catalogue_only"
    assert cyton["channel_map"] == ["Fp1", "Fp2", "C3", "C4", "P7", "P8", "O1", "O2"]
    transports = {p["transport"]: p["status"] for p in cyton["paths"]}
    assert transports["web_serial"] == "adapter_implemented_unqualified"
    assert transports["web_usb"] == "adapter_implemented_unqualified"
    assert catalog["openbci_ganglion"]["channel_map"] == ["Fp1", "Fp2", "O1", "O2"]
