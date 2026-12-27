# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL stimulus and metrics publication
"""Read stimulus and metric samples back through both native LSL inlets."""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast
from uuid import uuid4

import pylsl
import pytest

from fluctara.devices.neuro.lsl_adapter import (
    METRICS_OUTLET_CHANNELS,
    STIMULUS_OUTLET_CHANNELS,
    LslStimulusOutlet,
)


@contextmanager
def _subscribe(name: str) -> Iterator[pylsl.StreamInlet]:
    """Resolve the unique stream and close the inlet even after a failed assertion."""
    streams = pylsl.resolve_byprop("name", name, timeout=120)
    assert len(streams) == 1
    inlet = pylsl.StreamInlet(streams[0], recover=False)
    try:
        inlet.open_stream(timeout=120)
        yield inlet
    finally:
        inlet.close_stream()


@pytest.fixture
def publisher() -> Iterator[tuple[LslStimulusOutlet, pylsl.StreamInlet, pylsl.StreamInlet]]:
    """Subscribe to both uniquely named streams before the first publication."""
    suffix = uuid4().hex
    stim_name = f"FluctaraStimulus-{suffix}"
    met_name = f"FluctaraMetrics-{suffix}"
    with LslStimulusOutlet(stimulus_name=stim_name, metrics_name=met_name) as pub:
        assert pub.is_open
        assert pub.stimulus_stream_name == stim_name
        assert pub.metrics_stream_name == met_name
        with _subscribe(stim_name) as stimulus, _subscribe(met_name) as metrics:
            pub.open()
            yield pub, stimulus, metrics
    assert not pub.is_open


def _check_descriptor(inlet: pylsl.StreamInlet, channels: tuple[tuple[str, str], ...]) -> None:
    """Verify the complete channel order and the absence of raw identity fields."""
    info = inlet.info(timeout=120)
    assert info.channel_count() == len(channels)
    assert info.channel_format() == pylsl.cf_float32
    item = info.desc().child("channels").child("channel")
    for label, unit in channels:
        assert item.child_value("label") == label
        assert item.child_value("unit") == unit
        item = item.next_sibling("channel")
    assert item.empty()
    xml = info.as_xml().lower()
    for field in ("email", "user_id", "subject_name"):
        assert field not in xml


def test_published_channels_and_synchronised_samples(
    publisher: tuple[LslStimulusOutlet, pylsl.StreamInlet, pylsl.StreamInlet],
) -> None:
    """Both subscribers receive the same timestamp and the advertised channel order."""
    pub, stimulus, metrics = publisher
    _check_descriptor(stimulus, STIMULUS_OUTLET_CHANNELS)
    _check_descriptor(metrics, METRICS_OUTLET_CHANNELS)
    emitted = pub.push_snapshot(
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
    signal, stim_ts = stimulus.pull_sample(timeout=120)
    values, met_ts = metrics.pull_sample(timeout=120)
    assert signal == pytest.approx([216.0, 6.5, 0.75, 1.25, 42.0], rel=1e-5)
    assert values == pytest.approx([0.82, 2.0, 0.91, 0.0], rel=1e-5)
    assert stim_ts == met_ts == emitted


def test_separate_publications_keep_defaults_and_explicit_time(
    publisher: tuple[LslStimulusOutlet, pylsl.StreamInlet, pylsl.StreamInlet],
) -> None:
    """Exercise both clock sources for each independent stream."""
    pub, stimulus, metrics = publisher
    for stamp in (None, pylsl.local_clock() + 0.25):
        ts_s = pub.push_stimulus(carrier_hz=180.0, beat_hz=10.0, am_envelope=0.5, timestamp=stamp)
        ts_m = pub.push_metrics(order_parameter_r=0.65, trust_gate_state=1, timestamp=stamp)
        assert math.isfinite(ts_s) and math.isfinite(ts_m)
        signal, signal_ts = stimulus.pull_sample(timeout=120)
        values, values_ts = metrics.pull_sample(timeout=120)
        assert signal == pytest.approx([180.0, 10.0, 0.5, 0.0, 0.0], rel=1e-5)
        assert values == pytest.approx([0.65, 1.0, 0.0, 0.0], rel=1e-5)
        assert signal_ts == ts_s
        assert values_ts == ts_m
        if stamp is not None:
            assert ts_s == ts_m == stamp


def test_invalid_metrics_leave_no_unpaired_stimulus(
    publisher: tuple[LslStimulusOutlet, pylsl.StreamInlet, pylsl.StreamInlet],
) -> None:
    """The first visible stimulus must belong to the first complete valid pair."""
    pub, stimulus, metrics = publisher
    with pytest.raises(ValueError, match="coherence"):
        pub.push_snapshot(
            carrier_hz=216.0,
            beat_hz=6.5,
            am_envelope=0.75,
            order_parameter_r=0.7,
            trust_gate_state=1,
            marker_code=7.0,
            coherence=float("nan"),
        )
    stamp = pub.push_snapshot(
        carrier_hz=200.0,
        beat_hz=4.0,
        am_envelope=0.5,
        order_parameter_r=0.5,
        trust_gate_state=2,
        marker_code=8.0,
    )
    signal, signal_ts = stimulus.pull_sample(timeout=120)
    values, values_ts = metrics.pull_sample(timeout=120)
    assert signal == [200.0, 4.0, 0.5, 0.0, 8.0]
    assert values == [0.5, 2.0, 0.0, 0.0]
    assert signal_ts == values_ts == stamp


def test_outlet_rejects_values_outside_the_declared_sample_format() -> None:
    """Reject flags, non-finite values and numbers that would overflow a float32 sample."""
    with LslStimulusOutlet() as pub:
        with pytest.raises(ValueError, match="carrier_hz"):
            pub.push_stimulus(carrier_hz=float("nan"), beat_hz=5.0, am_envelope=0.5)
        with pytest.raises(ValueError, match="order_parameter_r"):
            pub.push_metrics(order_parameter_r=cast(float, True), trust_gate_state=1)
        with pytest.raises(ValueError, match="trust_gate_state"):
            pub.push_metrics(order_parameter_r=0.3, trust_gate_state=True)
        with pytest.raises(ValueError, match="route_refusal_code"):
            pub.push_metrics(order_parameter_r=0.3, trust_gate_state=2, route_refusal_code=False)
        with pytest.raises(ValueError, match="coherence"):
            pub.push_metrics(order_parameter_r=0.3, trust_gate_state=2, coherence=1e308)
        with pytest.raises(ValueError, match="route_refusal_code"):
            pub.push_metrics(order_parameter_r=0.3, trust_gate_state=2, route_refusal_code=10**400)
        with pytest.raises(ValueError, match="timestamp"):
            pub.push_metrics(order_parameter_r=0.3, trust_gate_state=2, timestamp=float("inf"))


def test_closed_outlet_refuses_every_publication() -> None:
    """Release both handles on exit and refuse any later send."""
    with LslStimulusOutlet() as pub:
        assert pub.is_open
    assert not pub.is_open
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
