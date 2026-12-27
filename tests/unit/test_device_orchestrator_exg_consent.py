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

from dataclasses import replace
from queue import Queue
from typing import Any

import pytest
from brainflow.board_shim import BoardIds, BoardShim, BrainFlowInputParams
from brainflow.exit_codes import BrainFlowError, BrainFlowExitCodes

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.contracts.frames import SignalFrame
from fluctara.devices import orchestrator
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import BiometricChoiceRequiredError
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.privacy.registry import ProcessingAction, notice_version_for
from fluctara.privacy.rights import ProcessingGate, RightsJobStore

CYTON = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
LSL = DEVICE_CATALOG[DeviceType.LSL_STREAM]
MONTAGE = BrainFlowExgMontage.model_validate([{"row": 1, "modality": "emg"}])


def test_a_montage_on_a_device_without_brainflow_is_refused() -> None:
    """A montage names BrainFlow rows, so a device BrainFlow cannot open is refused first."""
    devices = orchestrator.DeviceOrchestrator(
        catalog={DeviceType.LSL_STREAM: LSL}, biometric_consent_checker=biometric_choice_given
    )
    with pytest.raises(ValueError, match="requires a local BrainFlow device"):
        devices.connect(DeviceType.LSL_STREAM, owner="owner", brainflow_exg_montage=MONTAGE)


@pytest.mark.parametrize("with_checker", [False, True], ids=["no-checker", "no-owner"])
def test_a_montage_without_an_owner_or_a_consent_check_is_refused(with_checker: bool) -> None:
    """Without an owner, or without a way to read the owner's choice, no montage opens."""
    devices = orchestrator.DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: CYTON},
        biometric_consent_checker=biometric_choice_given if with_checker else None,
    )
    owner = None if with_checker else "owner"
    with pytest.raises(BiometricChoiceRequiredError):
        devices.connect(DeviceType.OPENBCI_CYTON, owner=owner, brainflow_exg_montage=MONTAGE)


def test_a_choice_withdrawn_while_the_board_opens_stops_the_stream() -> None:
    """Withdraw after native preparation, then reuse the session with a fresh grant."""
    owner = "montage-withdrawal"
    board_id = BoardIds.SYNTHETIC_BOARD.value
    info = replace(
        CYTON,
        board_id=board_id,
        eeg_channels=tuple(BoardShim.get_eeg_channels(board_id)),
        sample_rate=BoardShim.get_sampling_rate(board_id),
    )
    # BrainFlow identifies a session by board and parameters. Observe that same
    # session through a second handle, without opening a second stream.
    params = BrainFlowInputParams()
    params.serial_port = owner
    board = BoardShim(board_id, params)
    store = RightsJobStore(":memory:")
    gate = ProcessingGate(store)
    purpose = "PUR-BIOMETRIC"
    notice = notice_version_for(purpose)
    withdrawn = False

    def record_choice(granted: bool) -> None:
        store.record_grant(
            owner,
            purpose,
            notice,
            granted=granted,
            decision_code="test.granted" if granted else "test.withdrawn",
        )

    def permitted(account: str) -> bool:
        return gate.check(
            account, purpose, notice, ProcessingAction.COLLECT, requested_subject_id=owner
        ).allowed

    def check_consent(account: str) -> bool:
        nonlocal withdrawn
        if not withdrawn and board.is_prepared():
            assert account == owner and permitted(account)
            # A prepared board has no ring buffer until start_stream.
            with pytest.raises(BrainFlowError) as error:
                board.get_board_data_count()
            assert error.value.exit_code == BrainFlowExitCodes.INVALID_ARGUMENTS_ERROR.value
            record_choice(False)
            withdrawn = True
        return permitted(account)

    devices = orchestrator.DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: info}, biometric_consent_checker=check_consent
    )
    events: Queue[dict[str, Any]] = Queue()
    devices.add_listener(events, owner=owner)

    def connect() -> dict[str, Any]:
        return devices.connect(
            DeviceType.OPENBCI_CYTON, owner=owner, serial_port=owner, brainflow_exg_montage=MONTAGE
        )

    try:
        assert not board.is_prepared()
        record_choice(True)
        with pytest.raises(BiometricChoiceRequiredError):
            connect()
        assert withdrawn and not permitted(owner)
        assert not board.is_prepared()
        assert devices.status()["connections"] == {}
        assert devices.latest_data(owner=owner) is None
        assert events.empty()

        record_choice(True)
        connection = connect()
        event = events.get(timeout=120)
        assert event["device_id"] == connection["device_id"]
        frame = SignalFrame.model_validate(event["frame"])
        assert frame.source.simulated
        assert any(channel.channel_id == "emg.channel.1" for channel in frame.channels)
    finally:
        devices.remove_listener(events)
        devices.forget_biometrics(owner)
        store.close()
    assert not board.is_prepared()
