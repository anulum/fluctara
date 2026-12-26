# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL Clock Synchronisation, Orchestrator & Outbound Outlet Tests
"""Real-surface tests for Lab Streaming Layer (LSL) clock correction, orchestrator
integration, biometric consent gating, production-profile refusal, and outbound
``FluctaraStimulus`` / ``FluctaraMetrics`` publication via real ``pylsl`` sockets.
"""

from __future__ import annotations

import json
import math
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from queue import Empty, Queue
from typing import Any, cast

import pylsl
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices as api_devices
from fluctara.api.v1.privacy import biometric_choice_given, reset_rights_store
from fluctara.contracts.frames import SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
)
from fluctara.devices.errors import (
    LOCAL_HARDWARE_RUNTIME_REQUIRED,
    STREAM_LOST_TRANSPORT_ERROR,
    BiometricChoiceRequiredError,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.neuro import lsl_adapter
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from fluctara.devices.neuro.lsl_adapter import (
    METRICS_OUTLET_CHANNELS,
    MIN_CLOCK_UNCERTAINTY_NS,
    STIMULUS_OUTLET_CHANNELS,
    LslAdapter,
    LslStimulusOutlet,
    _measure_id_for_stream_type,
    _sample_time_correction,
)
from fluctara.devices.neuro.lsl_xml import LSL_UNIT_NOT_DECLARED_QUALITY_CODE
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.ws import devices as ws_devices

pytestmark = pytest.mark.usefixtures("pro_members")

WAIT_S = 120.0

#: Room for the clock probe of liblsl on a busy computer. Its error is at most half of the
#: shortest round trip; the clock shift that the correction has to remove is 12.5 s.
CLOCK_ROOM_NS = 1_000_000_000


def _eventually(condition: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def _make_lsl_outlet(
    *,
    stream_type: str = "EEG",
    channel_count: int = 4,
    rate_hz: float = 256.0,
) -> tuple[pylsl.StreamOutlet, str]:
    """Open a real local ``pylsl.StreamOutlet`` with a unique stream name."""
    name = f"fluctara-lsl-{uuid.uuid4().hex[:10]}"
    info = pylsl.StreamInfo(
        name,
        stream_type,
        channel_count,
        rate_hz,
        "float32",
        f"{name}-source",
    )
    return pylsl.StreamOutlet(info), name


def _lsl_capability_descriptor(catalogue_type: str = "lsl_stream") -> dict[str, Any]:
    examples = json.loads(
        Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
    )
    descriptor = cast(dict[str, Any], examples["known"])
    descriptor["identity"]["catalogue_type"] = catalogue_type
    return descriptor


def _read_xml_channels(info: pylsl.StreamInfo) -> list[tuple[str, str]]:
    """Extract ``(label, unit)`` tuples from an LSL ``StreamInfo`` XML descriptor."""
    result: list[tuple[str, str]] = []
    channels = info.desc().child("channels")
    ch = channels.child("channel")
    while not ch.empty():
        result.append((ch.child_value("label"), ch.child_value("unit")))
        ch = ch.next_sibling("channel")
    return result


class _ClockShiftedInlet:
    """Real ``pylsl.StreamInlet`` wrapper simulating a remote clock offset.

    Delegates every operation to the live ``liblsl`` inlet while shifting pulled
    timestamps by ``+offset_s`` and reporting ``real_time_correction - offset_s``.
    If an adapter ignores ``time_correction()``, emitted timestamps deviate by
    ``offset_s`` seconds instead of aligning to the local monotonic clock.
    """

    def __init__(
        self, inner: pylsl.StreamInlet, base_offset_s: float, step_per_refresh_s: float
    ) -> None:
        self._inner = inner
        self._base_offset_s = base_offset_s
        self._step_per_refresh_s = step_per_refresh_s
        self._tc_calls = 0

    @property
    def tc_calls(self) -> int:
        return self._tc_calls

    def _active_offset(self) -> float:
        idx = max(0, self._tc_calls - 1)
        return self._base_offset_s + idx * self._step_per_refresh_s

    def info(self, timeout: float = pylsl.FOREVER) -> pylsl.StreamInfo:
        return self._inner.info(timeout=timeout)

    def time_correction(self, timeout: float = pylsl.FOREVER) -> float:
        base = float(self._inner.time_correction(timeout=timeout))
        offset = self._base_offset_s + self._tc_calls * self._step_per_refresh_s
        self._tc_calls += 1
        return base - offset

    def pull_chunk(
        self,
        timeout: float = 0.0,
        max_samples: int = 1024,
    ) -> tuple[list[list[float]], list[float]]:
        chunk, timestamps = self._inner.pull_chunk(timeout=timeout, max_samples=max_samples)
        shift = self._active_offset()
        return chunk, [float(ts) + shift for ts in timestamps]

    def close_stream(self) -> None:
        self._inner.close_stream()


class _TimeoutInlet:
    """Minimal non-mock inlet double raising ``TimeoutError`` on ``time_correction``."""

    def time_correction(self, timeout: float = 1.0) -> float:
        del timeout
        raise pylsl.util.TimeoutError("time correction timed out")


class _NonFiniteOffsetInlet:
    """Minimal non-mock inlet double returning a non-finite offset."""

    def time_correction(self, timeout: float = 1.0) -> float:
        del timeout
        return float("nan")


class _NoClockInlet:
    """Minimal non-mock inlet double without a ``time_correction`` attribute."""


def test_lsl_catalog_entry_routes_exclusively_to_lsl_and_never_brainflow() -> None:
    """``LSL_STREAM`` advertises ``lsl_local`` and is refused by ``BrainFlowAdapter``."""
    info = DEVICE_CATALOG[DeviceType.LSL_STREAM]
    assert info.lsl_connectable is True
    assert info.brainflow_connectable is False
    assert info.server_connectable is True
    assert info.board_id == -1
    assert any(path.transport is DeviceTransport.LSL_LOCAL for path in info.paths)

    bf_adapter = BrainFlowAdapter(info)
    with pytest.raises(DeviceNotIntegratedError):
        bf_adapter.connect()


def test_lsl_adapter_and_orchestrator_clock_sync_round_trip_and_loss() -> None:
    """Real ``pylsl`` outlet flows through ``DeviceOrchestrator`` with corrected timestamps."""
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=4, rate_hz=256.0)
    orchestrator = DeviceOrchestrator()
    queue: Queue[dict[str, Any]] = Queue(maxsize=64)
    orchestrator.add_listener(queue)

    conn = orchestrator.connect(
        DeviceType.LSL_STREAM,
        owner="lsl-researcher",
        lsl_stream_type="EEG",
        lsl_stream_name=name,
        lsl_resolve_timeout_s=5.0,
        lsl_stall_timeout_s=60.0,
        lsl_time_correction_interval_s=0.05,
    )
    device_id = conn["device_id"]
    try:
        assert conn["device_type"] == "lsl_stream"
        assert conn["qualification"] == "adapter_implemented_unqualified"
        assert orchestrator.status()["connections"][device_id]["simulated"] is False
        assert conn["status"] == "connected"

        adapter = orchestrator._connections[device_id].adapter
        assert isinstance(adapter, LslAdapter)
        assert adapter.stream_id == f"lsl:{name}"
        assert adapter.stream_ids == (f"lsl:{name}",)
        assert adapter.last_time_correction_s is not None
        assert abs(adapter.last_time_correction_s) * 1e9 < CLOCK_ROOM_NS
        assert adapter.last_clock_uncertainty_ns is not None
        assert adapter.last_clock_uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS

        # Push samples across two periodic time_correction refresh intervals.
        collected: list[dict[str, Any]] = []
        push_mono_before = time.monotonic_ns()
        deadline = time.monotonic() + WAIT_S
        while len(collected) < 3 and time.monotonic() < deadline:
            outlet.push_chunk([[10.0, 20.0, 30.0, 40.0]] * 8)
            try:
                collected.append(queue.get(timeout=0.08))
            except Empty:
                continue
        push_mono_after = time.monotonic_ns()

        assert len(collected) >= 3, "expected at least three clock-corrected LSL frames"
        frames = [SignalFrame.model_validate(item["frame"]) for item in collected]
        first = frames[0]
        assert first.time.role is TimeRole.EXPERIMENT_CORRECTED
        assert first.time.origin is TimeOrigin.CORRECTED_ESTIMATE
        assert first.time.domain_id == "host.monotonic"
        assert first.time.uncertainty_ns is not None
        assert first.time.uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS
        # Bare EEG outlet omits <unit>, so clock sync succeeds while unit warnings are explicit.
        assert [q.code for q in first.quality] == [LSL_UNIT_NOT_DECLARED_QUALITY_CODE] * 4
        assert [q.channel_index for q in first.quality] == [0, 1, 2, 3]

        assert first.source_timestamp_ns is not None
        assert push_mono_before - CLOCK_ROOM_NS <= first.source_timestamp_ns
        assert first.source_timestamp_ns <= push_mono_after + CLOCK_ROOM_NS
        assert isinstance(first.clock_drift_ns, int)
        # The drift contains the delivery, which also lies between the two readings.
        assert abs(first.clock_drift_ns) < push_mono_after - push_mono_before + CLOCK_ROOM_NS

        raw_frame = collected[0]["frame"]
        assert isinstance(raw_frame["lsl_time_correction_s"], float)
        assert raw_frame["lsl_clock_uncertainty_ns"] >= MIN_CLOCK_UNCERTAINTY_NS

        latest = orchestrator.latest_data(owner="lsl-researcher")
        assert latest is not None
        assert len(latest["eeg_channels"]) == 4
        assert isinstance(latest["source_timestamp_ns"], int)

        # Vanishing the outlet reports transport loss and unplugs the connection cleanly.
        del outlet
        assert _eventually(
            lambda: any(
                item["device_id"] == device_id and item["reason"] == STREAM_LOST_TRANSPORT_ERROR
                for item in orchestrator.lost_devices(owner="lsl-researcher")
            )
        )
        assert device_id not in orchestrator.status(owner="lsl-researcher")["connections"]
    finally:
        for cid in list(orchestrator.status()["connections"]):
            orchestrator.disconnect(cid)


def test_lsl_clock_correction_compensates_large_remote_clock_offset_and_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A remote LSL clock shifted by +12.5 s aligns back to host monotonic time."""
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=200.0)
    real_stream_inlet = pylsl.StreamInlet
    wrapped: list[_ClockShiftedInlet] = []

    def shifted_inlet_factory(info: pylsl.StreamInfo, recover: bool = False) -> _ClockShiftedInlet:
        inlet = _ClockShiftedInlet(real_stream_inlet(info, recover=recover), 12.5, 0.004)
        wrapped.append(inlet)
        return inlet

    monkeypatch.setattr(pylsl, "StreamInlet", shifted_inlet_factory)

    adapter = LslAdapter(
        stream_type="EEG",
        name=name,
        resolve_timeout=5.0,
        stall_timeout=60.0,
        time_correction_interval_s=0.05,
    )
    adapter.connect()
    received: Queue[SignalFrame] = Queue(maxsize=64)
    try:
        adapter.start_stream(received.put)
        deadline = time.monotonic() + WAIT_S
        first_frame: SignalFrame | None = None
        mono_before_push = time.monotonic_ns()
        while first_frame is None and time.monotonic() < deadline:
            outlet.push_chunk([[1.5, -2.5]] * 4)
            try:
                first_frame = received.get(timeout=0.05)
            except Empty:
                continue
        mono_after_receipt = time.monotonic_ns()

        assert first_frame is not None
        assert first_frame.time.role is TimeRole.EXPERIMENT_CORRECTED
        assert first_frame.source_timestamp_ns is not None
        # Without the correction of -12.5 s the timestamp would lie that far after the receipt.
        assert mono_before_push - CLOCK_ROOM_NS <= first_frame.source_timestamp_ns
        assert first_frame.source_timestamp_ns <= mono_after_receipt + CLOCK_ROOM_NS
        assert first_frame.clock_drift_ns is not None
        # The drift contains the delivery, so it may lie before zero as long as that took.
        delivery_room_ns = mono_after_receipt - mono_before_push + CLOCK_ROOM_NS
        assert -delivery_room_ns <= first_frame.clock_drift_ns < CLOCK_ROOM_NS

        # Wait past one periodic refresh so the 4 ms clock step updates residual uncertainty.
        assert _eventually(lambda: len(wrapped) == 1 and wrapped[0].tc_calls >= 2)
        assert adapter.last_clock_uncertainty_ns is not None
        assert adapter.last_clock_uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS + 3_000_000
    finally:
        adapter.disconnect()
        del outlet


def test_lsl_stream_types_and_biometric_consent_and_withdrawal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """PPG/EDA/EEG LSL streams map canonical measures and enforce ``PUR-BIOMETRIC`` + withdrawal."""
    assert _measure_id_for_stream_type("EEG") == ("eeg.potential", "uV")
    assert _measure_id_for_stream_type("PPG") == ("ppg.optical", "1")
    assert _measure_id_for_stream_type("EDA") == ("eda.conductance", "uS")
    assert _measure_id_for_stream_type("Markers") == ("event.marker", "1")
    assert _measure_id_for_stream_type("CustomBio") == ("custombio.sample", "1")

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()

    consent_granted = False

    def consent_checker(user_id: str) -> bool:
        return user_id == "lsl-consent-user" and consent_granted

    outlet, name = _make_lsl_outlet(stream_type="PPG", channel_count=2, rate_hz=100.0)
    orchestrator = DeviceOrchestrator(biometric_consent_checker=consent_checker)
    queue: Queue[dict[str, Any]] = Queue(maxsize=64)
    orchestrator.add_listener(queue)

    conn = orchestrator.connect(
        DeviceType.LSL_STREAM,
        owner="lsl-consent-user",
        lsl_stream_type="PPG",
        lsl_stream_name=name,
        lsl_resolve_timeout_s=5.0,
    )
    device_id = conn["device_id"]
    try:
        # Without PUR-BIOMETRIC consent, incoming PPG frames are refused and dropped.
        deadline = time.monotonic() + WAIT_S
        while orchestrator.biometric_refusals == 0 and time.monotonic() < deadline:
            outlet.push_chunk([[0.42, 0.84]] * 4)
            time.sleep(0.03)
        assert orchestrator.biometric_refusals >= 1
        assert orchestrator.latest_data(owner="lsl-consent-user") is None
        assert queue.empty()

        # Grant PUR-BIOMETRIC consent and confirm PPG frames now flow cleanly.
        consent_granted = True
        admitted: dict[str, Any] | None = None
        deadline = time.monotonic() + WAIT_S
        while admitted is None and time.monotonic() < deadline:
            outlet.push_chunk([[0.55, 0.91]] * 4)
            try:
                admitted = queue.get(timeout=0.05)
            except Empty:
                continue
        assert admitted is not None
        latest = orchestrator.latest_data(owner="lsl-consent-user")
        assert latest is not None
        assert len(latest["ppg_channels"]) == 2

        # Withdrawing consent stops the live LSL connection and clears buffered data.
        orchestrator.forget_biometrics("lsl-consent-user")
        assert device_id not in orchestrator.status(owner="lsl-consent-user")["connections"]
        assert orchestrator.latest_data(owner="lsl-consent-user") is None

        # Non-EEG/non-PPG LSL stream types (e.g. ExG -> exg.sample, NIRS -> nirs.sample)
        # must ALSO be refused without PUR-BIOMETRIC and admitted once granted.
        consent_granted = False
        exg_outlet, exg_name = _make_lsl_outlet(stream_type="ExG", channel_count=2, rate_hz=100.0)
        try:
            exg_conn = orchestrator.connect(
                DeviceType.LSL_STREAM,
                owner="lsl-consent-user",
                lsl_stream_type="ExG",
                lsl_stream_name=exg_name,
                lsl_resolve_timeout_s=5.0,
            )
            exg_did = exg_conn["device_id"]
            while not queue.empty():
                queue.get_nowait()
            before_refusals = orchestrator.biometric_refusals
            deadline = time.monotonic() + WAIT_S
            while (
                orchestrator.biometric_refusals == before_refusals and time.monotonic() < deadline
            ):
                exg_outlet.push_chunk([[1.2, -0.8]] * 4)
                time.sleep(0.03)
            assert orchestrator.biometric_refusals > before_refusals
            assert orchestrator.latest_data(owner="lsl-consent-user") is None
            assert queue.empty()

            consent_granted = True
            exg_admitted: dict[str, Any] | None = None
            deadline = time.monotonic() + WAIT_S
            while exg_admitted is None and time.monotonic() < deadline:
                exg_outlet.push_chunk([[2.3, -1.4]] * 4)
                try:
                    exg_admitted = queue.get(timeout=0.05)
                except Empty:
                    continue
            assert exg_admitted is not None
            assert exg_admitted["frame"]["channels"][0]["measure_id"] == "exg.sample"
            orchestrator.disconnect(exg_did, owner="lsl-consent-user")
        finally:
            del exg_outlet
    finally:
        for cid in list(orchestrator.status()["connections"]):
            orchestrator.disconnect(cid)
        del outlet


def test_lsl_rest_connect_and_production_vps_refusal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """REST ``/api/v1/devices/connect`` connects LSL locally and returns 409 under production."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    reset_rights_store()

    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=128.0)
    old_api_mgr = api_devices._manager
    old_ws_mgr = ws_devices._manager
    api_devices._manager = None
    ws_devices._manager = None
    try:
        app = create_app()
        client = TestClient(app)
        token = create_token("lsl-rest-user", get_auth_secret())
        headers = {"Authorization": f"Bearer {token}"}

        cap_resp = client.post(
            "/api/v1/capabilities/devices",
            json=_lsl_capability_descriptor("lsl_stream"),
            headers=headers,
        )
        assert cap_resp.status_code == 200
        cap_id = "device_alpha"

        for purpose in ("PUR-DEVICE", "PUR-BIOMETRIC"):
            choice_resp = client.post(
                "/api/v1/privacy/consent",
                json={"purpose": purpose, "granted": True},
                headers=headers,
            )
            assert choice_resp.status_code == 200
        assert biometric_choice_given("lsl-rest-user") is True

        # Local runtime connect & disconnect succeed via REST.
        connect_resp = client.post(
            "/api/v1/devices/connect",
            json={
                "device_type": "lsl_stream",
                "discovery_device_id": cap_id,
                "allow_unqualified_device": True,
                "lsl_stream_type": "EEG",
                "lsl_stream_name": name,
            },
            headers=headers,
        )
        assert connect_resp.status_code == 200, connect_resp.text
        device_id = connect_resp.json()["device_id"]

        disc_resp = client.post(
            "/api/v1/devices/disconnect",
            json={"device_id": device_id},
            headers=headers,
        )
        assert disc_resp.status_code == 200

        # Under hosted production profile, LSL inbound & outbound transports are refused.
        monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            LslAdapter(stream_type="EEG", name=name).connect()
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            DeviceOrchestrator().connect(
                DeviceType.LSL_STREAM,
                owner="vps-user",
                lsl_stream_type="EEG",
                lsl_stream_name=name,
            )
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            LslStimulusOutlet().open()

        vps_resp = client.post(
            "/api/v1/devices/connect",
            json={
                "device_type": "lsl_stream",
                "discovery_device_id": cap_id,
                "allow_unqualified_device": True,
                "lsl_stream_type": "EEG",
                "lsl_stream_name": name,
            },
            headers=headers,
        )
        assert vps_resp.status_code == 409
        assert vps_resp.json() == {"detail": LOCAL_HARDWARE_RUNTIME_REQUIRED}
    finally:
        if api_devices._manager is not None:
            for cid in list(api_devices._manager.status()["connections"]):
                api_devices._manager.disconnect(cid)
        api_devices._manager = old_api_mgr
        ws_devices._manager = old_ws_mgr
        del outlet


