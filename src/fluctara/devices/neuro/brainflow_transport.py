# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow transport selection
"""Validate live device selectors separately from playback and signal layouts."""

import re

from fluctara.devices.neuro.brainflow_explore import EXPLORE_BOARDS, validate_explore_transport
from fluctara.devices.neuro.brainflow_knight import KNIGHT_BOARDS, validate_knight_transport
from fluctara.devices.neuro.brainflow_neurosity import CROWN
from fluctara.refusals import RequestRefusal

# BrainFlow 5.24.0 (915009af), src/board_controller: freeeeg/freeeeg.cpp:47,
# openbci/openbci_serial_board.cpp:193, shimmer/shimmer3.cpp:417.
_SERIAL_ONLY = frozenset({0, 2, 17, 52, 65, 68})
# openbci/ganglion.cpp:139,711-715 and neuromd/brainbit_bled.cpp:81,105-106
# use the address to select a transmitter through the serial dongle.
_SERIAL_WITH_MAC = frozenset({1, 18})
_MUSE_DONGLES = frozenset({21, 22, 42})


def validate_live_selector(board: int, serial_port: str | None, mac_address: str | None) -> None:
    """Check a live selector before the driver starts discovery.

    Parameters
    ----------
    board : int
        BrainFlow hardware identifier.
    serial_port : str | None
        Host serial port for a wired board or dongle.
    mac_address : str | None
        Bluetooth address in the format expected by the host.

    Raises
    ------
    RequestRefusal
        A required selector is absent or the driver would ignore a supplied selector.
    """
    # neurosity/notion_osc.cpp:197-209 only checks a serial_number substring.
    if board == CROWN and (serial_port or mac_address):
        raise RequestRefusal("Crown OSC cannot select a headset by serial port or MAC address")
    if board in EXPLORE_BOARDS:
        validate_explore_transport(serial_port, mac_address)
    elif board in KNIGHT_BOARDS:
        validate_knight_transport(serial_port, mac_address)
    elif board == 46:
        _validate_native_ganglion(serial_port, mac_address)
    elif board in _MUSE_DONGLES:
        _validate_muse_dongle(serial_port, mac_address)
    elif board in _SERIAL_ONLY or board in _SERIAL_WITH_MAC:
        if not serial_port or not serial_port.strip():
            raise RequestRefusal("This device requires a serial port")
        if mac_address and board in _SERIAL_ONLY:
            raise RequestRefusal("This device uses a serial port and cannot select a MAC address")


def _validate_muse_dongle(serial_port: str | None, mac_address: str | None) -> None:
    """Require the BLED112 port and reject unsupported headset selection."""
    # muse/muse_bled.cpp:98-119 and muse_bglib_helper.cpp:689-708
    if not serial_port or not serial_port.strip():
        raise RequestRefusal("Muse BLED112 requires the dongle serial port")
    if mac_address:
        raise RequestRefusal("Muse BLED112 does not select a headset by MAC address")


def _validate_native_ganglion(serial_port: str | None, mac_address: str | None) -> None:
    """Avoid the driver's fallback to the first Ganglion or Simblee advertisement."""
    # BrainFlow 5.24.0 openbci/ganglion_native.cpp:55-71 defaults to firmware 3.
    # Lines 456-487 compare the address literally, including its case.
    if serial_port:
        raise RequestRefusal("Ganglion native BLE does not use a serial port")
    if not mac_address or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac_address):
        raise RequestRefusal("Ganglion native BLE requires the exact Bluetooth MAC address")
