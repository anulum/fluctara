# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop EVS pooling
"""Check the score delivered with a real adaptation against separately scored EEG streams."""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.evs.scorer import EVSScorer


def headset(name: str, rate: int, channels: int) -> SignalFrameFactory:
    """Label each simulated electrode in the canonical frame contract."""
    return SignalFrameFactory(
        stream_id=name,
        source_id=name,
        source_kind="synthetic.eeg",
        sample_rate_hz=rate,
        channels=[
            SignalChannel(f"eeg.channel.{i}", "eeg.potential", "uV") for i in range(channels)
        ],
        epoch_id=f"epoch-{name}",
        simulated=True,
    )


def tone(rate: int, hz: int, packet: int, phase: float = 0.0) -> list[float]:
    """Produce the next eighth-second of a continuous 20 microvolt tone."""
    size = rate // 8
    return [
        20.0 * math.sin(math.tau * sample * hz / rate + phase)
        for sample in range(packet * size, (packet + 1) * size)
    ]


@pytest.mark.parametrize("theta_start", [0, 8], ids=["both-scored", "late-headset"])
def test_adaptation_weights_only_available_scores_by_usable_channels(theta_start: int) -> None:
    """Pool one alpha and three theta channels, ignoring a flat fourth theta electrode."""
    alpha = headset("alpha", 256, 1)
    theta = headset("theta", 512, 4)
    alpha_reference = EVSScorer(sample_rate=256, window_seconds=2.0, update_interval_ms=250)
    theta_reference = EVSScorer(sample_rate=512, window_seconds=2.0, update_interval_ms=250)
    alpha_reference.set_target(10.0)
    theta_reference.set_target(10.0)
    coordinator = ClosedLoopCoordinator(base_frequency=10.0)
    coordinator.configure(
        bio=BiometricsAnalyzer(),
        evs=EVSScorer(sample_rate=256, window_seconds=2.0, update_interval_ms=250),
    )
    coordinator.start()
    try:
        # Keep the target fixed until the third tick so independent scorers
        # see exactly the same signals and frequency as the coordinator.
        for packet in range(23):
            samples = tone(256, 10, packet)
            alpha_reference.add_samples(samples)
            frame = alpha.build([samples], sequence=packet + 1, ticks=time.monotonic_ns())
            assert coordinator.ingest_sensor_frame(frame)["admitted"]
            if packet >= theta_start:
                channels = [tone(512, 6, packet, phase) for phase in range(3)]
                theta_reference.add_samples(channels[0])
                channels.append([0.0] * 64)
                frame = theta.build(
                    channels, sequence=packet - theta_start + 1, ticks=time.monotonic_ns()
                )
                assert coordinator.ingest_sensor_frame(frame)["admitted"]

        controller = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
        controller.start()
        coordinator.configure(loop_engine=controller)
        final = tone(256, 10, 23)
        alpha_reference.add_samples(final)
        event = coordinator.on_data(alpha.build([final], sequence=24, ticks=time.monotonic_ns()))
        assert event is not None and event["action"].startswith("adjust_frequency:")
        contributors = event["eeg_combination"]["contributors"]
        assert {
            item["stream"]: (item["rate_hz"], item["n_channels"], item["weight"])
            for item in contributors
        } == {"stream:alpha": (256, 1, 0.25), "stream:theta": (512, 3, 0.75)}

        primary = alpha_reference.latest_snapshot()
        secondary = theta_reference.latest_snapshot()
        assert primary is not None
        if theta_start == 0:
            assert secondary is not None
            assert primary["evs_score"] != pytest.approx(secondary["evs_score"])
            expected = (primary["evs_score"] + 3 * secondary["evs_score"]) / 4
        else:
            # At 1.875 s the second headset has band powers but no 2 s EVS score.
            assert secondary is None
            expected = primary["evs_score"]
        assert event["evs_score"] == pytest.approx(expected)
        assert coordinator.history(1)[0]["evs_score"] == pytest.approx(expected)
    finally:
        coordinator.stop()


def test_bad_rate_and_unidentified_packets_do_not_dilute_a_named_stream() -> None:
    """Reject an unusable rate and account separately for legacy unlabelled EEG."""
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(bio=BiometricsAnalyzer(), evs=EVSScorer())
    coordinator.start()
    try:
        invalid = {"stream_id": "bad", "sample_rate": 0, "eeg_channels": [tone(256, 10, 0)]}
        assert coordinator.on_data(invalid) is None
        assert coordinator.evs_streams() == []
        assert coordinator.eeg_ring_stream_count == 0

        coordinator.on_data({"eeg_channels": [tone(256, 10, 0)]})
        wave = [value for packet in range(8) for value in tone(256, 6, packet)]
        coordinator.on_data({"stream_id": "named", "sample_rate": 256, "eeg_channels": [wave]})
        estimate = coordinator.eeg_combination()
        assert estimate is not None
        assert estimate["excluded"] == [{"stream": "unlabelled", "reason": "stream_unidentified"}]
        (contributor,) = estimate["contributors"]
        assert contributor["stream"] == "stream:named" and contributor["weight"] == 1.0
        assert estimate["combined"]["theta"] > 0.99
        assert {entry["stream"]: entry["samples_added"] for entry in coordinator.evs_streams()} == {
            "unlabelled": 32,
            "stream:named": 256,
        }
    finally:
        coordinator.stop()


