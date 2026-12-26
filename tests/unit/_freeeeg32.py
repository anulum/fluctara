# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native FreeEEG32 serial test endpoint
"""Exercise the installed FreeEEG32 driver on a private pseudo-terminal."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from brainflow.board_shim import BoardShim, BrainFlowInputParams

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType


@dataclass(frozen=True)
class FreeEEG32Port:
    """Write samples to one serial port and observe its native board session."""

    path: str
    board: BoardShim
    _master: int

    def send(self, samples: Iterable[Sequence[int]]) -> None:
        """Send a burst of 32-electrode scans to a freshly started stream."""
        # The decoder aligns on the first packet and uses the next header
        # to recognise the end of each scan. Values are signed 24-bit counts.
        packets = bytearray(b"\xa0\x00" + bytes(96) + b"\xc0\xa0")
        for sequence, scan in enumerate(samples, start=1):
            assert len(scan) == 32
            packets.append(sequence)
            for value in scan:
                packets.extend(value.to_bytes(3, "big", signed=True))
            packets.extend(b"\xc0\xa0")
        written = os.write(self._master, packets)
        assert written == len(packets)


@contextmanager
def freeeeg32_port() -> Iterator[FreeEEG32Port]:
    """Keep both endpoints open until the caller has disconnected the device."""
    with ExitStack() as cleanup:
        master, slave = os.openpty()
        cleanup.callback(os.close, master)
        cleanup.callback(os.close, slave)
        params = BrainFlowInputParams()
        params.serial_port = os.ttyname(slave)
        # A second handle observes the session without opening it.
        board = BoardShim(DEVICE_CATALOG[DeviceType.FREEEEG32].board_id, params)
        assert not board.is_prepared()
        yield FreeEEG32Port(params.serial_port, board, master)
        assert not board.is_prepared()
