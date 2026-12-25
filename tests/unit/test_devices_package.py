# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices package tests
"""Exercise the public names of the devices package in the measured process.

A child process already proves that the package loads no hardware adapter by itself. The refusal of
an unknown name ran in the measured suite only when a test happened to be the first importer of a
submodule, so its coverage changed with the order of the tests.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

import fluctara.devices as devices


def test_catalogue_import_leaves_discovery_and_database_unloaded() -> None:
    """Read the cloud catalogue before the runtime installs any database hooks."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
assert DEVICE_CATALOG[DeviceType.OURA_RING].server_connectable is False
assert "fluctara.devices.capability" not in sys.modules
assert "sqlalchemy" not in sys.modules
from fluctara.devices import CapabilityDiscoveryService
from fluctara.devices.capability import CapabilityDiscoveryService as service
assert CapabilityDiscoveryService is service
""",
        ],
        check=True,
    )


def test_devices_package_resolves_every_public_name() -> None:
    """Each listed name resolves, and the manager is the class of its own module."""
    from fluctara.devices.orchestrator import DeviceOrchestrator

    assert set(devices.__all__) <= set(dir(devices))
    for name in devices.__all__:
        assert getattr(devices, name) is not None
    assert devices.DeviceOrchestrator is DeviceOrchestrator
    from fluctara.devices import capability

    for name in devices.__all__:
        if name.startswith("Capability"):
            assert getattr(devices, name) is getattr(capability, name)


def test_devices_package_rejects_an_unknown_public_name() -> None:
    """An unknown name raises the ordinary error and names the package."""
    unknown_name = "unknown_device_export"
    with pytest.raises(
        AttributeError,
        match="module 'fluctara.devices' has no attribute 'unknown_device_export'",
    ):
        getattr(devices, unknown_name)
    assert not hasattr(devices, unknown_name)