def test_unplugged_primary_does_not_contribute_to_the_next_tick() -> None:
    """A surviving headset must receive all the weight after the primary departs."""
    alpha = headset("alpha", 256, 1)
    theta = headset("theta", 512, 1)
    reference = EVSScorer(sample_rate=512, window_seconds=2.0, update_interval_ms=250)
    reference.set_target(10.0)
    primary = EVSScorer(sample_rate=256, window_seconds=2.0, update_interval_ms=250)
    coordinator = ClosedLoopCoordinator(base_frequency=10.0)
    coordinator.configure(evs=primary, bio=BiometricsAnalyzer())
    coordinator.start()
    try:
        for packet in range(24):
            if packet == 23:
                coordinator.unplug_sensor_stream("alpha")
                controller = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
                controller.start()
                coordinator.configure(loop_engine=controller)
            else:
                sample = alpha.build(
                    [tone(256, 10, packet)], sequence=packet + 1, ticks=time.monotonic_ns()
                )
                assert coordinator.ingest_sensor_frame(sample)["admitted"]
            samples = tone(512, 6, packet)
            reference.add_samples(samples)
            frame = theta.build([samples], sequence=packet + 1, ticks=time.monotonic_ns())
            event = coordinator.on_data(frame)
        assert event is not None
        (contributor,) = event["eeg_combination"]["contributors"]
        assert (contributor["stream"], contributor["weight"]) == ("stream:theta", 1.0)
        expected = reference.latest_snapshot()
        assert expected is not None
        assert event["evs_score"] == pytest.approx(expected["evs_score"])
        assert coordinator.history(1)[0]["evs_score"] == pytest.approx(expected["evs_score"])
    finally:
        coordinator.stop()


def test_restart_never_scores_a_window_spanning_two_headsets() -> None:
    """A partial window from the old primary cannot complete on a new session's first packet."""
    primary = EVSScorer(sample_rate=256, window_seconds=2.0, update_interval_ms=250)
    coordinator = ClosedLoopCoordinator(base_frequency=10.0)
    coordinator.configure(evs=primary)
    coordinator.start()
    try:
        old = headset("old", 256, 1)
        for packet in range(15):
            frame = old.build(
                [tone(256, 10, packet)], sequence=packet + 1, ticks=time.monotonic_ns()
            )
            assert coordinator.ingest_sensor_frame(frame)["admitted"]
        assert primary.samples_added == 480
        assert primary.latest_snapshot() is None
        coordinator.stop()
        coordinator.start()
        fresh = headset("fresh", 256, 1)
        for packet in range(16):
            assert primary.latest_snapshot() is None
            frame = fresh.build(
                [tone(256, 6, packet)], sequence=packet + 1, ticks=time.monotonic_ns()
            )
            assert coordinator.ingest_sensor_frame(frame)["admitted"]
        assert primary.samples_added == 512
        assert primary.latest_snapshot() is not None
    finally:
        coordinator.stop()


def test_newly_attached_calibration_survives_the_next_start() -> None:
    """A replacement scorer owns its baseline even after the previous primary was used."""
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(evs=EVSScorer())
    coordinator.start()
    try:
        coordinator.on_data(
            {"stream_id": "old", "sample_rate": 256, "eeg_channels": [tone(256, 10, 0)]}
        )
        coordinator.stop()
        replacement = EVSScorer(sample_rate=256, window_seconds=2.0)
        replacement.start_baseline()
        for packet in range(32):
            for sample in tone(256, 10, packet):
                replacement.add_baseline_sample(sample)
        replacement.finalize_baseline()
        assert replacement.has_baseline
        coordinator.configure(evs=replacement)
        coordinator.start()
        assert replacement.has_baseline
        assert replacement.target_hz == 10.0
    finally:
        coordinator.stop()


def test_inflight_packet_cannot_seed_a_restarted_scorer() -> None:
    """Resume a real packet after the session changes between cardiac and EEG processing."""
    entered = Event()
    resume = Event()

    class PausingAnalyzer(BiometricsAnalyzer):
        """Pause after ingesting the cardiac interval to make the restart deterministic."""

        def add_rr_interval(self, rr_ms: float) -> None:
            """Finish the native operation before allowing the session to change."""
            super().add_rr_interval(rr_ms)
            entered.set()
            assert resume.wait(timeout=120)

    coordinator = ClosedLoopCoordinator()
    scorer = EVSScorer()
    coordinator.configure(evs=scorer, bio=PausingAnalyzer())
    coordinator.start()
    try:
        with ThreadPoolExecutor(max_workers=1) as worker:
            flight = worker.submit(
                coordinator.on_data,
                {
                    "stream_id": "old",
                    "sample_rate": 256,
                    "hr_rr_ms": 800.0,
                    "eeg_channels": [tone(256, 10, 0)],
                },
            )
            try:
                assert entered.wait(timeout=120)
                coordinator.stop()
                coordinator.start()
            finally:
                resume.set()
            assert flight.result(timeout=120) is None
        assert scorer.samples_added == 0
        assert coordinator.evs_streams() == []
        assert coordinator.eeg_ring_stream_count == 0
    finally:
        coordinator.stop()
