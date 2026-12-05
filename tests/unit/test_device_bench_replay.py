# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Replay Tests
"""Recorded-session replay through the real BrainFlow adapter frame path.

The shared capture fixture carries 24-row BrainFlow Cyton chunks built so that
row ``r`` of a chunk starting at value ``b`` holds ``b + r + column``; the
expected channel values below follow from that rule by hand.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.device_bench import DeviceSessionCapture
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench import replay as replay_module
from fluctara.devices.bench.replay import (
    ReplayResult,
    decoded_content_digest,
    replay_brainflow_capture,
    replay_conformance_receipt,
)
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import SignalChannel, SignalFrameFactory, signal_frame_channels

ROOT = Path(__file__).parents[2]
CAPTURE_FIXTURE = ROOT / "tests/fixtures/device_session_capture_v1.json"
ZERO = "sha256:" + "0" * 64


def _payload() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(CAPTURE_FIXTURE.read_text(encoding="utf-8")))


def _sealed(payload: dict[str, Any]) -> DeviceSessionCapture:
    unsigned = dict(payload)
    unsigned["capture_sha256"] = ZERO
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return DeviceSessionCapture.model_validate(payload)


def _channel(frame: SignalFrame, channel_id: str) -> list[float]:
    index = next(item.index for item in frame.channels if item.channel_id == channel_id)
    return [float(value) for value in signal_frame_channels(frame)[index]]


def _frame(*, epoch: str, ticks: int, values: list[float], sequence: int = 1) -> SignalFrame:
    factory = SignalFrameFactory(
        stream_id="brainflow:openbci_cyton",
        source_id="brainflow:openbci_cyton",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel(channel_id="eeg.channel.1", measure_id="eeg.potential", unit_ucum="uV")
        ],
        sample_rate_hz=250,
        epoch_id=epoch,
        simulated=False,
    )
    return factory.build(
        [values],
        ticks=ticks,
        sequence=sequence,
        extensions={"arrival_monotonic_ns": ticks, "clock_drift_ns": 7},
    )


def test_content_digest_ignores_session_identity_and_host_clock_offset() -> None:
    """Content digest ignores session identity and host clock offset."""
    first = _frame(epoch="session-a", ticks=100, values=[1.0, 2.0])
    second = _frame(epoch="session-b", ticks=9_999_999, values=[1.0, 2.0])
    assert decoded_content_digest(first) == decoded_content_digest(second)


@pytest.mark.parametrize(
    "changed",
    [
        {"values": [1.0, 2.5]},  # one decoded sample differs
        {"values": [1.0, 2.0], "sequence": 2},  # frame order differs
    ],
)
def test_content_digest_detects_decoded_differences(changed: dict[str, Any]) -> None:
    """Content digest detects decoded differences."""
    reference = _frame(epoch="session-a", ticks=100, values=[1.0, 2.0])
    other = _frame(epoch="session-a", ticks=100, **changed)
    assert decoded_content_digest(reference) != decoded_content_digest(other)


def test_replay_rebuilds_the_fixture_rows_through_the_cyton_layout() -> None:
    """Replay rebuilds the fixture rows through the Cyton layout."""
    capture = DeviceSessionCapture.model_validate(_payload())
    result = replay_brainflow_capture(capture, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])
    assert [frame.time.sequence for frame in result.frames] == [1, 2, 3]
    # Packet 0 starts at 10.0: row 1 -> [11, 12]; packet 1 starts at 20.0: row 8 -> [28, 29].
    assert _channel(result.frames[0], "eeg.channel.1") == [11.0, 12.0]
    assert _channel(result.frames[1], "eeg.channel.8") == [28.0, 29.0]
    assert all(frame.source.simulated is False for frame in result.frames)
    # The fixture's recorded digests are placeholders, so every frame must mismatch.
    assert result.mismatched_indices == (0, 1, 2)
    assert result.matches is False


def test_replay_refuses_transport_byte_captures() -> None:
    """Replay refuses transport byte captures."""
    payload = _payload()
    payload["payload_encoding"] = "transport_bytes"
    with pytest.raises(ValueError, match="transport_bytes"):
        replay_brainflow_capture(_sealed(payload), DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])


def test_replay_refuses_a_different_catalogue_device() -> None:
    """Replay refuses a different catalogue device."""
    capture = DeviceSessionCapture.model_validate(_payload())
    with pytest.raises(ValueError, match="does not match"):
        replay_brainflow_capture(capture, DEVICE_CATALOG[DeviceType.MUSE_2])


def test_replay_refuses_a_partial_board_row_block() -> None:
    """Replay refuses a partial board row block."""
    payload = _payload()
    payload["packets"][1]["payload_b64"] = base64.b64encode(b"\x00" * 8).decode()
    with pytest.raises(ValueError, match="whole number of board rows"):
        replay_brainflow_capture(_sealed(payload), DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])


def test_replay_refuses_an_unknown_preset_channel() -> None:
    """Replay refuses an unknown preset channel."""
    payload = _payload()
    payload["packets"][0]["channel"] = "brainflow:not_a_preset"
    with pytest.raises(ValueError, match="no BrainFlow preset"):
        replay_brainflow_capture(_sealed(payload), DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])


def test_replay_without_brainflow_installed_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay without BrainFlow installed fails closed."""
    monkeypatch.setattr(replay_module, "HAS_BRAINFLOW", False)
    capture = DeviceSessionCapture.model_validate(_payload())
    with pytest.raises(RuntimeError, match="brainflow is required"):
        replay_brainflow_capture(capture, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])


