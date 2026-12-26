# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Orchestrator
"""Device data routing to listeners and attached engines.

Central device orchestrator — routes device data to its listeners, an attached EVS
engine and an attached closed-loop coordinator.

EEG band powers and RR intervals are analysed where they are consumed: the closed-loop
coordinator accumulates each channel into a full window before it computes band powers,
so the small packets live adapters deliver are analysed there, not here.

A physical device whose stream is lost (its adapter reports a transport failure) is
dropped at once: its connection and its latest sample are forgotten, so nothing serves
the stale reading, the closed-loop coordinator unplugs its stream through the existing
hot-unplug path, and the loss is recorded for the owner. Reconnecting is explicit.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from queue import Full, Queue
from typing import Any

from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    SYNTHETIC_BOARD_ID,
    DeviceCategory,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import (
    BiometricChoiceRequiredError,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.frames import signal_frame_to_device_data
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, BrainFlowPlayback
from fluctara.devices.neuro.brainflow_inventory import recording_inventory, recording_sources
from fluctara.devices.neuro.brainflow_knight import KNIGHT_BOARDS
from fluctara.devices.neuro.brainflow_recordings import RecordedBoard
from fluctara.devices.neuro.lsl_adapter import (
    DEFAULT_TIME_CORRECTION_INTERVAL_S,
    LslAdapter,
)
from fluctara.devices.neuro.synthetic import (
    SyntheticDevice,
    SyntheticEEGConfig,
    SyntheticHRConfig,
)
from fluctara.refusals import RequestRefusal

#: How many stream losses the orchestrator keeps for owners to read back.
MAX_RECORDED_LOSSES = 64


#: Three 1.5 s display polls. This window describes receipt, not physiological validity.
SIGNAL_WINDOW_MS = 4500
_SIGNAL_KEYS = ("eeg", "ecg", "emg", "eog", "accel", "gyro", "eda")


@dataclass(frozen=True, slots=True)
class _RecentSignal:
    """A bounded display summary that never retains sample values."""

    channels: int
    simulated: bool
    expires_ms: int


def _channel_counts(data: Mapping[str, Any]) -> dict[str, int]:
    """Count populated rows by modality before entering the dispatch lock."""
    counts = {}
    for kind in _SIGNAL_KEYS:
        rows = data.get(kind + "_channels")
        if rows:
            counts[kind] = sum(
                any(math.isfinite(v) and (kind != "eda" or v > 0) for v in row) for row in rows
            )
    if (rr := data.get("hr_rr_ms")) is not None:
        counts["rr"] = int(math.isfinite(rr) and rr > 0)
    return counts


def _signal_status(
    signals: Mapping[str, _RecentSignal], now_ms: int
) -> dict[str, dict[str, int | bool]]:
    """Project unexpired counts with a relative lifetime independent of the client clock."""
    return {
        kind: {
            "channels": reading.channels,
            "simulated": reading.simulated,
            "remaining_ms": reading.expires_ms - now_ms,
        }
        for kind, reading in signals.items()
        if reading.expires_ms > now_ms
    }


@dataclass
class DeviceConnection:
    """One live connection, its adapter or synthetic source, and its owner."""

    device_info: DeviceInfo | RecordedBoard
    adapter: BrainFlowAdapter | LslAdapter | None = None
    synthetic: SyntheticDevice | None = None
    device_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    connected_at: float = field(default_factory=time.time)
    samples_received: int = 0
    last_sample_time: float | None = None
    owner: str | None = None
    capability_device_id: str | None = None
    simulated: bool = False
    recent_signals: dict[str, _RecentSignal] = field(default_factory=dict, repr=False)
    startup_lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False, compare=False
    )

    @property
    def source_type(self) -> str:
        """Use the recorded ID when no catalogue device type represents the file."""
        if isinstance(self.device_info, RecordedBoard):
            return f"brainflow:recording:{self.device_info.board_id}"
        return self.device_info.device_type.value

    def record_samples(self, samples: int, counts: Mapping[str, int], simulated: bool) -> None:
        """Update the sample counters and per-modality display window under the manager lock."""
        if samples:
            self.samples_received += samples
            self.last_sample_time = time.time()
        expires = time.monotonic_ns() // 1_000_000 + SIGNAL_WINDOW_MS
        # Independent presets can alternate EEG and motion on the same board.
        for kind, count in counts.items():
            if count:
                self.recent_signals[kind] = _RecentSignal(
                    count, self.simulated or simulated, expires
                )
            else:
                self.recent_signals.pop(kind, None)


class DeviceOrchestrator:
    """Own device connections and route their samples to the analysis pipelines."""

    def __init__(
        self,
        catalog: Mapping[DeviceType, DeviceInfo] | None = None,
        *,
        biometric_consent_checker: Callable[[str], bool] | None = None,
    ) -> None:
        """Start with no connections, listeners or attached engines.

        Parameters
        ----------
        catalog : Mapping[DeviceType, DeviceInfo] | None
            The device catalogue to connect from; ``None`` is the product catalogue.
        biometric_consent_checker : Callable[[str], bool] | None
            Optional predicate ``(owner) -> bool`` verifying an active
            ``PUR-BIOMETRIC`` grant before physical biometric channels are ingested
            or retained.
        """
        self._catalog: Mapping[DeviceType, DeviceInfo] = (
            DEVICE_CATALOG if catalog is None else catalog
        )
        self._biometric_consent_checker = biometric_consent_checker
        self._losses: deque[dict[str, Any]] = deque(maxlen=MAX_RECORDED_LOSSES)
        self._connections: dict[str, DeviceConnection] = {}
        self._lock = threading.Lock()
        self._listeners: dict[Queue[Any], str | None] = {}
        self._listener_groups: dict[str | None, dict[Queue[Any], None]] = {}
        self._evs_engine: Any = None
        self._coordinator: Any = None
        self._latest_data: dict[str, Any] | None = None
        self._latest_data_owner: str | None = None
        self._owner_latest: dict[str, dict[str, Any]] = {}
        self._listener_drops = 0
        self._biometric_refusals = 0

    def set_evs_engine(self, engine: Any) -> None:
        """Attach the EVS engine that receives the first EEG channel."""
        self._evs_engine = engine

    def set_coordinator(self, coordinator: Any) -> None:
        """Attach the closed-loop coordinator that receives every frame."""
        self._coordinator = coordinator

    def add_listener(self, queue: Queue[Any], *, owner: str | None = None) -> None:
        """Subscribe a queue to one account or to all samples for trusted local consumers.

        Parameters
        ----------
        queue : Queue[Any]
            Destination for projected samples. Registering it twice is idempotent.
        owner : str | None
            Receive only this account's connections. Omit for trusted in-process use.

        Raises
        ------
        ValueError
            The queue already belongs to a different subscription.
        """
        with self._lock:
            if queue in self._listeners and self._listeners[queue] != owner:
                raise ValueError("Remove the listener before changing its owner")
            self._listeners[queue] = owner
            self._listener_groups.setdefault(owner, {})[queue] = None

    def remove_listener(self, queue: Queue[Any]) -> None:
        """Unregister a listener queue. Ignore an unknown queue."""
        with self._lock:
            if queue not in self._listeners:
                return
            owner = self._listeners.pop(queue)
            group = self._listener_groups[owner]
            del group[queue]
            if not group:
                del self._listener_groups[owner]

    def list_catalog(self) -> list[dict[str, Any]]:
        """Project the catalogue with each device's paths, status and server reachability."""
        return [
            {
                "device_type": info.device_type.value,
                "category": info.category.value,
                "board_id": info.board_id,
                "eeg_channels": list(info.eeg_channels),
                "channel_map": list(info.channel_map),
                "sample_rate": info.sample_rate,
                "display_name": info.display_name,
                "authority": "catalogue_only",
                "integration": info.integration.value,
                "server_connectable": info.server_connectable,
                "paths": [
                    {
                        "transport": path.transport.value,
                        "status": path.status.value,
                        "requirement": path.requirement,
                    }
                    for path in info.paths
                ],
            }
            for info in self._catalog.values()
        ]

    def _require_recording_access(self, owner: str | None) -> None:
        """Check the runtime and account grant before opening any recording."""
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        if (
            not owner
            or self._biometric_consent_checker is None
            or self._is_biometric_refused(owner, is_physical=True)
        ):
            raise BiometricChoiceRequiredError()

    def _validate_brainflow_options(
        self,
        info: DeviceInfo,
        owner: str | None,
        brainflow_playback: BrainFlowPlayback | None,
        brainflow_exg_montage: BrainFlowExgMontage | None,
    ) -> bool:
        """Check recording access and report whether to recheck consent at stream start."""
        if brainflow_playback is not None and not info.brainflow_replayable:
            raise ValueError(f"{info.display_name} has no BrainFlow path to replay a recording")

        configuring_inputs = brainflow_exg_montage is not None or (
            brainflow_playback is None and info.board_id in KNIGHT_BOARDS
        )
        if configuring_inputs and not info.brainflow_connectable:
            raise ValueError("BrainFlow ExG montage requires a local BrainFlow device")
        if brainflow_playback is not None:
            self._require_recording_access(owner)
            return True
        if configuring_inputs:
            if owner is None or self._biometric_consent_checker is None:
                raise BiometricChoiceRequiredError()
            if self._is_biometric_refused(owner, is_physical=True):
                raise BiometricChoiceRequiredError()
        return configuring_inputs

    @staticmethod
    def _brainflow_options(
        poll_interval_s: float | None,
        brainflow_playback: BrainFlowPlayback | None,
        brainflow_exg_montage: BrainFlowExgMontage | None,
    ) -> dict[str, Any]:
        """Leave unspecified driver options at their adapter defaults."""
        options: dict[str, Any] = {}
        if poll_interval_s is not None:
            options["poll_interval_s"] = poll_interval_s
        if brainflow_playback is not None:
            options["playback"] = brainflow_playback
        if brainflow_exg_montage is not None:
            options["exg_montage"] = brainflow_exg_montage
        return options

    def connect(
        self,
        device_type: DeviceType,
        serial_port: str | None = None,
        mac_address: str | None = None,
        eeg_config: SyntheticEEGConfig | None = None,
        hr_config: SyntheticHRConfig | None = None,
        owner: str | None = None,
        capability_device_id: str | None = None,
        poll_interval_s: float | None = None,
        lsl_stream_type: str = "EEG",
        lsl_stream_name: str | None = None,
        lsl_resolve_timeout_s: float = 5.0,
        lsl_stall_timeout_s: float = 2.0,
        lsl_time_correction_interval_s: float = DEFAULT_TIME_CORRECTION_INTERVAL_S,
        brainflow_playback: BrainFlowPlayback | None = None,
        brainflow_exg_montage: BrainFlowExgMontage | None = None,
    ) -> dict[str, Any]:
        """Connect a device and route its stream into the pipelines.

        ``owner`` binds the connection to an authenticated account so that
        :meth:`disconnect`, :meth:`status` and :meth:`latest_data` can be
        scoped to it. ``owner=None`` is a trusted in-process caller (the
        session orchestrator, direct-call unit tests) that sees every
        connection — the multi-user REST/WebSocket surfaces always pass the
        authenticated user, so one account can neither read nor disconnect
        another's device.

        ``brainflow_playback`` replays a recording of the catalogued BrainFlow board instead
        of opening it. Playback always requires a local runtime and an owner with an
        active ``PUR-BIOMETRIC`` grant before opening and again before streaming. The
        connection then reports itself simulated, as does every frame it delivers.
        ``brainflow_exg_montage`` is bound to this connection and requires an owner
        with an active biometric grant before opening the board.
        """
        info = self._catalog.get(device_type)
        if info is None:
            raise RequestRefusal(f"Unknown device type: {device_type}")
        recheck_consent = self._validate_brainflow_options(
            info, owner, brainflow_playback, brainflow_exg_montage
        )
        synthetic_type = device_type in (DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR)
        conn = DeviceConnection(
            device_info=info,
            owner=owner,
            capability_device_id=capability_device_id,
            simulated=synthetic_type,
        )

        if synthetic_type:
            if device_type == DeviceType.SYNTHETIC_EEG:
                eeg_config = eeg_config or SyntheticEEGConfig()
            else:  # SYNTHETIC_HR (the outer guard admits only these two)
                hr_config = hr_config or SyntheticHRConfig()
                eeg_config = None
            conn.synthetic = SyntheticDevice(eeg_config=eeg_config, hr_config=hr_config)
            cb_did: str = conn.device_id
            conn.synthetic.start(partial(self._on_device_data, cb_did))
            with self._lock:
                self._connections[conn.device_id] = conn
        else:
            # Only an implemented local BrainFlow or LSL path may open a transport; a
            # physical type never falls back to BrainFlow's synthetic board (board id -1),
            # and local hardware transports are refused on the hosted production service.
            if brainflow_playback is None and not info.server_connectable:
                raise DeviceNotIntegratedError(info)
            if not local_hardware_transports_enabled():
                raise LocalHardwareRuntimeRequiredError()
            adapter: BrainFlowAdapter | LslAdapter
            if (
                info.lsl_connectable
                and brainflow_exg_montage is None
                and brainflow_playback is None
            ):
                adapter = LslAdapter(
                    stream_type=lsl_stream_type,
                    name=lsl_stream_name,
                    resolve_timeout=lsl_resolve_timeout_s,
                    stall_timeout=lsl_stall_timeout_s,
                    time_correction_interval_s=lsl_time_correction_interval_s,
                )
                adapter.connect()
            else:
                options = self._brainflow_options(
                    poll_interval_s, brainflow_playback, brainflow_exg_montage
                )
                # Other transports also use -1 as a placeholder for an absent board.
                conn.simulated = (
                    brainflow_playback is not None or info.board_id == SYNTHETIC_BOARD_ID
                )
                adapter = BrainFlowAdapter(info, **options)
                adapter.connect(serial_port=serial_port, mac_address=mac_address)
            self._start_adapter(conn, adapter, recheck_consent)
        return self._connection_result(conn)

    def list_brainflow_recordings(self) -> list[dict[str, Any]]:
        """List the audited local file presets or a reason for each pinned hardware ID.

        This describes recording support without opening a file, granting consent,
        probing hardware or changing live device discovery.
        """
        return recording_inventory(self._catalog)

    def connect_recording(
        self,
        board_id: int,
        playback: BrainFlowPlayback,
        *,
        owner: str,
        poll_interval_s: float | None = None,
        brainflow_exg_montage: BrainFlowExgMontage | None = None,
    ) -> dict[str, Any]:
        """Replay a local recording under its owner's active biometric grant.

        The access check raises ``BiometricChoiceRequiredError`` without an
        active grant and ``LocalHardwareRuntimeRequiredError`` on a hosted
        runtime. The adapter can reject an unsupported preset or montage
        with ``ValueError`` before starting the stream.

        Parameters
        ----------
        board_id : int
            Recorded board from the local recording inventory.
        playback : BrainFlowPlayback
            Default preset and any audited additional files.
        owner : str
            Account checked before opening, before startup and on each frame.
        poll_interval_s : float | None
            Optional adapter polling interval.
        brainflow_exg_montage : BrainFlowExgMontage | None
            Explicit modality assignments for shared electrical inputs.

        Returns
        -------
        dict[str, Any]
            Owner-scoped connection receipt with simulated qualification.

        Raises
        ------
        RequestRefusal
            The recording request is malformed or the board has no audited playback path.
        """
        self._require_recording_access(owner)
        if type(board_id) is not int or not isinstance(playback, BrainFlowPlayback):
            raise RequestRefusal("A recording requires a hardware ID and playback files")
        info = recording_sources(self._catalog).get(board_id)
        if info is None or (isinstance(info, DeviceInfo) and not info.brainflow_replayable):
            raise RequestRefusal("No audited recording path for this board")
        adapter = BrainFlowAdapter(
            board_id if isinstance(info, RecordedBoard) else info,
            playback=playback,
            poll_interval_s=poll_interval_s,
            exg_montage=brainflow_exg_montage,
        )
        conn = DeviceConnection(device_info=info, owner=owner, simulated=True)
        adapter.connect()
        self._start_adapter(conn, adapter, True)
        return self._connection_result(conn)

    def _start_adapter(
        self,
        conn: DeviceConnection,
        adapter: BrainFlowAdapter | LslAdapter,
        recheck_consent: bool,
    ) -> None:
        """Register before the first callback and release the session if startup fails."""
        conn.adapter = adapter
        stream_did: str = conn.device_id
        # Registered before the stream starts: a stream lost on its very first poll
        # then finds its connection to drop, unplug and record.
        with self._lock:
            self._connections[stream_did] = conn
        try:
            if recheck_consent and self._is_biometric_refused(conn.owner, is_physical=True):
                raise BiometricChoiceRequiredError()
            # A consent query can outlive the connection. Serialise native startup
            # with deliberate shutdown, without blocking callbacks on the registry.
            with conn.startup_lock:
                with self._lock:
                    if self._connections.get(stream_did) is not conn:
                        raise RequestRefusal("The device disconnected before streaming began")
                adapter.start_stream(
                    partial(self._on_device_data, stream_did),
                    on_lost=partial(self._on_device_lost, stream_did),
                )
        except BaseException:
            # A stream that did not start is dropped and its board released; a
            # concurrent disconnect may already have done both.
            with contextlib.suppress(KeyError):
                self.disconnect(stream_did)
            raise

    def _connection_result(self, conn: DeviceConnection) -> dict[str, Any]:
        """Report a connection only if it survived startup and still owns its slot."""
        with self._lock:
            if self._connections.get(conn.device_id) is not conn:
                raise RuntimeError("The device disconnected during startup")
            return {
                "device_id": conn.device_id,
                "device_type": conn.source_type,
                "status": "connected",
                "capability_device_id": conn.capability_device_id,
                # Opening a catalogue adapter does not qualify the hardware.
                "qualification": (
                    IntegrationStatus.SIMULATED.value
                    if conn.simulated
                    else IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value
                ),
            }

    def disconnect(self, device_id: str, owner: str | None = None) -> None:
        """Disconnect a device by id, scoped to ``owner`` when supplied.

        A device the caller does not own is indistinguishable from a missing
        one (``KeyError`` → 404), so no cross-account existence oracle leaks.
        ``owner=None`` is the trusted in-process path (disconnect by id
        regardless of owner).
        """
        with self._lock:
            conn = self._connections.get(device_id)
            if conn is None or (owner is not None and conn.owner != owner):
                raise KeyError(f"No device with id: {device_id}")
            self._detach_locked(device_id)
        self._stop_connection(conn)

    def _detach_locked(self, device_id: str) -> DeviceConnection:
        """Remove the connection and its latest frame while holding the registry lock."""
        conn = self._connections.pop(device_id)
        self._forget_latest_locked(device_id, conn)
        return conn

    @staticmethod
    def _stop_connection(conn: DeviceConnection) -> None:
        """Stop workers outside the registry lock so pending callbacks can finish."""
        if conn.synthetic is not None:
            conn.synthetic.stop()
        if conn.adapter is not None:
            with conn.startup_lock:
                conn.adapter.disconnect()

    def _forget_latest_locked(self, device_id: str, conn: DeviceConnection) -> None:
        """Drop the latest sample of ``device_id`` wherever it is held (caller holds the lock)."""
        if (
            conn.owner is not None
            and self._owner_latest.get(conn.owner, {}).get("device_id") == device_id
        ):
            self._owner_latest.pop(conn.owner, None)
        if self._latest_data is not None and self._latest_data.get("device_id") == device_id:
            self._latest_data = None
            self._latest_data_owner = None

    def _unplug_adapter_streams(self, adapter: Any) -> None:
        """Unplug every stream emitted by ``adapter`` from the attached coordinator."""
        if self._coordinator is None:
            return
        raw_ids = getattr(adapter, "stream_ids", None)
        stream_ids = (
            tuple(raw_ids)
            if isinstance(raw_ids, (tuple, list)) and raw_ids
            else (adapter.stream_id,)
        )
        for sid in stream_ids:
            self._coordinator.unplug_sensor_stream(sid)

    def _on_device_lost(self, device_id: str, reason: str) -> None:
        """Drop a device whose stream was lost, unplug it and record the loss.

        Called once by the adapter, on its polling thread, after it has marked itself
        disconnected. The connection and its latest sample are forgotten so no caller
        reads the stale value, the coordinator's hot-unplug zeroes any Kuramoto slots bound
        to the stream, and the adapter releases what the transport left.
        """
        with self._lock:
            conn = self._connections.pop(device_id, None)
        # A deliberate disconnect that raced the failure has already dropped the connection
        # and released its adapter; there is nothing left to stop.
        if conn is not None:
            self._release_lost(device_id, conn, reason)

    def _release_lost(self, device_id: str, conn: DeviceConnection, reason: str) -> None:
        """Forget a lost connection's latest sample, record the loss, unplug and release it."""
        adapter = conn.adapter
        assert adapter is not None  # only an adapter's stream can be lost
        with self._lock:
            self._forget_latest_locked(device_id, conn)
            self._losses.append(
                {
                    "device_id": device_id,
                    "device_type": conn.source_type,
                    "reason": reason,
                    "lost_at": time.time(),
                    "owner": conn.owner,
                }
            )
        self._unplug_adapter_streams(adapter)
        adapter.disconnect()

    def lost_devices(self, owner: str | None = None) -> list[dict[str, Any]]:
        """Return recorded stream losses, oldest first, scoped to ``owner`` when supplied.

        ``owner=None`` (trusted in-process) returns every recorded loss; a scoped caller
        sees only its own. The owner is never part of the returned records.
        """
        with self._lock:
            losses = list(self._losses)
        return [
            {key: value for key, value in loss.items() if key != "owner"}
            for loss in losses
            if owner is None or loss["owner"] == owner
        ]

    def _physical_ids_locked(self, owner: str) -> list[str]:
        """Select the account's physical and recording connections under the registry lock."""
        return [
            device_id
            for device_id, connection in self._connections.items()
            if connection.owner == owner and connection.synthetic is None
        ]

    def physical_count(self, owner: str) -> int:
        """Count the physical devices of one account that are open now.

        Parameters
        ----------
        owner : str
            Account that connected them.

        Returns
        -------
        int
            Open connections without the synthetic sources.
        """
        with self._lock:
            return len(self._physical_ids_locked(owner))

    def disconnect_physical(self, owner: str) -> int:
        """Detach all physical and recording sources before waiting for any worker."""
        with self._lock:
            connections = [
                self._detach_locked(device_id) for device_id in self._physical_ids_locked(owner)
            ]
        # A driver failure must not prevent the remaining sessions from closing.
        with contextlib.ExitStack() as cleanup:
            for conn in reversed(connections):
                cleanup.callback(self._stop_connection, conn)
        return len(connections)

    def forget_biometrics(self, owner: str) -> int:
        """Stop physical biometric streams and clear cached frames for ``owner``.

        Called on ``PUR-BIOMETRIC`` withdrawal and account erasure through
        :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`.
        """
        stopped = self.disconnect_physical(owner)
        cleared = 0
        with self._lock:
            for conn in self._connections.values():
                if conn.owner == owner:
                    conn.recent_signals.clear()
            if owner in self._owner_latest:
                self._owner_latest.pop(owner, None)
                cleared += 1
            if self._latest_data_owner == owner:
                self._latest_data = None
                self._latest_data_owner = None
        return stopped + cleared

    def status(self, owner: str | None = None) -> dict[str, Any]:
        """Report connections, scoped to ``owner`` when supplied.

        ``owner=None`` (trusted in-process) returns every connection; a
        scoped caller sees only its own. The ``owner`` is never serialised.
        Recent signal counts expire independently for each device and modality.
        """
        with self._lock:
            connections = {}
            now_ms = time.monotonic_ns() // 1_000_000
            for did, conn in self._connections.items():
                if owner is not None and conn.owner != owner:
                    continue
                connections[did] = {
                    "device_type": conn.source_type,
                    "category": DeviceCategory.EEG.value
                    if isinstance(conn.device_info, RecordedBoard)
                    else conn.device_info.category.value,
                    "display_name": conn.device_info.display_name,
                    "samples_received": conn.samples_received,
                    "last_sample_time": conn.last_sample_time,
                    "connected_at": conn.connected_at,
                    "capability_device_id": conn.capability_device_id,
                    "simulated": conn.simulated,
                    "recent_signals": _signal_status(conn.recent_signals, now_ms),
                }
        return {"connections": connections}

    def latest_data(self, owner: str | None = None) -> dict[str, Any] | None:
        """Return the most recent sample, scoped to ``owner`` when supplied.

        ``owner=None`` (trusted in-process) returns the global most-recent
        blob; a scoped caller reads only the most recent sample from its own
        devices, so another account's live biometric stream is not exposed.
        """
        if owner is None:
            return self._latest_data
        return self._owner_latest.get(owner)

    @property
    def listener_drops(self) -> int:
        """Return how many samples a full or failing listener could not accept."""
        return self._listener_drops

    @property
    def biometric_refusals(self) -> int:
        """Return how many physical sensor frames were refused without ``PUR-BIOMETRIC``."""
        return self._biometric_refusals

    def owner_of(self, device_id: str) -> str | None:
        """Return the owner bound to ``device_id`` (``None`` if unowned/absent)."""
        with self._lock:
            conn = self._connections.get(device_id)
            return conn.owner if conn is not None else None

    def _is_biometric_refused(self, owner: str | None, *, is_physical: bool) -> bool:
        """Return ``True`` when a physical-connection sensor frame lacks ``PUR-BIOMETRIC``.

        Runs outside ``self._lock`` so consent queries never serialise concurrent
        connections, status reads, or synthetic streams. Every sensor frame on a
        physical connection requires ``PUR-BIOMETRIC`` ("Optional biometric and
        sensor processing"), regardless of channel naming or client-supplied
        ``frame.source.simulated``.
        """
        if self._biometric_consent_checker is None or owner is None or not is_physical:
            return False
        return not self._biometric_consent_checker(owner)

    def ingest_frame(
        self,
        device_id: str,
        frame: SignalFrame,
        *,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Programmatic boundary for ingesting one canonical :class:`SignalFrame`.

        Intended for external and local-bridge producers routing canonical
        frames through an active device connection. Enforces account ownership
        and ``PUR-BIOMETRIC`` admission for every sensor frame on a physical
        connection (regardless of channel naming or client-supplied
        ``frame.source.simulated``) before storing or fanning out the sample.

        Parameters
        ----------
        device_id : str
            Device that supplied the incoming frame.
        frame : SignalFrame
            Incoming device measurements for this acquisition step.
        owner : str | None
            Account whose records may be accessed.

        Returns
        -------
        dict[str, Any]
            Ingestion result for the supplied signal frame.

        Raises
        ------
        KeyError
            If ``device_id`` is unknown or does not belong to ``owner``.
        BiometricChoiceRequiredError
            If ``device_id`` is a physical connection and its owner lacks an
            active ``PUR-BIOMETRIC`` grant.
        RequestRefusal
            The connection is playing a recording and cannot accept external frames.
        """
        projected = signal_frame_to_device_data(frame)
        with self._lock:
            conn = self._connections.get(device_id)
            if conn is None or (owner is not None and conn.owner != owner):
                raise KeyError(f"No device with id: {device_id}")
            conn_owner = conn.owner
            is_physical = conn.synthetic is None
        if self._is_biometric_refused(conn_owner, is_physical=is_physical):
            with self._lock:
                self._biometric_refusals += 1
            raise BiometricChoiceRequiredError()
        if isinstance(conn.adapter, BrainFlowAdapter) and conn.adapter.is_playback:
            raise RequestRefusal("A recording only accepts frames from its playback adapter")
        self._store_and_dispatch(device_id, frame, projected)
        return projected

    def _on_device_data(self, device_id: str, data: dict[str, Any] | SignalFrame) -> None:
        """Project incoming frames and check the owner’s biometric choice before dispatch."""
        canonical: SignalFrame | None
        projected: dict[str, Any]
        if isinstance(data, SignalFrame):
            canonical = data
            projected = signal_frame_to_device_data(data)
        else:
            canonical = None
            projected = data
        with self._lock:
            conn = self._connections.get(device_id)
            if conn is None:
                return
            conn_owner = conn.owner
            is_physical = conn.synthetic is None
        if self._is_biometric_refused(conn_owner, is_physical=is_physical):
            with self._lock:
                self._biometric_refusals += 1
            return
        self._store_and_dispatch(device_id, canonical, projected)

    def _store_and_dispatch(
        self,
        device_id: str,
        canonical: SignalFrame | None,
        projected: dict[str, Any],
    ) -> None:
        """Update the connection’s stored data and count listener failures during dispatch."""
        counts = _channel_counts(projected)
        simulated = canonical is not None and canonical.source.simulated
        with self._lock:
            conn = self._connections.get(device_id)
            if conn is None:
                return
            eeg = projected.get("eeg_channels")
            # Combined EEG and R–R batches share one time axis. An isolated
            # interval counts once, while timestamp-only generator ticks count zero.
            n = (
                canonical.sample_count
                if canonical is not None
                else (len(eeg[0]) if eeg else counts.get("rr", 0))
            )
            conn.record_samples(n, counts, simulated)
            # Stored under the lock, so a disconnect or a loss that forgets this device's
            # latest sample cannot be followed by this one.
            projected["device_id"] = device_id
            self._latest_data = projected
            self._latest_data_owner = conn.owner
            if conn.owner is not None:
                self._owner_latest[conn.owner] = projected

        if eeg and self._evs_engine is not None:
            for voltage in eeg[0]:
                self._evs_engine.add_sample(voltage)

        if self._coordinator is not None:
            self._coordinator.on_data(canonical if canonical is not None else projected)

        with self._lock:
            listeners = list(self._listener_groups.get(None, {}))
            if conn.owner is not None:
                listeners.extend(self._listener_groups.get(conn.owner, {}))
        for q in listeners:
            try:
                q.put_nowait(projected)
            except Full:
                try:
                    q.get_nowait()
                    q.put_nowait(projected)
                except Exception:
                    # A misbehaving listener must not stop the fan-out to the others;
                    # the lost sample is counted instead of disappearing silently.
                    self._listener_drops += 1
