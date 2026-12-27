# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device stream retirement
"""Exercise deliberate shutdown and withdrawal during real device delivery."""

from __future__ import annotations

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Queue
from threading import Event
from types import CodeType
from typing import Any
from uuid import uuid4

import pylsl
import pytest

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.catalog import DeviceType
from fluctara.devices.errors import BiometricChoiceRequiredError
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.evs.scorer import EVSScorer
from tests.device_choices import device_choices, record_biometric_choice
from tests.unit._device_events import at_entry


@contextmanager
def _inlet(manager: DeviceOrchestrator, owner: str) -> Iterator[tuple[str, pylsl.StreamOutlet]]:
    """Keep the native producer alive until every test has detached its consumer."""
    name = f"detach-{uuid4().hex}"
    outlet = pylsl.StreamOutlet(pylsl.StreamInfo(name, "EEG", 1, 256.0, "float32", name))
    key = manager.connect(
        DeviceType.LSL_STREAM,
        owner=owner,
        lsl_stream_name=name,
        lsl_resolve_timeout_s=120.0,
        lsl_stall_timeout_s=120.0,
    )["device_id"]
    try:
        assert outlet.wait_for_consumers(120)
        yield key, outlet
    finally:
        if manager.owner_of(key) == owner:
            manager.disconnect(key, owner=owner)


def _frame(stream: str, sequence: int = 1) -> SignalFrame:
    """Make a contiguous two-sample packet for an additional local producer."""
    return SignalFrameFactory(
        stream_id=stream,
        source_id="device.aux",
        source_kind="test.eeg",
        channels=[SignalChannel("C4", "eeg.potential", "uV")],
        sample_rate_hz=256,
        epoch_id="capture",
        simulated=True,
        uncertainty_ns=0,
    ).build([[23.0, 24.0]], ticks=sequence * 7_812_500, sequence=sequence)


@pytest.mark.parametrize("stop", ["disconnect", "disconnect_physical", "forget_biometrics"])
def test_shutdown_releases_native_and_injected_streams(stop: str) -> None:
    """The live projector, EEG windows and EVS retire while decision receipts survive."""
    manager = DeviceOrchestrator(biometric_consent_checker=biometric_choice_given)
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(evs=EVSScorer(), bio=BiometricsAnalyzer())
    manager.set_coordinator(coordinator)
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events, owner="alice")
    coordinator.start()
    try:
        with device_choices(":memory:") as journal:
            record_biometric_choice(journal, "alice", granted=True)
            with _inlet(manager, "alice") as (key, source):
                source.push_chunk([[1.25], [2.25], [3.25], [4.25]])
                assert events.get(timeout=120)["device_id"] == key
                manager.ingest_frame(key, _frame("auxiliary"), owner="alice")
                assert coordinator.sensor_bus_summary()["active_stream_count"] == 2
                assert len(coordinator.evs_streams()) == coordinator.eeg_ring_stream_count == 2
                with pytest.raises(KeyError):
                    manager.disconnect(key, owner="bob")
                assert manager.disconnect_physical("bob") == 0
                assert coordinator.sensor_bus_summary()["active_stream_count"] == 2
                if stop == "disconnect":
                    manager.disconnect(key, owner="alice")
                elif stop == "disconnect_physical":
                    assert manager.disconnect_physical("alice") == 1
                else:
                    record_biometric_choice(journal, "alice", granted=False)
                    with pytest.raises(BiometricChoiceRequiredError):
                        manager.ingest_frame(key, _frame("revoked"), owner="alice")
                    assert manager.forget_biometrics("alice") == 1
                assert manager.physical_count("alice") == 0
                assert manager.latest_data(owner="alice") is None
                assert not manager.lost_devices()
                assert coordinator.sensor_bus_summary()["streams"] == {}
                assert coordinator.eeg_ring_stream_count == 0
                assert not coordinator.evs_streams()
                assert len(coordinator.trust_receipts()) >= 2
    finally:
        manager.remove_listener(events)
        coordinator.stop()


