# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-stream EVS scoring in the closed-loop coordinator and the session
"""Concurrent EEG streams never share one EVS window.

The coordinator keeps feeding the scorer it was handed for the first EEG stream of a session,
so one headset is scored as before. Every other stream gets its own scorer, built with the
handed scorer's settings at that stream's rate. A session scores only its first EEG stream.
All engines are real; frames come from :class:`SignalFrameFactory`.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator, eeg_stream_key
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.evs.scorer import EVSScorer
from fluctara.sessions.models import StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from tests.closedloop_clock_support import PacedClock

THETA_HZ = 7.0
ALPHA_HZ = 9.5


def _sine(hz: float, rate: float, n: int, start: int = 0) -> list[float]:
    """Return ``n`` samples of a 20 uV sine at ``hz`` sampled at ``rate``."""
    return [20.0 * math.sin(2.0 * math.pi * hz * (start + i) / rate) for i in range(n)]


def _factory(stream_id: str, rate: float) -> SignalFrameFactory:
    """Build a canonical live single-channel EEG frame factory for ``stream_id``."""
    return SignalFrameFactory(
        stream_id=stream_id,
        source_id=stream_id,
        source_kind="brainflow.eeg",
        channels=[SignalChannel("eeg.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=rate,
        epoch_id=f"epoch-{stream_id}",
        simulated=False,
    )


def _running(evs: Any) -> ClosedLoopCoordinator:
    """A running coordinator with real biometrics, zero-cooldown rules and ``evs`` attached."""
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    loop = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
    loop.start()
    coordinator.configure(evs=evs, bio=BiometricsAnalyzer(), loop_engine=loop)
    coordinator.start()
    return coordinator


def _send(
    coordinator: ClosedLoopCoordinator,
    factory: SignalFrameFactory,
    hz: float,
    rate: float,
    k: int,
    n: int = 25,
) -> dict[str, Any] | None:
    """Send packet ``k`` of ``n`` samples of a sine at ``hz`` through the frame path."""
    frame = factory.build([_sine(hz, rate, n, n * k)], ticks=time.monotonic_ns(), sequence=k + 1)
    return coordinator.on_data(frame)


def _by_stream(coordinator: ClosedLoopCoordinator) -> dict[str, dict[str, Any]]:
    return {entry["stream"]: entry for entry in coordinator.evs_streams()}


def test_a_second_stream_never_feeds_the_attached_scorer() -> None:
    """Interleaved streams: the first feeds the attached scorer, the second its own scorer."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        fa, fb = _factory("eeg:a", 256.0), _factory("eeg:b", 256.0)
        for k in range(10):
            _send(coordinator, fa, THETA_HZ, 256.0, k)
            _send(coordinator, fb, ALPHA_HZ, 256.0, k)
        streams = _by_stream(coordinator)
        assert attached.samples_added == 250, "only stream a reached the attached scorer"
        primary = streams["stream:eeg:a"]
        assert (primary["role"], primary["sample_rate"], primary["samples_added"]) == (
            "primary",
            256.0,
            250,
        )
        assert streams["stream:eeg:b"]["role"] == "secondary"
        assert streams["stream:eeg:b"]["samples_added"] == 250
        assert coordinator.status()["evs_streams"] == 2
        assert coordinator.status()["evs_primary_retired"] is False
    finally:
        coordinator.stop()


def test_one_stream_is_scored_by_the_attached_scorer_as_before() -> None:
    """A single headset feeds the attached scorer every sample, and no other scorer exists."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        fa = _factory("eeg:solo", 256.0)
        for k in range(12):
            _send(coordinator, fa, THETA_HZ, 256.0, k)
        assert attached.samples_added == 300
        assert [entry["role"] for entry in coordinator.evs_streams()] == ["primary"]
    finally:
        coordinator.stop()


def test_each_secondary_stream_is_scored_at_its_own_rate_with_the_attached_settings() -> None:
    """A 500 Hz second stream gets a 500 Hz scorer with the attached scorer's window settings."""
    attached = EVSScorer(
        sample_rate=256.0, window_seconds=2.0, update_interval_ms=250, artifact_threshold_uv=90.0
    )
    coordinator = _running(attached)
    try:
        fa, fb = _factory("eeg:256", 256.0), _factory("eeg:500", 500.0)
        for k in range(4):
            _send(coordinator, fa, THETA_HZ, 256.0, k)
            _send(coordinator, fb, ALPHA_HZ, 500.0, k, n=50)
        streams = _by_stream(coordinator)
        assert streams["stream:eeg:500"]["sample_rate"] == 500.0
        assert streams["stream:eeg:500"]["samples_added"] == 200
        assert attached.sample_rate == 256.0
        assert attached.samples_added == 100
    finally:
        coordinator.stop()