def test_recorded_frames_without_a_rebuilt_counterpart_are_mismatches() -> None:
    # Three packets rebuild three frames; a fourth recorded digest has no counterpart.
    """Recorded frames without a rebuilt counterpart are mismatches."""
    payload = _payload()
    payload["decoded_frame_sha256"].append("sha256:" + "1" * 64)
    result = replay_brainflow_capture(_sealed(payload), DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])
    assert result.mismatched_indices == (0, 1, 2, 3)


def test_replay_conformance_receipt_passes_the_five_pathology_checks() -> None:
    # One preset stream, three frames, ticks 10/18/26 ms, sequences 1/2/3, at 250 Hz in a
    # descriptor bounded to exactly 250 Hz. The runner therefore observes: NaN payload
    # rejected; doubled rate outside the bounds detected; explicit gap accepted; reversed
    # pair within one epoch detected; new epoch after a reset accepted.
    """Replay conformance receipt passes the five pathology checks."""
    capture = DeviceSessionCapture.model_validate(_payload())
    result = replay_brainflow_capture(capture, DEVICE_CATALOG[DeviceType.OPENBCI_CYTON])
    receipt = replay_conformance_receipt(capture, result)
    assert receipt.passed
    assert receipt.qualification_boundary == "replay_conformance_only_not_hardware_qualification"
    assert {(item.pathology.value, item.observed_outcome.value) for item in receipt.findings} == {
        ("corrupt_payload", "rejected"),
        ("rate_drift", "detected"),
        ("gap", "accepted_explicit"),
        ("reorder", "detected"),
        ("clock_reset", "accepted_explicit"),
    }
    assert len(receipt.frame_sha256) == 3


def test_replay_conformance_receipt_is_reproducible() -> None:
    """Replay conformance receipt is reproducible."""
    capture = DeviceSessionCapture.model_validate(_payload())
    info = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    first = replay_conformance_receipt(capture, replay_brainflow_capture(capture, info))
    second = replay_conformance_receipt(capture, replay_brainflow_capture(capture, info))
    assert first.receipt_sha256 == second.receipt_sha256


def test_replay_conformance_needs_rebuilt_frames() -> None:
    """Replay conformance needs rebuilt frames."""
    capture = DeviceSessionCapture.model_validate(_payload())
    empty = ReplayResult(frames=(), digests=(), mismatched_indices=())
    with pytest.raises(ValueError, match="at least one rebuilt frame"):
        replay_conformance_receipt(capture, empty)