def test_only_the_last_connection_retires_a_shared_stream() -> None:
    """An account close leaves shared and unrelated sources in the other connection."""
    coordinator = ClosedLoopCoordinator()
    manager = DeviceOrchestrator()
    manager.set_coordinator(coordinator)
    with _inlet(manager, "alice") as (first, _), _inlet(manager, "bob") as (second, _):
        manager.ingest_frame(first, _frame("alice"), owner="alice")
        manager.ingest_frame(first, _frame("shared"), owner="alice")
        manager.ingest_frame(second, _frame("shared", 2), owner="bob")
        manager.ingest_frame(second, _frame("bob"), owner="bob")
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 3
        assert manager.forget_biometrics("alice") == 1
        assert set(coordinator.sensor_bus_summary()["streams"]) == {"shared", "bob"}
        assert manager.latest_data(owner="bob") is not None
        manager.disconnect(second, owner="bob")
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0


def test_replacing_the_coordinator_releases_its_projections() -> None:
    """Attaching the same destination is harmless and a change cannot strand samples."""
    manager = DeviceOrchestrator()
    previous, current = ClosedLoopCoordinator(), ClosedLoopCoordinator()
    manager.set_coordinator(previous)
    with _inlet(manager, "alice") as (key, _):
        manager.ingest_frame(key, _frame("auxiliary"), owner="alice")
        manager.set_coordinator(previous)
        assert previous.sensor_bus_summary()["active_stream_count"] == 1
        manager.set_coordinator(current)
        assert previous.sensor_bus_summary()["active_stream_count"] == 0
        manager.ingest_frame(key, _frame("auxiliary", 2), owner="alice")
        assert current.sensor_bus_summary()["active_stream_count"] == 1
        manager.set_coordinator(None)
        assert current.sensor_bus_summary()["active_stream_count"] == 0


@pytest.mark.parametrize("same_thread", [False, True], ids=["concurrent", "callback"])
def test_detach_during_projection_cannot_reopen_the_stream(same_thread: bool) -> None:
    """Interrupt real coordinator entry before it has updated the projection."""
    manager = DeviceOrchestrator()
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events)
    entered, resume = Event(), Event()

    def pause(_code: CodeType) -> None:
        """Wait for removal from the connection registry before finishing ingestion."""
        entered.set()
        if same_thread:
            manager.disconnect(key, owner="alice")
        else:
            assert resume.wait(120)

    with (
        _inlet(manager, "alice") as (key, _),
        ThreadPoolExecutor(max_workers=2) as workers,
        at_entry(pause, ClosedLoopCoordinator.ingest_sensor_frame.__code__, include_workers=True),
    ):
        delivery = workers.submit(manager.ingest_frame, key, _frame("auxiliary"), owner="alice")
        try:
            assert entered.wait(120)
            if not same_thread:
                shutdown = workers.submit(manager.forget_biometrics, "alice")
                deadline = time.monotonic() + 120
                while manager.owner_of(key) is not None:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
        finally:
            resume.set()
        delivery.result(timeout=120)
        if not same_thread:
            assert shutdown.result(timeout=120) == 1
        assert manager.latest_data() is None
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0
        assert events.empty()
    manager.remove_listener(events)


def test_a_held_frame_does_not_own_another_connections_projection() -> None:
    """A refusal on the same stream must not extend the first account's contribution."""
    manager = DeviceOrchestrator()
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    with _inlet(manager, "alice") as (first, _), _inlet(manager, "bob") as (second, _):
        manager.ingest_frame(first, _frame("live"), owner="alice")
        refused = _frame("live", 2)
        refused.quality.append(QualityAnnotation(code="lead_off", severity=QualitySeverity.INVALID))
        manager.ingest_frame(second, refused, owner="bob")
        assert coordinator.trust_receipts()[-1]["admission"] == "hold"
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 1
        manager.disconnect(first, owner="alice")
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0


