# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Session Helper Tests
"""Serial digests, inventory sealing, synthetic stand-ins and session refusals."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from pathlib import Path
from types import CodeType
from typing import Any, cast

import pytest
from brainflow.board_shim import BoardShim, BrainFlowInputParams
from brainflow.exit_codes import BrainFlowError, BrainFlowExitCodes
from pydantic import ValidationError

from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    CaptureAuthority,
    DeviceSessionCapture,
    EvidenceTier,
    UnitAcquisition,
)
from fluctara.devices.bench import session
from fluctara.devices.bench.evidence import seal_inventory_entry, unit_serial_digest
from fluctara.devices.bench.session import (
    SYNTHETIC_RUNTIME_ID,
    bench_device_info,
    record_brainflow_session,
    synthetic_board_stand_in,
)
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from tests.unit._device_events import at_entry

FIXTURES = Path(__file__).parents[2] / "tests/fixtures"
INVENTORY_DIGEST = "sha256:582647238df0117f97a61d0aa13397cf59e098aa94ec39bc775545f3ea18c375"
UNIT = "sha256:" + hashlib.sha256(b"session-unit").hexdigest()


def _fixture(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def _capture(**target: str) -> dict[str, Any]:
    payload = _fixture("device_session_capture_v1.json")
    payload["target"].update(target)
    return payload


def _sealed(payload: dict[str, Any]) -> DeviceSessionCapture:
    payload["capture_sha256"] = ZERO_DIGEST
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return DeviceSessionCapture.model_validate(payload)


def _session(**overrides: Any) -> DeviceSessionCapture:
    arguments: dict[str, Any] = {
        "synthetic": True,
        "tier": EvidenceTier.SIGNAL_PATH,
        "capture_id": "unit.session.0001",
        "duration_s": 0.2,
        "unit_serial_sha256": UNIT,
        "firmware_version": "v3.1.2",
        "site_id": "bench.unit-test",
    }
    arguments.update(overrides)
    device = arguments.pop("device_type", DeviceType.OPENBCI_CYTON)
    return record_brainflow_session(device, **arguments)


def test_the_unit_serial_digest_is_the_sha256_of_the_exact_serial() -> None:
    # sha256(b"SN-0001"), computed outside this code base.
    """The unit serial digest is the SHA-256 of the exact serial."""
    assert unit_serial_digest("SN-0001") == (
        "sha256:3f4121280dae2169135b9090bbd6f4d42f168460dbd3910fe9b9636a0d01c92b"
    )
    for serial in ("", " SN-0001", "SN-0001\n"):
        with pytest.raises(ValueError, match="unit serial"):
            unit_serial_digest(serial)


def test_sealing_an_inventory_entry_reproduces_the_independent_fixture_digest() -> None:
    """Sealing an inventory entry reproduces the independent fixture digest."""
    fixture = _fixture("device_unit_inventory_v1.json")
    entry = seal_inventory_entry(
        entry_id=fixture["entry_id"],
        device_type=DeviceType.OPENBCI_CYTON,
        unit_serial_sha256=fixture["unit_serial_sha256"],
        received_on=fixture["received_on"],
        acquisition=UnitAcquisition.LOAN,
        supplier=fixture["supplier"],
    )
    assert entry.entry_sha256 == INVENTORY_DIGEST
    with pytest.raises(ValidationError, match="calendar date"):
        seal_inventory_entry(
            entry_id="bad.date",
            device_type=DeviceType.OPENBCI_CYTON,
            unit_serial_sha256=UNIT,
            received_on="2026-02-30",
            acquisition=UnitAcquisition.PURCHASE,
            supplier="Nobody.",
        )


def test_the_synthetic_stand_in_keeps_the_device_and_opens_only_the_synthetic_board() -> None:
    """The synthetic stand in keeps the device and opens only the synthetic board."""
    cyton = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    stand_in = synthetic_board_stand_in(cyton)
    assert stand_in.device_type is DeviceType.OPENBCI_CYTON
    assert stand_in.board_id == -1
    assert stand_in.sample_rate == BoardShim.get_sampling_rate(-1)
    assert stand_in.eeg_channels == tuple(BoardShim.get_eeg_channels(-1))
    assert stand_in.channel_map == ()
    assert [(path.transport, path.status) for path in stand_in.paths] == [
        (DeviceTransport.BRAINFLOW_LOCAL, IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED)
    ]
    assert cyton.board_id != -1


def test_the_replay_device_follows_the_capture_runtime() -> None:
    """The replay device follows the capture runtime."""
    catalogue = bench_device_info(_sealed(_capture()))
    assert catalogue is DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    synthetic = bench_device_info(_sealed(_capture(runtime_id=SYNTHETIC_RUNTIME_ID)))
    assert synthetic.board_id == -1
    live = _capture(runtime_id=SYNTHETIC_RUNTIME_ID)
    live["authority"] = "live_hardware"
    with pytest.raises(ValueError, match="synthetic_fixture"):
        bench_device_info(_sealed(live))
    with pytest.raises(ValueError, match="not a catalogue device"):
        bench_device_info(_sealed(_capture(device_type="not_a_device")))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"duration_s": 0.0}, "duration"),
        ({"duration_s": math.nan}, "duration"),
        ({"duration_s": 3600.5}, "duration"),
        ({"tier": EvidenceTier.ON_BODY}, "on_body"),
        ({"device_type": DeviceType.POLAR_H10}, "no adapter"),
    ],
)
def test_sessions_are_refused_before_any_board_opens(
    overrides: dict[str, Any], message: str
) -> None:
    """Sessions are refused before any board opens."""
    with pytest.raises(ValueError, match=message):
        _session(**overrides)


def test_a_unit_that_cannot_be_opened_is_reported_without_a_capture() -> None:
    """A unit that cannot be opened is reported without a capture."""
    BoardShim.disable_board_logger()
    with pytest.raises(RuntimeError, match="board transport failed"):
        _session(synthetic=False, serial_port="/dev/fluctara-bench-no-such-port")


def test_a_stream_that_fails_to_start_is_reported_and_the_board_released() -> None:
    """A competing stream wins the start race. The same session must then be reusable."""
    board = BoardShim(-1, BrainFlowInputParams())
    assert not board.is_prepared()
    start = BrainFlowAdapter.start_stream.__code__
    disconnect = BrainFlowAdapter.disconnect.__code__
    release = BoardShim.release_session.__code__
    calls: list[CodeType] = []

    def compete(code: CodeType) -> None:
        calls.append(code)
        if code == start:
            # Both handles address the same prepared synthetic session in BrainFlow.
            assert board.is_prepared()
            board.start_stream()

    try:
        with (
            at_entry(compete, start, disconnect, release),
            pytest.raises(RuntimeError, match="board transport failed") as caught,
        ):
            _session()
        cause = caught.value.__cause__
        assert isinstance(cause, BrainFlowError)
        assert cause.exit_code == BrainFlowExitCodes.STREAM_ALREADY_RUN_ERROR.value
        assert calls == [start, disconnect, release]
        assert not board.is_prepared()

        capture = _session()
        assert capture.authority == CaptureAuthority.SYNTHETIC_FIXTURE
        assert capture.packets and capture.decoded_frame_sha256
        assert not board.is_prepared()
    finally:
        if board.is_prepared():
            board.release_session()


def test_a_board_without_a_package_counter_records_no_device_counters() -> None:
    """A board without a package counter records no device counters."""
    unknown = dataclasses.replace(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON], board_id=987_654)
    assert session._package_counter_row(unknown) is None
    assert session._package_counter_row(synthetic_board_stand_in(unknown)) == (
        BoardShim.get_package_num_channel(-1)
    )


def test_host_version_strings_are_reduced_to_the_contract_alphabet() -> None:
    """Host version strings are reduced to the contract alphabet."""
    assert session._version_label("7.0.0-44-generic") == "7.0.0-44-generic"
    assert session._version_label("10.0 (build 22631)") == "10.0--build-22631-"
    assert session._version_label("+++") == "unknown"
    assert len(session._version_label("9" * 80)) == 64
