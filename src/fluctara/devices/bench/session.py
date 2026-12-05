# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Live Session Recording
"""Record a BrainFlow bench session through the production adapter.

The session opens the catalogued board through :class:`BrainFlowAdapter`,
records every block the adapter builds a frame from together with that frame's
decoded-content digest, and seals the capture under the procedure its catalogue
path resolves to. BrainFlow's synthetic board can stand in for a unit to
rehearse the bench: such a capture names the runtime
``brainflow.synthetic_board``, is always labelled ``synthetic_fixture``, and
therefore can never pass or be published.
"""

from __future__ import annotations

import dataclasses
import math
import platform
import re
import threading
import time
from collections.abc import Mapping
from importlib.metadata import version as package_version

from fluctara import __version__
from fluctara.contracts.device_bench import (
    BenchTarget,
    CaptureAuthority,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.procedures import procedure_for
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.neuro.brainflow_adapter import HAS_BRAINFLOW, BrainFlowAdapter

#: Adapter identifier recorded for captures made through :class:`BrainFlowAdapter`.
BRAINFLOW_ADAPTER_ID = "fluctara.brainflow"
#: Runtime identifier of a session on a real BrainFlow board.
BRAINFLOW_RUNTIME_ID = "brainflow"
#: Runtime identifier of a session on BrainFlow's synthetic board.
SYNTHETIC_RUNTIME_ID = "brainflow.synthetic_board"
#: BrainFlow's board identifier for its in-process synthetic board.
SYNTHETIC_BOARD_ID = -1
#: Longest session one capture may record, in seconds.
MAX_SESSION_S = 3600.0

_VERSION_UNSAFE = re.compile(r"[^A-Za-z0-9._+-]")


def synthetic_board_stand_in(info: DeviceInfo) -> DeviceInfo:
    """Return ``info`` re-pointed at BrainFlow's synthetic board.

    Parameters
    ----------
    info : DeviceInfo
        The catalogue entry of the device being rehearsed.

    Returns
    -------
    DeviceInfo
        The same device type on board ``-1``, with the synthetic board's EEG rows
        and sample rate, no channel map, and only a BrainFlow path.

    Raises
    ------
    RuntimeError
        When BrainFlow is not installed.
    """
    _require_brainflow()
    from brainflow.board_shim import BoardShim

    return dataclasses.replace(
        info,
        board_id=SYNTHETIC_BOARD_ID,
        eeg_channels=tuple(BoardShim.get_eeg_channels(SYNTHETIC_BOARD_ID)),
        sample_rate=int(BoardShim.get_sampling_rate(SYNTHETIC_BOARD_ID)),
        display_name=f"BrainFlow synthetic board standing in for {info.display_name}",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "BrainFlow synthetic board; bench rehearsal only.",
            ),
        ),
        channel_map=(),
    )


def bench_device_info(
    capture: DeviceSessionCapture,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
) -> DeviceInfo:
    """Return the device description a capture replays and is evaluated against.

    Parameters
    ----------
    capture : DeviceSessionCapture
        A sealed capture.
    catalog : mapping
        The device catalogue.

    Returns
    -------
    DeviceInfo
        The catalogue entry, or its synthetic stand-in when the capture was
        recorded on BrainFlow's synthetic board.

    Raises
    ------
    ValueError
        When the capture names a device outside the catalogue, or claims live
        hardware on the synthetic board.
    """
    try:
        device = DeviceType(capture.target.device_type)
    except ValueError:
        raise ValueError(f"{capture.target.device_type!r} is not a catalogue device") from None
    if capture.target.runtime_id != SYNTHETIC_RUNTIME_ID:
        return catalog[device]
    if capture.authority is not CaptureAuthority.SYNTHETIC_FIXTURE:
        raise ValueError("a synthetic-board capture must be labelled synthetic_fixture")
    return synthetic_board_stand_in(catalog[device])


