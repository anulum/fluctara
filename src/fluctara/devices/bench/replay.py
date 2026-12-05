# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Replay
"""Replay a recorded device session through the real adapter frame path.

A replay feeds each recorded block, in recorded order, to the same adapter
function the live stream uses, and compares every rebuilt frame with the
digest recorded live. :func:`decoded_content_digest` covers everything the
adapter decodes (channels, samples, rate, frame order, quality and timestamp
extensions) and leaves out only what is specific to one host session: the
random epoch identifier and absolute host clock readings. Captures of raw
transport bytes are replayed by the browser harness, not here.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np

from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.conformance import (
    MAX_FRAMES,
    AdapterConformanceReceipt,
    AdapterConformanceSuite,
    ExpectedOutcome,
    PathologyExpectation,
    PathologyKind,
)
from fluctara.contracts.device_bench import DeviceSessionCapture, PayloadEncoding
from fluctara.contracts.frames import SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.conformance import run_conformance_suite
from fluctara.devices.neuro.brainflow_adapter import HAS_BRAINFLOW, BrainFlowAdapter

BRAINFLOW_CHANNEL_PREFIX = "brainflow:"
_HOST_SESSION_EXTENSIONS = ("arrival_monotonic_ns",)
_HOST_SESSION_TIME_FIELDS = ("epoch_id", "ticks")
_REPLAY_EXPECTATIONS = (
    PathologyExpectation(
        scenario_id="pathology.corrupt",
        pathology=PathologyKind.CORRUPT_PAYLOAD,
        expected_outcome=ExpectedOutcome.REJECTED,
    ),
    PathologyExpectation(
        scenario_id="pathology.rate-drift",
        pathology=PathologyKind.RATE_DRIFT,
        expected_outcome=ExpectedOutcome.DETECTED,
    ),
    PathologyExpectation(
        scenario_id="pathology.gap",
        pathology=PathologyKind.GAP,
        expected_outcome=ExpectedOutcome.ACCEPTED_EXPLICIT,
    ),
    PathologyExpectation(
        scenario_id="pathology.reorder",
        pathology=PathologyKind.REORDER,
        expected_outcome=ExpectedOutcome.DETECTED,
    ),
    PathologyExpectation(
        scenario_id="pathology.clock-reset",
        pathology=PathologyKind.CLOCK_RESET,
        expected_outcome=ExpectedOutcome.ACCEPTED_EXPLICIT,
    ),
)


@dataclass(frozen=True)
class ReplayResult:
    """Frames rebuilt from a capture and their comparison with the live record.

    Attributes
    ----------
    frames : tuple of SignalFrame
        Frames rebuilt in recorded order.
    digests : tuple of str
        Their decoded-content digests.
    mismatched_indices : tuple of int
        Positions where a rebuilt digest differs from, or has no counterpart in,
        the capture's recorded digests.
    """

    frames: tuple[SignalFrame, ...]
    digests: tuple[str, ...]
    mismatched_indices: tuple[int, ...]

    @property
    def matches(self) -> bool:
        """Whether every rebuilt frame reproduces its recorded digest."""
        return not self.mismatched_indices


def decoded_content_digest(frame: SignalFrame) -> str:
    """Return the digest of a frame's decoded content.

    The canonical frame JSON is hashed without the epoch identifier, the
    absolute host tick and the absolute arrival-time extension; derived values
    such as clock drift depend only on time differences and stay included.

    Parameters
    ----------
    frame : SignalFrame
        A canonical signal frame.

    Returns
    -------
    str
        ``sha256:`` followed by 64 lowercase hexadecimal digits.
    """
    payload = frame.model_dump(mode="json", by_alias=True)
    payload["time"] = {
        key: value for key, value in payload["time"].items() if key not in _HOST_SESSION_TIME_FIELDS
    }
    for key in _HOST_SESSION_EXTENSIONS:
        payload.pop(key, None)
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def replay_brainflow_capture(capture: DeviceSessionCapture, info: DeviceInfo) -> ReplayResult:
    """Rebuild a BrainFlow capture's frames through :meth:`BrainFlowAdapter.build_frame`.

    Parameters
    ----------
    capture : DeviceSessionCapture
        A capture of BrainFlow board blocks (``brainflow_rows_f64le``).
    info : DeviceInfo
        The catalogue entry the capture was recorded with.

    Returns
    -------
    ReplayResult
        Rebuilt frames, their digests and the positions that do not match.

    Raises
    ------
    ValueError
        When the capture is not BrainFlow blocks, names another device, uses a
        channel with no preset, or holds a block that is not whole board rows.
    RuntimeError
        When BrainFlow is not installed.
    """
    if capture.payload_encoding is not PayloadEncoding.BRAINFLOW_ROWS_F64LE:
        raise ValueError(
            f"{capture.payload_encoding.value} captures do not replay through BrainFlow; "
            "transport_bytes captures replay in the browser harness"
        )
    if capture.target.device_type != info.device_type.value:
        raise ValueError("capture device does not match the catalogue entry")
    if not HAS_BRAINFLOW:
        raise RuntimeError("brainflow is required to replay BrainFlow captures")
    from brainflow.board_shim import BoardShim

    adapter = BrainFlowAdapter(info)
    streams = {state.layout.preset_label: state for state in adapter.replay_streams()}
    frames: list[SignalFrame] = []
    for packet in capture.packets:
        label = packet.channel.removeprefix(BRAINFLOW_CHANNEL_PREFIX)
        state = streams.get(label) if packet.channel.startswith(BRAINFLOW_CHANNEL_PREFIX) else None
        if state is None:
            raise ValueError(f"packet {packet.index}: no BrainFlow preset for {packet.channel}")
        rows = int(BoardShim.get_num_rows(info.board_id, state.layout.preset))
        values = np.frombuffer(packet.payload(), dtype="<f8")
        if values.size == 0 or values.size % rows:
            raise ValueError(f"packet {packet.index} payload is not a whole number of board rows")
        frames.append(adapter.build_frame(state, values.reshape(rows, -1), packet.host_receive_ns))
    digests = tuple(decoded_content_digest(frame) for frame in frames)
    recorded = capture.decoded_frame_sha256
    mismatched = tuple(
        index
        for index in range(max(len(digests), len(recorded)))
        if index >= len(digests) or index >= len(recorded) or digests[index] != recorded[index]
    )
    return ReplayResult(frames=tuple(frames), digests=digests, mismatched_indices=mismatched)


def replay_conformance_receipt(
    capture: DeviceSessionCapture,
    result: ReplayResult,
) -> AdapterConformanceReceipt:
    """Run the replay conformance suite over a capture's rebuilt frames.

    The frames of the first rebuilt stream are relabelled as simulated replay,
    with an epoch derived from the capture digest so that re-running the replay
    yields the same receipt, and checked against all five pathologies under a
    replay capability descriptor bounded to the stream's exact rate. The receipt
    stays replay conformance only; it never qualifies the unit.

    Parameters
    ----------
    capture : DeviceSessionCapture
        The replayed capture.
    result : ReplayResult
        Its replay.

    Returns
    -------
    AdapterConformanceReceipt
        The hash-bound replay receipt.

    Raises
    ------
    ValueError
        When the replay rebuilt no frame.
    """
    if not result.frames:
        raise ValueError("replay conformance needs at least one rebuilt frame")
    seal = capture.capture_sha256.removeprefix("sha256:")[:16]
    stream_id = result.frames[0].stream_id
    frames = tuple(
        _as_replay_frame(frame, epoch_id=f"replay-{seal}")
        for frame in result.frames
        if frame.stream_id == stream_id
    )[:MAX_FRAMES]
    suite = AdapterConformanceSuite(
        schema="fluctara.adapter-conformance-suite.v1",
        suite_id=f"replay:{seal}",
        suite_version=1,
        authority="replay",
        adapter_id=capture.target.adapter_id,
        adapter_version=capture.target.adapter_version,
        capability=_replay_descriptor(capture, frames[0], device_id=f"replay.{seal}"),
        frames=frames,
        expectations=_REPLAY_EXPECTATIONS,
    )
    return run_conformance_suite(suite)


def _as_replay_frame(frame: SignalFrame, *, epoch_id: str) -> SignalFrame:
    """Relabel a rebuilt frame as simulated replay on a deterministic epoch."""
    time = frame.time.model_copy(
        update={
            "role": TimeRole.SYNTHETIC_SIMULATION,
            "origin": TimeOrigin.SYNTHETIC,
            "domain_id": f"simulation:{frame.stream_id}",
            "epoch_id": epoch_id,
        }
    )
    source = frame.source.model_copy(update={"simulated": True})
    relabelled = frame.model_copy(update={"time": time, "source": source})
    return SignalFrame.model_validate(relabelled.model_dump(mode="json", by_alias=True))


def _capability_id(value: str) -> str:
    """Map a catalogue or stream identifier into the capability identifier alphabet.

    Capability identifiers admit no underscore, so underscores become hyphens.
    """
    return value.replace("_", "-")[:96]


def _replay_descriptor(
    capture: DeviceSessionCapture,
    frame: SignalFrame,
    *,
    device_id: str,
) -> CapabilityDescriptor:
    """Describe one replayed stream as a replay-authority sensor at its exact rate."""
    rate = frame.sampling_rate.numerator_hz / frame.sampling_rate.denominator
    observed_ns = capture.started_at_utc_us * 1_000
    target = capture.target
    return CapabilityDescriptor.model_validate(
        {
            "schema": "fluctara.capability-descriptor.v1",
            "descriptor_id": device_id,
            "revision": 1,
            "observed_at_ns": observed_ns,
            "identity": {
                "runtime_device_id": device_id,
                "manufacturer": None,
                "model_name": f"Bench replay of catalogue device {target.device_type}",
                "hardware_revision": target.hardware_revision,
                "firmware_version": target.firmware_version,
                "application_version": target.application_version,
                "catalogue_type": None,
                "unknown_device": False,
            },
            "state": "present",
            "authority": "replay",
            "permissions": [
                {
                    "permission_id": "biosignal.read",
                    "state": "granted",
                    "scope": "bench replay input",
                    "observed_at_ns": observed_ns,
                }
            ],
            "transports": [
                {
                    "transport_id": "replay.capture",
                    "kind": "replay",
                    "protocol": "fluctara-frame-v1",
                    "bidirectional": False,
                    "encrypted": False,
                    "authority": "replay",
                }
            ],
            "channels": [
                {
                    "channel_id": _capability_id(frame.stream_id),
                    "role": "sensor",
                    "modality_id": _capability_id(frame.channels[0].measure_id.split(".")[0]),
                    "site_ids": [_capability_id(target.site_id)],
                    "rate": {
                        "minimum_hz": rate,
                        "maximum_hz": rate,
                        "preferred_hz": rate,
                        "supported_hz": [rate],
                    },
                    "formats": [
                        {
                            "format_id": "frame.float64.channel-major",
                            "media_type": "application/vnd.fluctara.frame+json",
                            "sample_type": "float64",
                            "channel_count": len(frame.channels),
                            "byte_order": "not_applicable",
                            "layout": "channel_major",
                        }
                    ],
                    "clock": {
                        "clock_id": "clock.replay",
                        "domain": "simulation",
                        "synchronization": "host_aligned",
                        "resolution_ns": 1,
                        "maximum_error_ns": 0,
                        "drift_ppm": 0.0,
                        "authority": "replay",
                    },
                    "transport_ids": ["replay.capture"],
                    "permission_ids": ["biosignal.read"],
                    "telemetry": [],
                    "calibration": {
                        "state": "not_applicable",
                        "calibration_id": None,
                        "observed_at_ns": None,
                        "expires_at_ns": None,
                        "authority": "replay",
                        "source_ref": f"capture:{capture.capture_sha256}",
                    },
                    "limits": [],
                    "qualification_state": "passive_read_only",
                    "degraded_mode_ids": [],
                }
            ],
            "degraded_modes": [],
        }
    )