def test_every_scorer_follows_the_played_frequency() -> None:
    """After the focus rule moves the beat, the attached and secondary scorers share the target."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        # Two theta headsets: their pooled focus is low, so the focus rule moves the beat.
        fa, fb = _factory("eeg:theta", 256.0), _factory("eeg:theta-2", 256.0)
        moved = False
        for k in range(15):
            event_a = _send(coordinator, fa, THETA_HZ, 256.0, k)
            event_b = _send(coordinator, fb, THETA_HZ, 256.0, k)
            moved = moved or any(e and e.get("action") for e in (event_a, event_b))
        target = coordinator.status()["target_frequency"]
        assert moved and target != 10.0, "the focus rule moved the played beat"
        secondary = _by_stream(coordinator)["stream:eeg:theta-2"]
        assert secondary["target_hz"] == pytest.approx(target)
        assert attached.target_hz == pytest.approx(target)
    finally:
        coordinator.stop()


def test_unplugging_drops_a_secondary_scorer_and_retires_the_primary() -> None:
    """An unplugged secondary loses its scorer; an unplugged primary stops feeding the attached."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        fa, fb, fc = (_factory(s, 256.0) for s in ("eeg:a", "eeg:b", "eeg:c"))
        for k in range(2):
            _send(coordinator, fa, THETA_HZ, 256.0, k)
            _send(coordinator, fb, ALPHA_HZ, 256.0, k)
        coordinator.unplug_sensor_stream("eeg:b")
        assert "stream:eeg:b" not in _by_stream(coordinator)

        coordinator.unplug_sensor_stream("eeg:a")
        fed = attached.samples_added
        for k in range(2):
            _send(coordinator, fc, ALPHA_HZ, 256.0, k)
        assert attached.samples_added == fed, "a later stream never joins the departed window"
        assert _by_stream(coordinator)["stream:eeg:c"]["role"] == "secondary"
        assert coordinator.status()["evs_primary_retired"] is True
    finally:
        coordinator.stop()


def test_a_new_session_and_a_cross_worker_erasure_clear_every_stream_scorer() -> None:
    """``start()`` and an erasure seen through the state mirror drop every secondary scorer."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    mirror = ClosedLoopStateMirror(":memory:")
    try:
        fa, fb = _factory("eeg:a", 256.0), _factory("eeg:b", 256.0)
        _send(coordinator, fa, THETA_HZ, 256.0, 0)
        _send(coordinator, fb, ALPHA_HZ, 256.0, 0)
        coordinator.start()
        assert coordinator.evs_streams() == []
        assert coordinator.status()["evs_primary_retired"] is False

        coordinator.stop()
        coordinator.attach_state_mirror(mirror, "account-evs")
        assert coordinator.status()["has_evs"] is False
        coordinator.configure(evs=EVSScorer(sample_rate=256.0), bio=BiometricsAnalyzer())
        coordinator.start()
        _send(coordinator, fa, THETA_HZ, 256.0, 1)
        _send(coordinator, fb, ALPHA_HZ, 256.0, 1)
        assert len(coordinator.evs_streams()) == 2
        assert mirror.delete("account-evs")
        _send(coordinator, fa, THETA_HZ, 256.0, 2)
        assert coordinator.evs_streams() == []
    finally:
        coordinator.stop(sync_mirror=False)


def test_secondary_scorers_beyond_the_limit_evict_the_least_recent() -> None:
    """At most ``MAX_EEG_RING_STREAMS`` secondary scorers are kept; the oldest goes first."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        _send(coordinator, _factory("eeg:primary", 256.0), THETA_HZ, 256.0, 0)
        limit = ClosedLoopCoordinator.MAX_EEG_RING_STREAMS
        for i in range(limit + 1):
            _send(coordinator, _factory(f"eeg:s{i}", 256.0), ALPHA_HZ, 256.0, 0)
        streams = _by_stream(coordinator)
        secondaries = [name for name, e in streams.items() if e["role"] == "secondary"]
        assert len(secondaries) == limit
        assert "stream:eeg:s0" not in streams
        assert f"stream:eeg:s{limit}" in streams
        assert streams["stream:eeg:primary"]["role"] == "primary"
    finally:
        coordinator.stop()


def test_a_primary_that_changes_rate_moves_to_its_own_scorer() -> None:
    """A fed attached scorer is never retuned: the stream continues on a scorer at the new rate."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        _send(coordinator, _factory("eeg:a", 256.0), THETA_HZ, 256.0, 0)
        assert attached.samples_added == 25
        _send(coordinator, _factory("eeg:a", 500.0), THETA_HZ, 500.0, 1, n=50)
        assert attached.samples_added == 25
        assert attached.sample_rate == 256.0
        entry = _by_stream(coordinator)["stream:eeg:a"]
        assert (entry["role"], entry["sample_rate"], entry["samples_added"]) == (
            "secondary",
            500.0,
            50,
        )
        assert coordinator.status()["evs_primary_retired"] is True
    finally:
        coordinator.stop()


def test_an_empty_attached_scorer_is_retuned_to_the_first_streams_rate() -> None:
    """Before any sample, the attached scorer is rebuilt at the first stream's declared rate."""
    attached = EVSScorer(sample_rate=256.0)
    coordinator = _running(attached)
    try:
        _send(coordinator, _factory("eeg:a", 500.0), THETA_HZ, 500.0, 0, n=50)
        assert attached.sample_rate == 500.0
        assert attached.samples_added == 50
        assert _by_stream(coordinator)["stream:eeg:a"]["role"] == "primary"
    finally:
        coordinator.stop()


