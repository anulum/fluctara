# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physical Audio Routing Probe
"""PipeWire discovery and full-duplex execution for audio routing evidence."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import soundfile as sf
from pydantic import ValidationError

from fluctara.audio.routing_measurement import build_probe_signal, build_routing_receipt
from fluctara.contracts.audio_routing import (
    AudioEndpointInventory,
    AudioRoutingEnvelope,
    AudioRoutingInventory,
    AudioRoutingPlan,
    RoutingMode,
    audio_routing_digest,
)
from fluctara.ops._process import run_text, start_recorder


class AudioRoutingProbeError(RuntimeError):
    """Raised when physical audio routing evidence cannot be collected safely."""


def load_audio_routing_plan(path: Path) -> AudioRoutingPlan:
    """Load a strict routing plan without accepting unknown fields.

    Parameters
    ----------
    path : Path
        Private JSON plan path.

    Returns
    -------
    AudioRoutingPlan
        Validated immutable plan.

    Raises
    ------
    AudioRoutingProbeError
        If the path is unreadable or the document violates the contract.
    """
    try:
        return AudioRoutingPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise AudioRoutingProbeError("audio routing plan is not valid readable JSON") from exc


def discover_pipewire_inventory(
    plan: AudioRoutingPlan,
    *,
    observed_at: datetime | None = None,
) -> AudioRoutingInventory:
    """Discover exact playback/capture endpoints and active playback links.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Plan naming the required PipeWire nodes.
    observed_at : datetime | None
        Optional offset-aware observation time for deterministic evidence tests.

    Returns
    -------
    AudioRoutingInventory
        Endpoint identities, raw formats, and concurrent stream count.

    Raises
    ------
    AudioRoutingProbeError
        If PipeWire discovery is unavailable, ambiguous, or incomplete.
    """
    result = _run_process(("pw-dump",), timeout=15.0)
    if result.returncode != 0:
        raise AudioRoutingProbeError("PipeWire inventory command failed")
    try:
        records = json.loads(result.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise AudioRoutingProbeError("PipeWire inventory is not valid JSON") from exc
    if not isinstance(records, list):
        raise AudioRoutingProbeError("PipeWire inventory root must be a list")
    playback_record = _find_node(records, plan.playback_node)
    capture_record = _find_node(records, plan.capture_node)
    playback = _endpoint(playback_record)
    capture = _endpoint(capture_record)
    active_streams = _active_playback_streams(records, playback.node_id)
    return AudioRoutingInventory(
        observed_at=_utc(observed_at or datetime.now(UTC)),
        playback=playback,
        capture=capture,
        concurrent_playback_streams=active_streams,
    )


def run_audio_routing_probe(
    plan: AudioRoutingPlan,
    *,
    raw_capture_path: Path | None = None,
) -> AudioRoutingEnvelope:
    """Execute one bounded full-duplex probe and return a redacted envelope.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Operator-approved physical routing plan.
    raw_capture_path : Path | None
        New private path used only when the plan explicitly retains raw capture.

    Returns
    -------
    AudioRoutingEnvelope
        Digest-bound receipt without raw audio samples.

    Raises
    ------
    AudioRoutingProbeError
        If custody, endpoint, subprocess, capture, or continuity checks fail.
    """
    if plan.retain_raw_capture != (raw_capture_path is not None):
        raise AudioRoutingProbeError("raw capture custody does not match the routing plan")
    inventory = discover_pipewire_inventory(plan)
    _require_inventory_matches_plan(plan, inventory)
    if plan.mode is RoutingMode.EXCLUSIVE and inventory.concurrent_playback_streams:
        raise AudioRoutingProbeError("exclusive routing probe refuses concurrent playback streams")
    probe = build_probe_signal(plan)
    started_at = datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix="fluctara-audio-routing-") as temporary_name:
        temporary = Path(temporary_name)
        stimulus_path = temporary / "stimulus.wav"
        capture_path = temporary / "capture.wav"
        sf.write(
            stimulus_path,
            probe.samples.astype(np.float32),
            plan.sample_rate,
            format="WAV",
            subtype="FLOAT",
        )
        recorder = _start_recorder(plan, capture_path)
        try:
            _wait_for_recorder(capture_path, recorder)
            launch_offset_frames = _capture_frame_count(capture_path)
            playback = _run_process(_playback_command(plan, stimulus_path), timeout=120.0)
            if playback.returncode != 0:
                raise AudioRoutingProbeError("PipeWire playback probe failed")
            time.sleep(max(0.05, plan.tail_frames / plan.sample_rate))
        finally:
            _stop_recorder(recorder)
        capture, captured_rate = _read_capture(capture_path)
        if captured_rate != plan.sample_rate:
            raise AudioRoutingProbeError("captured sample rate does not match the routing plan")
        if raw_capture_path is not None:
            _retain_private_capture(capture_path, raw_capture_path)
        post_run_inventory = discover_pipewire_inventory(plan)
        receipt = build_routing_receipt(
            plan,
            inventory,
            post_run_inventory,
            probe,
            capture,
            launch_offset_frames=launch_offset_frames,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            toolchain_sha256=audio_routing_toolchain_sha256(),
            raw_capture_retained=raw_capture_path is not None,
        )
    return AudioRoutingEnvelope(
        schema_version="fluctara.audio-routing-envelope.v1",
        receipt=receipt,
        receipt_sha256=audio_routing_digest(receipt),
    )


def verify_audio_routing_envelope(
    plan: AudioRoutingPlan,
    envelope_path: Path,
) -> AudioRoutingEnvelope:
    """Verify envelope integrity and its exact plan binding.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Exact plan expected by the receipt.
    envelope_path : Path
        Existing private receipt envelope path.

    Returns
    -------
    AudioRoutingEnvelope
        Validated envelope whose receipt and plan digests match.

    Raises
    ------
    AudioRoutingProbeError
        If the envelope is unreadable, invalid, modified, or bound elsewhere.
    """
    try:
        envelope = AudioRoutingEnvelope.model_validate_json(
            envelope_path.read_text(encoding="utf-8")
        )
    except (OSError, ValidationError) as exc:
        raise AudioRoutingProbeError("audio routing envelope is invalid") from exc
    if envelope.receipt.plan_id != plan.plan_id or envelope.receipt.plan_sha256 != (
        audio_routing_digest(plan)
    ):
        raise AudioRoutingProbeError("audio routing envelope does not match its plan")
    return envelope


def audio_routing_toolchain_sha256() -> str:
    """Hash the contracts, analysis, adapter, and runtime versions.

    Returns
    -------
    str
        Lowercase SHA-256 digest of source hashes and runtime versions.

    Notes
    -----
    ``AudioRoutingProbeError`` — If an exact source or PipeWire tool version cannot
    be read.
    """
    here = Path(__file__).resolve()
    analysis = here.parents[1] / "audio" / "routing_measurement.py"
    contracts = here.parents[1] / "contracts" / "audio_routing.py"
    versions = {
        "adapter_sha256": _file_sha256(here),
        "analysis_sha256": _file_sha256(analysis),
        "contracts_sha256": _file_sha256(contracts),
        "numpy": np.__version__,
        "soundfile": sf.__version__,
        "pw_dump": _tool_version(("pw-dump", "--version")),
        "pw_play": _tool_version(("pw-play", "--version")),
        "pw_record": _tool_version(("pw-record", "--version")),
    }
    rendered = json.dumps(versions, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(rendered).hexdigest()


def _find_node(records: list[Any], node_name: str) -> dict[str, Any]:
    """Require exactly one PipeWire node with the requested name."""
    matches = [
        record
        for record in records
        if isinstance(record, dict)
        and record.get("type") == "PipeWire:Interface:Node"
        and _props(record).get("node.name") == node_name
    ]
    if len(matches) != 1:
        raise AudioRoutingProbeError("PipeWire endpoint is missing or ambiguous")
    return matches[0]


def _endpoint(record: dict[str, Any]) -> AudioEndpointInventory:
    """Read the node identity, channel layout and sample rate from the PipeWire record."""
    props = _props(record)
    try:
        node_id = int(record["id"])
        positions = tuple(
            position.strip().casefold() for position in str(props["audio.position"]).split(",")
        )
        return AudioEndpointInventory(
            node_id=node_id,
            object_serial=int(props["object.serial"]),
            node_name=str(props["node.name"]),
            description=str(props["node.description"]),
            device_identity=str(props["alsa.long_card_name"]),
            driver=str(props["alsa.driver_name"]),
            sample_rate=_endpoint_rate(record),
            channels=int(props["audio.channels"]),
            channel_positions=positions,
            resolution_bits=int(props["alsa.resolution_bits"]),
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise AudioRoutingProbeError("PipeWire endpoint metadata is incomplete") from exc


def _endpoint_rate(record: dict[str, Any]) -> int:
    """Use the sole advertised format’s fixed rate or its default within the allowed range."""
    info = record.get("info")
    if not isinstance(info, dict):
        raise AudioRoutingProbeError("PipeWire endpoint info is missing")
    params = info.get("params")
    if not isinstance(params, dict):
        raise AudioRoutingProbeError("PipeWire endpoint format metadata is missing")
    formats = params.get("EnumFormat")
    if not isinstance(formats, list) or len(formats) != 1 or not isinstance(formats[0], dict):
        raise AudioRoutingProbeError("PipeWire endpoint format is ambiguous")
    try:
        rate = formats[0]["rate"]
        if isinstance(rate, int) and not isinstance(rate, bool):
            return rate
        if isinstance(rate, dict):
            default = int(rate["default"])
            minimum = int(rate["min"])
            maximum = int(rate["max"])
            if minimum <= default <= maximum:
                return default
    except (KeyError, TypeError, ValueError) as exc:
        raise AudioRoutingProbeError("PipeWire endpoint rate is missing") from exc
    raise AudioRoutingProbeError("PipeWire endpoint rate is missing")


def _active_playback_streams(records: list[Any], playback_node_id: int) -> int:
    """Count distinct output nodes with active or running links to the playback target."""
    output_nodes: set[int] = set()
    for record in records:
        if not isinstance(record, dict) or record.get("type") != "PipeWire:Interface:Link":
            continue
        props = _props(record)
        try:
            targets_playback = int(props.get("link.input.node", -1)) == playback_node_id
            output_node = int(props.get("link.output.node", -1))
        except TypeError, ValueError:
            continue
        info = record.get("info")
        state = info.get("state") if isinstance(info, dict) else None
        if targets_playback and state in {"active", "running"}:
            output_nodes.add(output_node)
    return len(output_nodes)


def _props(record: dict[str, Any]) -> dict[str, Any]:
    """Return the node properties or an empty mapping for incomplete metadata."""
    info = record.get("info")
    props = info.get("props") if isinstance(info, dict) else None
    return props if isinstance(props, dict) else {}


def _require_inventory_matches_plan(
    plan: AudioRoutingPlan,
    inventory: AudioRoutingInventory,
) -> None:
    """Reject playback or capture formats that differ from the planned probe."""
    if (
        inventory.playback.sample_rate != plan.sample_rate
        or inventory.capture.sample_rate != plan.sample_rate
        or inventory.playback.channels != plan.playback_channels
        or inventory.capture.channels != plan.capture_channels
    ):
        raise AudioRoutingProbeError("PipeWire endpoint format does not match the routing plan")


def _start_recorder(plan: AudioRoutingPlan, capture_path: Path) -> subprocess.Popen[bytes]:
    """Start the recorder with the selected PipeWire environment and capture destination."""
    try:
        return start_recorder(_record_command(plan, capture_path), env=_process_environment())
    except OSError as exc:
        raise AudioRoutingProbeError("PipeWire capture probe could not start") from exc


def _wait_for_recorder(capture_path: Path, recorder: subprocess.Popen[bytes]) -> None:
    """Wait up to five seconds for a live recorder to write at least 44 bytes."""
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if recorder.poll() is not None:
            raise AudioRoutingProbeError("PipeWire capture probe stopped before playback")
        if capture_path.exists() and capture_path.stat().st_size >= 44:
            return
        time.sleep(0.01)
    raise AudioRoutingProbeError("PipeWire capture probe did not become ready")


def _stop_recorder(recorder: subprocess.Popen[bytes]) -> None:
    """Interrupt recording and kill the process if it misses the shutdown deadline."""
    if recorder.poll() is not None:
        return
    recorder.send_signal(signal.SIGINT)
    try:
        recorder.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        recorder.kill()
        recorder.wait(timeout=5.0)


def _record_command(plan: AudioRoutingPlan, capture_path: Path) -> tuple[str, ...]:
    """Build the capture command for the planned input node and channel map."""
    return (
        "pw-record",
        "--target",
        plan.capture_node,
        "--rate",
        str(plan.sample_rate),
        "--channels",
        str(plan.capture_channels),
        "--channel-map",
        _channel_map(plan.capture_channels),
        "--format",
        "f32",
        "--latency",
        "256",
        "--properties",
        "stream.dont-remix=true node.name=fluctara-audio-routing-capture",
        str(capture_path),
    )


def _playback_command(plan: AudioRoutingPlan, stimulus_path: Path) -> tuple[str, ...]:
    """Build the playback command for the stimulus and the planned output node."""
    return (
        "pw-play",
        "--target",
        plan.playback_node,
        "--rate",
        str(plan.sample_rate),
        "--channels",
        str(plan.playback_channels),
        "--channel-map",
        _channel_map(plan.playback_channels),
        "--format",
        "f32",
        "--latency",
        "256",
        "--properties",
        "stream.dont-remix=true node.name=fluctara-audio-routing-playback",
        str(stimulus_path),
    )


def _channel_map(channels: int) -> str:
    """List the auxiliary PipeWire ports in zero-based channel order."""
    return ",".join(f"AUX{index}" for index in range(channels))


def _run_process(command: tuple[str, ...], *, timeout: float) -> subprocess.CompletedProcess[str]:
    """Run a timed probe command and translate process errors into probe failures."""
    try:
        return run_text(command, env=_process_environment(), timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioRoutingProbeError("audio routing subprocess failed") from exc


def _process_environment() -> dict[str, str]:
    """Pass only the search path and available PipeWire connection settings to the probe."""
    environment = {"PATH": os.environ.get("PATH", os.defpath)}
    for name in ("XDG_RUNTIME_DIR", "PIPEWIRE_REMOTE"):
        value = os.environ.get(name)
        if value:
            environment[name] = value
    return environment


def _read_capture(path: Path) -> tuple[npt.NDArray[np.float64], int]:
    """Read frames as a two-dimensional float64 array and return the sample rate in hertz."""
    try:
        samples, sample_rate = sf.read(path, dtype="float64", always_2d=True)
    except (OSError, RuntimeError) as exc:
        raise AudioRoutingProbeError("PipeWire capture artefact is unreadable") from exc
    return np.asarray(samples, dtype=np.float64), int(sample_rate)


def _capture_frame_count(path: Path) -> int:
    """Read the frame count from the capture header without loading the samples."""
    try:
        return int(sf.info(path).frames)
    except (OSError, RuntimeError) as exc:
        raise AudioRoutingProbeError("PipeWire capture clock is unreadable") from exc


def _retain_private_capture(source: Path, destination: Path) -> None:
    """Publish a complete owner-only recording without replacing an existing entry."""
    target = destination.expanduser().absolute()
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (
            source.open("rb") as input_stream,
            tempfile.NamedTemporaryFile(dir=target.parent, mode="wb") as output_stream,
        ):
            shutil.copyfileobj(input_stream, output_stream, length=1024 * 1024)
            output_stream.flush()
            os.fsync(output_stream.fileno())
            # A hard link claims the final name atomically and leaves any winner untouched.
            os.link(output_stream.name, target)
    except FileExistsError as exc:
        raise AudioRoutingProbeError("raw capture destination already exists") from exc
    except OSError as exc:
        raise AudioRoutingProbeError("raw capture custody failed") from exc


def _tool_version(command: tuple[str, ...]) -> str:
    """Read up to 256 characters from the first version line of a successful command."""
    result = _run_process(command, timeout=5.0)
    if result.returncode != 0:
        raise AudioRoutingProbeError("PipeWire tool version query failed")
    version = (result.stdout or result.stderr).strip().splitlines()
    if not version:
        raise AudioRoutingProbeError("PipeWire tool version is empty")
    return version[0][:256]


def _file_sha256(path: Path) -> str:
    """Compute the source file’s SHA-256 digest in one-mebibyte blocks."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise AudioRoutingProbeError("audio routing toolchain source is unreadable") from exc
    return digest.hexdigest()


def _utc(value: datetime) -> datetime:
    """Convert an offset-aware probe timestamp to UTC and reject ambiguous local times."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise AudioRoutingProbeError("audio routing timestamp must include a UTC offset")
    return value.astimezone(UTC)


__all__ = [
    "AudioRoutingProbeError",
    "audio_routing_toolchain_sha256",
    "discover_pipewire_inventory",
    "load_audio_routing_plan",
    "run_audio_routing_probe",
    "verify_audio_routing_envelope",
]