def record_brainflow_session(
    device_type: DeviceType,
    *,
    synthetic: bool,
    tier: EvidenceTier,
    capture_id: str,
    duration_s: float,
    unit_serial_sha256: str,
    firmware_version: str,
    site_id: str,
    hardware_revision: str | None = None,
    serial_port: str | None = None,
    mac_address: str | None = None,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
) -> DeviceSessionCapture:
    """Record one bench session from a BrainFlow board into a sealed capture.

    Parameters
    ----------
    device_type : DeviceType
        Catalogue device under test.
    synthetic : bool
        Record from BrainFlow's synthetic board instead of the unit; the capture
        is then labelled ``synthetic_fixture``.
    tier : EvidenceTier
        Evidence tier; only ``signal_path`` has procedures.
    capture_id : str
        Capture identifier.
    duration_s : float
        Session length in seconds, at most :data:`MAX_SESSION_S`.
    unit_serial_sha256 : str
        Digest of the unit serial, as :func:`unit_serial_digest` computes it.
    firmware_version, site_id : str
        Unit firmware version and bench site identifier.
    hardware_revision : str or None
        Unit hardware revision, when known.
    serial_port, mac_address : str or None
        BrainFlow connection parameters for the unit.
    catalog : mapping
        The device catalogue.

    Returns
    -------
    DeviceSessionCapture
        The sealed capture. A board lost mid-session ends the recording early;
        its disconnection is recorded when it happened.

    Raises
    ------
    ValueError
        When the duration is out of range, or no procedure covers the path and
        tier; nothing is opened in that case.
    RuntimeError
        When BrainFlow is absent, the board cannot open under this runtime, or
        its transport fails as the stream starts.
    pydantic.ValidationError
        When the session forms no valid capture, for example with no blocks.
    """
    if not (math.isfinite(duration_s) and 0 < duration_s <= MAX_SESSION_S):
        raise ValueError(f"duration must be within (0, {MAX_SESSION_S:g}] seconds")
    bench = procedure_for(device_type, DeviceTransport.BRAINFLOW_LOCAL, tier)
    _require_brainflow()
    from brainflow.exit_codes import BrainFlowError

    info = catalog[device_type]
    if synthetic:
        info = synthetic_board_stand_in(info)
    target = BenchTarget(
        device_type=device_type.value,
        transport=DeviceTransport.BRAINFLOW_LOCAL.value,
        adapter_id=BRAINFLOW_ADAPTER_ID,
        adapter_version=__version__,
        unit_serial_sha256=unit_serial_sha256,
        firmware_version=firmware_version,
        hardware_revision=hardware_revision,
        host_os=platform.system().lower() or "unknown",
        host_os_version=_version_label(platform.release()),
        runtime_id=SYNTHETIC_RUNTIME_ID if synthetic else BRAINFLOW_RUNTIME_ID,
        runtime_version=_version_label(package_version("brainflow")),
        application_version=__version__,
        site_id=site_id,
    )
    recorder = CaptureRecorder(
        payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=time.monotonic_ns()
    )
    started_at_utc_us = time.time_ns() // 1_000
    ended = threading.Event()
    closing = threading.Lock()

    def close_once(_reason: str = "closed") -> None:
        with closing:
            if not ended.is_set():
                recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=time.monotonic_ns())
                ended.set()

    adapter = BrainFlowAdapter(info)
    try:
        adapter.connect(serial_port=serial_port, mac_address=mac_address)
    except BrainFlowError as exc:
        raise RuntimeError(f"board transport failed: {exc}") from exc
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=time.monotonic_ns())
    try:
        adapter.start_stream(
            recorder.add_frame,
            close_once,
            on_chunk=brainflow_chunk_sink(recorder, counter_row=_package_counter_row(info)),
        )
        ended.wait(duration_s)
    except (BrainFlowError, OSError) as exc:
        raise RuntimeError(f"board transport failed: {exc}") from exc
    finally:
        adapter.disconnect()
        close_once()
    return recorder.seal(
        capture_id=capture_id,
        target=target,
        tier=tier,
        authority=(
            CaptureAuthority.SYNTHETIC_FIXTURE if synthetic else CaptureAuthority.LIVE_HARDWARE
        ),
        procedure_id=bench.procedure_id,
        procedure_version=bench.version,
        started_at_utc_us=started_at_utc_us,
    )


def _package_counter_row(info: DeviceInfo) -> int | None:
    """Return the board's package-counter row, or ``None`` when it has none."""
    from brainflow.board_shim import BoardShim
    from brainflow.exit_codes import BrainFlowError

    try:
        return int(BoardShim.get_package_num_channel(info.board_id))
    except BrainFlowError:
        return None


def _version_label(value: str) -> str:
    """Return ``value`` reduced to a contract version string."""
    cleaned = _VERSION_UNSAFE.sub("-", value).lstrip("._+-")[:64]
    return cleaned or "unknown"


def _require_brainflow() -> None:
    if not HAS_BRAINFLOW:
        raise RuntimeError("brainflow is required for bench sessions; install fluctara[devices]")