def test_detach_ignores_a_stream_seen_only_in_refusals() -> None:
    """Do not retain rejected names or unplug a later independent producer of that name."""
    manager = DeviceOrchestrator()
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    with _inlet(manager, "alice") as (key, _):
        refused = _frame("held")
        refused.quality.append(QualityAnnotation(code="lead_off", severity=QualitySeverity.INVALID))
        manager.ingest_frame(key, refused, owner="alice")
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0
        assert coordinator.ingest_sensor_frame(_frame("held", 2))["admitted"]
        manager.disconnect(key, owner="alice")
        assert set(coordinator.sensor_bus_summary()["streams"]) == {"held"}


def test_detach_skips_a_packet_queued_behind_the_last_projection() -> None:
    """A pending second frame must not reach the coordinator after withdrawal."""
    manager = DeviceOrchestrator()
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    entered, resume = Event(), Event()

    def pause(_code: CodeType) -> None:
        """Keep the first native projection in flight until both frames are detached."""
        entered.set()
        assert resume.wait(120)

    with (
        _inlet(manager, "alice") as (key, _),
        ThreadPoolExecutor(max_workers=3) as workers,
        at_entry(pause, ClosedLoopCoordinator.ingest_sensor_frame.__code__, include_workers=True),
    ):
        first = workers.submit(manager.ingest_frame, key, _frame("queued"), owner="alice")
        try:
            assert entered.wait(120)
            second = workers.submit(manager.ingest_frame, key, _frame("queued", 2), owner="alice")
            deadline = time.monotonic() + 120
            while True:
                packet = manager.latest_data(owner="alice")
                if packet is not None and packet["frame"]["time"]["sequence"] == 2:
                    break
                assert time.monotonic() < deadline
                time.sleep(0.01)
            shutdown = workers.submit(manager.forget_biometrics, "alice")
            deadline = time.monotonic() + 120
            while manager.owner_of(key) is not None:
                assert time.monotonic() < deadline
                time.sleep(0.01)
        finally:
            resume.set()
        first.result(timeout=120)
        second.result(timeout=120)
        assert shutdown.result(timeout=120) == 1
        assert len(coordinator.trust_receipts()) == 1
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0


def test_a_new_producer_survives_an_unplug_already_in_progress() -> None:
    """A new claimant for the same ID waits while unrelated streams continue."""
    manager = DeviceOrchestrator()
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    entered, resume = Event(), Event()

    def pause(_code: CodeType) -> None:
        """Hold the first unplug while another device begins publishing."""
        entered.set()
        assert resume.wait(120)

    with (
        _inlet(manager, "alice") as (first, outlet),
        _inlet(manager, "bob") as (second, _),
        ThreadPoolExecutor(max_workers=2) as workers,
        at_entry(pause, ClosedLoopCoordinator.unplug_sensor_stream.__code__, include_workers=True),
    ):
        name = f"lsl:{outlet.get_info().name()}"
        manager.ingest_frame(first, _frame(name), owner="alice")
        shutdown = workers.submit(manager.disconnect, first, owner="alice")
        try:
            assert entered.wait(120)
            new = workers.submit(manager.ingest_frame, second, _frame(name, 2), owner="bob")
            deadline = time.monotonic() + 120
            while manager.latest_data(owner="bob") is None:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            manager.ingest_frame(second, _frame("other"), owner="bob")
            assert not new.done()
            assert set(coordinator.sensor_bus_summary()["streams"]) == {name, "other"}
        finally:
            resume.set()
        shutdown.result(timeout=120)
        new.result(timeout=120)
        assert set(coordinator.sensor_bus_summary()["streams"]) == {name, "other"}
        manager.disconnect(second, owner="bob")
        assert coordinator.sensor_bus_summary()["active_stream_count"] == 0
