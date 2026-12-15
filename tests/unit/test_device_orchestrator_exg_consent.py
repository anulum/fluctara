# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — An ExG montage opens only on BrainFlow with a standing biometric choice
"""The orchestrator refuses an ExG montage without BrainFlow, an owner or a standing choice.

A montage binds raw ExG rows to one connection, so it needs a local BrainFlow board and
the owner's biometric choice, checked before the board opens and again just before its
stream starts: a choice withdrawn while the board was opening stops the stream from
starting, and the half-opened board is released.
"""

from __future__ import annotations

from typing import Any

import pytest

from fluctara.devices import orchestrator as orchestrator_module
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import BiometricChoiceRequiredError
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.orchestrator import DeviceOrchestrator

CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
LSL = DEVICE_CATALOG[DeviceType.LSL_STREAM]
MONTAGE = BrainFlowExgMontage.model_validate([{"row": 1, "modality": "emg"}])


class _Board:
    """Stands in for the BrainFlow adapter and records what the orchestrator asked of it."""

    opened: list[_Board] = []

    def __init__(self, _info: Any, **options: Any) -> None:
        self.options = options
        self.connected = False
        self.streaming = False
        self.disconnected = False
        _Board.opened.append(self)

    def connect(self, **_kwargs: Any) -> None:
        """Open the board."""
        self.connected = True

    def start_stream(self, *_args: Any, **_kwargs: Any) -> None:
        """Start streaming; the refused case must never get here."""
        self.streaming = True

    def disconnect(self) -> None:
        """Release the board."""
        self.disconnected = True


def test_a_montage_on_a_device_without_brainflow_is_refused() -> None:
    """A montage names BrainFlow rows, so a device BrainFlow cannot open is refused first."""
    devices = DeviceOrchestrator(
        catalog={DeviceType.LSL_STREAM: LSL}, biometric_consent_checker=lambda _owner: True
    )
    with pytest.raises(ValueError, match="requires a local BrainFlow device"):
        devices.connect(DeviceType.LSL_STREAM, owner="owner", brainflow_exg_montage=MONTAGE)


@pytest.mark.parametrize("with_checker", [False, True], ids=["no-checker", "no-owner"])
def test_a_montage_without_an_owner_or_a_consent_check_is_refused(with_checker: bool) -> None:
    """Without an owner, or without a way to read the owner's choice, no montage opens."""
    devices = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: CYTON},
        biometric_consent_checker=(lambda _owner: True) if with_checker else None,
    )
    owner = None if with_checker else "owner"
    with pytest.raises(BiometricChoiceRequiredError):
        devices.connect(DeviceType.OPENBCI_CYTON, owner=owner, brainflow_exg_montage=MONTAGE)


def test_a_choice_withdrawn_while_the_board_opens_stops_the_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second check, just before streaming, refuses and releases the opened board."""
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "true")
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.setattr(orchestrator_module, "BrainFlowAdapter", _Board)
    monkeypatch.setattr(_Board, "opened", [])
    answers = iter([True, False])
    devices = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: CYTON},
        biometric_consent_checker=lambda _owner: next(answers),
    )

    with pytest.raises(BiometricChoiceRequiredError):
        devices.connect(DeviceType.OPENBCI_CYTON, owner="owner", brainflow_exg_montage=MONTAGE)

    (board,) = _Board.opened
    assert board.connected
    assert board.options["exg_montage"] is MONTAGE
    assert not board.streaming
    assert board.disconnected
    assert devices.status()["connections"] == {}