def test_lsl_stimulus_and_metrics_outbound_outlet_round_trip_and_zero_pii(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``LslStimulusOutlet`` publishes synchronised ``FluctaraStimulus`` & ``FluctaraMetrics``."""
    suffix = uuid.uuid4().hex[:8]
    stim_name = f"FluctaraStimulus-{suffix}"
    met_name = f"FluctaraMetrics-{suffix}"

    with LslStimulusOutlet(stimulus_name=stim_name, metrics_name=met_name) as pub:
        assert pub.is_open is True
        assert pub.stimulus_stream_name == stim_name
        assert pub.metrics_stream_name == met_name
        # Idempotent re-open keeps active outlets intact.
        pub.open()

        stim_infos = pylsl.resolve_byprop("name", stim_name, timeout=120)
        met_infos = pylsl.resolve_byprop("name", met_name, timeout=120)
        assert stim_infos, "expected FluctaraStimulus stream to be discoverable"
        assert met_infos, "expected FluctaraMetrics stream to be discoverable"

        stim_inlet = pylsl.StreamInlet(stim_infos[0], recover=False)
        met_inlet = pylsl.StreamInlet(met_infos[0], recover=False)
        try:
            stim_inlet.open_stream(timeout=120)
            met_inlet.open_stream(timeout=120)

            stim_info = stim_inlet.info(timeout=120)
            met_info = met_inlet.info(timeout=120)
            assert _read_xml_channels(stim_info) == list(STIMULUS_OUTLET_CHANNELS)
            assert _read_xml_channels(met_info) == list(METRICS_OUTLET_CHANNELS)

            # Verify zero raw PII identifiers in published XML stream metadata.
            for xml_doc in (stim_info.as_xml().lower(), met_info.as_xml().lower()):
                assert "email" not in xml_doc
                assert "user_id" not in xml_doc
                assert "subject_name" not in xml_doc

            # Push synchronised snapshot and confirm shared timestamp on both inlets.
            emitted_ts = pub.push_snapshot(
                carrier_hz=216.0,
                beat_hz=6.5,
                am_envelope=0.75,
                phase_rad=1.25,
                marker_code=42.0,
                order_parameter_r=0.82,
                trust_gate_state=2,
                coherence=0.91,
                route_refusal_code=0,
            )
            stim_sample, stim_ts = stim_inlet.pull_sample(timeout=120)
            met_sample, met_ts = met_inlet.pull_sample(timeout=120)
            assert stim_sample is not None and met_sample is not None
            assert stim_sample == pytest.approx([216.0, 6.5, 0.75, 1.25, 42.0], rel=1e-5)
            assert met_sample == pytest.approx([0.82, 2.0, 0.91, 0.0], rel=1e-5)
            assert abs(stim_ts - met_ts) < 1e-6
            assert abs(stim_ts - emitted_ts) < 1e-5

            # Push individual stimulus and metrics samples using default local_clock timestamps.
            ts_s = pub.push_stimulus(carrier_hz=180.0, beat_hz=10.0, am_envelope=0.5)
            ts_m = pub.push_metrics(order_parameter_r=0.65, trust_gate_state=1)
            assert math.isfinite(ts_s) and math.isfinite(ts_m)
            s2, _ = stim_inlet.pull_sample(timeout=120)
            m2, _ = met_inlet.pull_sample(timeout=120)
            assert s2 == pytest.approx([180.0, 10.0, 0.5, 0.0, 0.0], rel=1e-5)
            assert m2 == pytest.approx([0.65, 1.0, 0.0, 0.0], rel=1e-5)

            # Reject non-finite or boolean values on outbound publication.
            with pytest.raises(ValueError, match="carrier_hz"):
                pub.push_stimulus(carrier_hz=float("nan"), beat_hz=5.0, am_envelope=0.5)
            with pytest.raises(ValueError, match="order_parameter_r"):
                pub.push_metrics(order_parameter_r=cast(float, True), trust_gate_state=1)
        finally:
            stim_inlet.close_stream()
            met_inlet.close_stream()

    assert pub.is_open is False

    # Closed outlet refuses push operations; missing pylsl fails with install hint.
    with pytest.raises(RuntimeError, match="not open"):
        pub.push_stimulus(carrier_hz=200.0, beat_hz=4.0, am_envelope=0.5)
    with pytest.raises(RuntimeError, match="not open"):
        pub.push_metrics(order_parameter_r=0.5, trust_gate_state=0)
    with pytest.raises(RuntimeError, match="not open"):
        pub.push_snapshot(
            carrier_hz=200.0,
            beat_hz=4.0,
            am_envelope=0.5,
            order_parameter_r=0.5,
            trust_gate_state=0,
        )

    # Account-scoped outbound LSL outlets require PUR-BIOMETRIC before LAN broadcast.
    outlet_granted = False
    gated_outlet = LslStimulusOutlet(
        stimulus_name=f"{stim_name}-gated",
        metrics_name=f"{met_name}-gated",
        owner="lsl-outlet-user",
        biometric_consent_checker=lambda uid: uid == "lsl-outlet-user" and outlet_granted,
    )
    with pytest.raises(BiometricChoiceRequiredError):
        gated_outlet.open()
    assert gated_outlet.is_open is False
    outlet_granted = True
    with gated_outlet:
        assert gated_outlet.is_open is True

    monkeypatch.setattr(lsl_adapter, "HAS_PYLSL", False)
    with pytest.raises(RuntimeError, match="pylsl not installed"):
        LslStimulusOutlet().open()


def test_lsl_validation_and_clock_sync_degradation_paths() -> None:
    """Invalid parameters raise ``ValueError`` and unavailable clock sync degrades cleanly."""
    with pytest.raises(ValueError, match="stall_timeout"):
        LslAdapter(stall_timeout=0.0)
    with pytest.raises(ValueError, match="time_correction_interval_s"):
        LslAdapter(time_correction_interval_s=0.0)
    with pytest.raises(ValueError, match="stream names"):
        LslStimulusOutlet(stimulus_name="")
    with pytest.raises(ValueError, match="nominal_srate"):
        LslStimulusOutlet(nominal_srate=-1.0)

    # Time-correction timeout, non-finite offset, and missing API degrade to None.
    assert _sample_time_correction(_TimeoutInlet(), 0.1, None) is None
    assert _sample_time_correction(_NonFiniteOffsetInlet(), 0.1, None) is None
    assert _sample_time_correction(_NoClockInlet(), 0.1, None) is None

    # Non-finite remote timestamp degrades frame quality cleanly instead of raising.
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=100.0)
    adapter = LslAdapter(stream_type="EEG", name=name, resolve_timeout=5.0)
    adapter.connect()
    try:
        from fluctara.devices.frames import SignalChannel, SignalFrameFactory

        factory = SignalFrameFactory(
            stream_id=adapter.stream_id,
            source_id=adapter.stream_id,
            source_kind="lsl.eeg",
            channels=[
                SignalChannel(
                    channel_id="lsl.channel.0", measure_id="eeg.potential", unit_ucum="uV"
                ),
                SignalChannel(
                    channel_id="lsl.channel.1", measure_id="eeg.potential", unit_ucum="uV"
                ),
            ],
            sample_rate_hz=100.0,
            epoch_id="epoch-nonfinite",
            simulated=False,
            model=name,
        )
        degraded = adapter._build_frame(factory, [[1.0], [2.0]], [float("nan")])
        assert degraded.time.role is TimeRole.HOST_RECEIVE
        assert degraded.quality[0].code == "lsl_source_clock_unverified"
    finally:
        adapter.disconnect()
        del outlet
