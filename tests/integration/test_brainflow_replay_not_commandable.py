# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A replayed device session never drives closed-loop commands
"""A replayed device session may be viewed, recorded and qualified, never commanded.

The closed loop runs with the engines ``/ws/closedloop`` attaches to every account's loop.
The same theta frames fire the focus rule when they come from a live board, and fire nothing
when they come from a BrainFlow replay (source kind ``brainflow.playback.*``). Offline shadow
qualification, which deliberately drives its own coordinator with replayed EDF frames
(``replay.edf``) to see what they would command, still commands: the rule reads the source
kind, not the simulated flag.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.data_filter import DataFilter

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import REPLAY_NOT_COMMANDABLE, ClosedLoopCoordinator
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.brainflow_adapter import BrainFlowPlayback
from fluctara.devices.orchestrator import DeviceOrchestrator

SAMPLE_RATE_HZ = 256
PACKET_SAMPLES = 25
PACKETS = 12
WAIT_S = 120.0


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _running_loop() -> ClosedLoopCoordinator:
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    coordinator.start()
    return coordinator


def _theta_outcomes(
    coordinator: ClosedLoopCoordinator, source_kind: str, *, simulated: bool
) -> list[dict[str, Any]]:
    """Ingest twelve 25-sample 6 Hz theta EEG frames from one source; return each outcome."""
    samples = [
        20.0 * math.sin(2 * math.pi * 6.0 * n / SAMPLE_RATE_HZ)
        for n in range(PACKETS * PACKET_SAMPLES)
    ]
    factory = SignalFrameFactory(
        stream_id=f"stream:{source_kind}",
        source_id=f"source:{source_kind}",
        source_kind=source_kind,
        channels=[SignalChannel("eeg.channel.1", "eeg.potential", "uV")],
        sample_rate_hz=SAMPLE_RATE_HZ,
        epoch_id=f"epoch-{source_kind}",
        simulated=simulated,
    )
    return [
        coordinator.ingest_sensor_frame(
            factory.build(
                [samples[start : start + PACKET_SAMPLES]],
                ticks=time.monotonic_ns(),
                sequence=sequence,
            )
        )
        for sequence, start in enumerate(range(0, len(samples), PACKET_SAMPLES), start=1)
    ]


def _fired(outcomes: list[dict[str, Any]]) -> bool:
    return any(
        outcome.get("rule_name") == "focus_low_smr"
        for result in outcomes
        for outcome in ((result["event"] or {}).get("outcomes") or [])
    )


def test_a_replayed_frame_is_refused_at_the_command_path_with_a_named_reason() -> None:
    """Replay frames are admitted and projected, but never reach the adaptation rules."""
    coordinator = _running_loop()
    try:
        outcomes = _theta_outcomes(coordinator, "brainflow.playback.eeg", simulated=True)

        assert REPLAY_NOT_COMMANDABLE == "replay_not_commandable"
        assert all(outcome["admitted"] for outcome in outcomes)
        assert all(outcome["projection"] is not None for outcome in outcomes)
        assert {outcome["command_refusal"] for outcome in outcomes} == {REPLAY_NOT_COMMANDABLE}
        assert all(outcome["event"] is None for outcome in outcomes)
        assert coordinator.history() == []
        assert coordinator.status()["replay_command_refusals"] == PACKETS

        coordinator.start()
        assert coordinator.status()["replay_command_refusals"] == 0, "a new session starts at 0"
    finally:
        coordinator.stop()


def test_admitted_replay_is_counted_during_idle_preview() -> None:
    """The counter describes admitted non-commandable frames, including idle preview."""
    coordinator = ClosedLoopCoordinator()
    outcomes = _theta_outcomes(coordinator, "brainflow.playback.eeg", simulated=True)

    assert coordinator.status()["running"] is False
    assert all(outcome["admitted"] and outcome["projection"] is not None for outcome in outcomes)
    assert {outcome["command_refusal"] for outcome in outcomes} == {REPLAY_NOT_COMMANDABLE}
    assert all(outcome["event"] is None for outcome in outcomes)
    assert coordinator.status()["replay_command_refusals"] == PACKETS
    assert coordinator.history() == []


def test_a_live_frame_still_drives_the_command_path() -> None:
    """The same theta frames from a live board fire the focus rule."""
    coordinator = _running_loop()
    try:
        outcomes = _theta_outcomes(coordinator, "brainflow.eeg", simulated=False)

        assert _fired(outcomes)
        assert {outcome["command_refusal"] for outcome in outcomes} == {None}
        assert coordinator.status()["replay_command_refusals"] == 0
    finally:
        coordinator.stop()


def test_an_edf_replay_for_offline_qualification_still_commands() -> None:
    """Shadow qualification's replayed EDF frames (``replay.edf``) keep their commands."""
    coordinator = _running_loop()
    try:
        outcomes = _theta_outcomes(coordinator, "replay.edf", simulated=True)

        assert _fired(outcomes)
        assert {outcome["command_refusal"] for outcome in outcomes} == {None}
    finally:
        coordinator.stop()


def _eventually(condition: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_a_brainflow_replay_through_the_orchestrator_never_adapts_a_running_loop(
    tmp_path: Path,
    grant_biometrics: Callable[[str], None],
) -> None:
    """A Ganglion recording of 5 Hz theta, replayed into a running loop, commands nothing.

    The same frames, relabelled as live, fire the focus rule (negative control NC1). 5 Hz is
    used because the loop's band powers assume 256 Hz while the Ganglion samples at 200 Hz,
    which reads 6 Hz near the alpha edge; that assumption is filed as its own defect.
    """
    board = BoardIds.GANGLION_BOARD.value
    descr = BoardShim.get_board_descr(board, 0)
    rate = descr["sampling_rate"]
    samples = 3 * rate
    data = np.zeros((descr["num_rows"], samples))
    data[descr["timestamp_channel"]] = time.time() + np.arange(samples) / rate
    for row in descr["eeg_channels"]:
        data[row] = 20.0 * np.sin(2 * np.pi * 5.0 * np.arange(samples) / rate)
    recording = tmp_path / "ganglion.csv"
    DataFilter.write_file(data, str(recording), "w")

    info = DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]
    grant_biometrics("replay-owner")
    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_GANGLION: info},
        biometric_consent_checker=biometric_choice_given,
    )
    coordinator = _running_loop()
    orchestrator.set_coordinator(coordinator)
    conn = orchestrator.connect(
        DeviceType.OPENBCI_GANGLION,
        owner="replay-owner",
        brainflow_playback=BrainFlowPlayback({0: recording}),
    )
    try:
        assert _eventually(
            lambda: (
                orchestrator.status()["connections"][conn["device_id"]]["samples_received"]
                >= samples
            )
        )
    finally:
        orchestrator.disconnect(conn["device_id"])
        refusals = coordinator.status()["replay_command_refusals"]
        history = coordinator.history()
        receipts = coordinator.trust_receipts(500)
        coordinator.stop()

    assert receipts and {r["admission"] for r in receipts} == {"admit"}
    # Receipts keep the last MAX_HISTORY frames; every admitted frame was refused a command.
    assert refusals >= len(receipts) > 0
    assert history == []
