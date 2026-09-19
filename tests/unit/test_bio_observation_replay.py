# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fail-closed replay asset and provenance guards
"""Fault-inject only rejection paths after the real HTTP/EDF positive proof."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from fluctara.biometrics import observation_replay as replay
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionObservation
from fluctara.devices.neuro.replay_source import ReplayDevice


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        ("MAX_REPLAY_CHANNELS", "channel capacity"),
        ("MAX_REPLAY_FRAMES", "frame capacity"),
        ("MAX_REPLAY_SAMPLES", "frame capacity"),
    ],
)
def test_changed_asset_limits_refuse_before_render(
    monkeypatch: pytest.MonkeyPatch, limit: str, message: str
) -> None:
    """A source that exceeds a fixed replay envelope is never downsampled silently."""
    monkeypatch.setattr(replay, limit, 1)
    with pytest.raises(RuntimeError, match=message):
        replay.replay_observation_fixture()


def test_source_rate_drift_refuses_before_render(monkeypatch: pytest.MonkeyPatch) -> None:
    """A changed source rate must not keep the old time axis or 8 Hz label."""
    monkeypatch.setattr(ReplayDevice, "sample_rate", property(lambda self: 7.0))
    with pytest.raises(RuntimeError, match="sample rate changed"):
        replay.replay_observation_fixture()


def test_noncanonical_adapter_output_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The public projector cannot admit a frame from an unknown adapter schema."""

    def corrupt(_device: ReplayDevice, sink: Callable[[object], object]) -> int:
        sink(object())
        return 1

    monkeypatch.setattr(ReplayDevice, "drain", corrupt)
    with pytest.raises(RuntimeError, match="noncanonical frame"):
        replay.replay_observation_fixture()


def test_simulation_provenance_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frame not explicitly marked synthetic is not displayed as this fixture."""
    original = AcquisitionMonitor.observe

    def untrusted(
        monitor: AcquisitionMonitor,
        frame: object,
        *,
        stream_key: str,
        arrival_ns: int,
        arrival_epoch_id: str,
        retention_policy_ref: str | None,
    ) -> AcquisitionObservation:
        assessed = original(
            monitor,
            frame,
            stream_key=stream_key,
            arrival_ns=arrival_ns,
            arrival_epoch_id=arrival_epoch_id,
            retention_policy_ref=retention_policy_ref,
        )
        return assessed.model_copy(update={"source_simulated": False})

    monkeypatch.setattr(AcquisitionMonitor, "observe", untrusted)
    with pytest.raises(RuntimeError, match="synthetic acquisition provenance"):
        replay.replay_observation_fixture()


def test_adapter_count_mismatch_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    """A replay that silently drops or adds frames is not a known source trace."""
    original = ReplayDevice.drain

    def wrong_count(device: ReplayDevice, sink: Callable[[SignalFrame], object]) -> int:
        return original(device, sink) + 1

    monkeypatch.setattr(ReplayDevice, "drain", wrong_count)
    with pytest.raises(RuntimeError, match="shape changed"):
        replay.replay_observation_fixture()