class _PlainScorer:
    """An attached scorer that cannot build siblings: only the primary stream is scored."""

    def __init__(self) -> None:
        self.sample_rate = 256.0
        self.samples_added = 0
        self.target_hz: float | None = None

    def add_sample(self, voltage: float) -> None:
        del voltage
        self.samples_added += 1

    def set_target(self, hz: float) -> None:
        self.target_hz = hz


def test_an_attached_scorer_without_siblings_scores_only_the_primary_stream() -> None:
    """Without ``sibling`` the other streams are not scored rather than mixed in."""
    attached = _PlainScorer()
    coordinator = _running(attached)
    try:
        fa, fb = _factory("eeg:a", 256.0), _factory("eeg:b", 256.0)
        for k in range(3):
            _send(coordinator, fa, THETA_HZ, 256.0, k)
            _send(coordinator, fb, ALPHA_HZ, 256.0, k)
        assert attached.samples_added == 75
        assert [entry["stream"] for entry in coordinator.evs_streams()] == ["stream:eeg:a"]
        coordinator.start()
        _send(coordinator, fb, THETA_HZ, 256.0, 3)
        assert attached.samples_added == 75
        assert coordinator.status()["has_evs"] is False
    finally:
        coordinator.stop()


def test_the_stream_key_is_public_for_the_session() -> None:
    """The session locks its EVS with the same stream identity the coordinator uses."""
    assert eeg_stream_key({"frame": {"stream_id": "s1"}}) == ("stream", "s1")
    assert eeg_stream_key({"device_id": "d1"}) == ("device", "d1")
    assert eeg_stream_key({}) is None


def test_a_sibling_scorer_copies_settings_and_target_but_not_samples_or_baseline() -> None:
    """``EVSScorer.sibling`` builds an independent scorer at another rate."""
    parent = EVSScorer(
        sample_rate=256.0, window_seconds=3.0, update_interval_ms=400, artifact_threshold_uv=120.0
    )
    parent.set_target(10.0)
    parent.start_baseline()
    for voltage in _sine(10.0, 256.0, 512):
        parent.add_baseline_sample(voltage)
    parent.finalize_baseline()
    for voltage in _sine(10.0, 256.0, 64):
        parent.add_sample(voltage)

    child = parent.sibling(500.0)
    assert child is not parent
    assert child.sample_rate == 500.0
    assert (child.window_seconds, child.update_interval_ms, child.artifact_threshold_uv) == (
        3.0,
        400,
        120.0,
    )
    assert child.target_hz == 10.0
    assert child.samples_added == 0
    assert child.has_baseline is False
    fed = parent.samples_added
    child.add_sample(1.0)
    assert parent.samples_added == fed
    assert child.samples_added == 1


def test_a_sibling_of_a_scorer_without_a_target_has_no_target() -> None:
    """A stream added before any target is chosen gets a scorer that has none either."""
    parent = EVSScorer(sample_rate=256.0)
    assert parent.target_hz is None

    child = parent.sibling(500.0)
    assert child.sample_rate == 500.0
    assert child.target_hz is None
    parent.set_target(10.0)
    assert child.target_hz is None


def _session() -> tuple[SessionOrchestrator, EVSScorer]:
    evs = EVSScorer()
    orchestrator = SessionOrchestrator()
    orchestrator.configure(evs=evs, bio=BiometricsAnalyzer(), coordinator=ClosedLoopCoordinator())
    orchestrator.start(
        StartSessionRequest(baseline_duration_s=10, target_duration_s=60, cooldown_s=1)
    )
    return orchestrator, evs


def _reading(stream_id: str | None, hz: float, start: int, n: int = 25) -> dict[str, Any]:
    reading: dict[str, Any] = {"eeg_channels": [_sine(hz, 256.0, n, start)], "sample_rate": 256.0}
    if stream_id is not None:
        reading["stream_id"] = stream_id
    return reading


def test_a_session_scores_only_its_first_eeg_stream() -> None:
    """A second headset's readings are not scored by the session's EVS and are counted."""
    orchestrator, evs = _session()
    try:
        for k in range(4):
            orchestrator.tick(_reading("eeg:a", THETA_HZ, 25 * k))
            telemetry = orchestrator.tick(_reading("eeg:b", ALPHA_HZ, 25 * k))
        status = orchestrator.status()
        assert evs.samples_added == 100, "only stream a reached the session's scorer"
        assert status["evs_stream_mismatch"] == 4
        assert telemetry is not None and telemetry["evs_stream_mismatch"] == 4
    finally:
        orchestrator.abort()


def test_a_session_without_stream_ids_is_scored_as_before() -> None:
    """Readings that name no stream are one stream, as they always were."""
    orchestrator, evs = _session()
    try:
        for k in range(4):
            orchestrator.tick(_reading(None, THETA_HZ, 25 * k))
        assert evs.samples_added == 100
        assert orchestrator.status()["evs_stream_mismatch"] == 0
    finally:
        orchestrator.abort()
