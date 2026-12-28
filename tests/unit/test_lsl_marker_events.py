# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL marker fields and timing
"""Exercise the public marker conversion without a transport."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fluctara.contracts.frames import MAX_EVENT_FIELDS, MAX_VECTOR_VALUES, TimeOrigin, TimeRole
from fluctara.devices.neuro.lsl_clock import LslInletClock
from fluctara.devices.neuro.lsl_marker_events import LslMarkerEventFactory, LslMarkerSampleError
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_xml import (
    LSL_XML_FALLBACK_QUALITY_CODE,
    LslStreamMetadata,
    parse_lsl_stream_metadata,
)


@pytest.mark.parametrize("interval", [0.0, -1.0, float("inf"), float("nan")])
def test_correction_interval_must_be_positive_and_finite(interval: float) -> None:
    """Reject invalid refresh periods before resolving a stream."""
    with pytest.raises(ValueError, match="time_correction_interval_s"):
        LslMarkersAdapter(time_correction_interval_s=interval)


@pytest.mark.parametrize(
    ("sample", "kind", "value"),
    [
        ("stim_1", "text", "stim_1"),
        ("", "text", "empty"),
        (True, "boolean", True),
        (42, "integer", 42),
        (3.5, "number", 3.5),
    ],
)
def test_scalar_marker_retains_its_type(sample: object, kind: str, value: object) -> None:
    """Keep booleans distinct from integers and represent empty text explicitly."""
    event = LslMarkersAdapter().build_marker_event([sample], None)
    assert event.fields["marker"].kind == kind
    assert event.fields["marker"].value == value
    assert type(event.fields["marker"].value) is type(value)


def test_vector_and_mixed_fields_retain_channel_order() -> None:
    """A numeric vector stays numeric, while heterogeneous markers preserve each field."""
    adapter = LslMarkersAdapter()
    vector = adapter.build_marker_event([1, 2.5], None)
    assert vector.fields["values"].kind == "number_vector"
    assert vector.fields["values"].value == [1.0, 2.5]
    mixed = adapter.build_marker_event(["a", 2], None)
    assert list(mixed.fields) == ["ch0", "ch1"]
    assert mixed.fields["ch0"].value == "a"
    assert mixed.fields["ch1"].value == "2"
    assert vector.time.sequence == 1
    assert mixed.time.sequence == 2


@pytest.mark.parametrize("sample", [[float("nan")], [1.0, float("inf")]])
def test_non_finite_markers_are_refused(sample: list[float]) -> None:
    """Reject both a non-finite scalar and a vector containing one invalid number."""
    adapter = LslMarkersAdapter()
    with pytest.raises(ValueError, match="non-finite"):
        adapter.build_marker_event(sample, None)
    assert adapter.build_marker_event(["next"], None).time.sequence == 1
    assert adapter.events_received == adapter.events_rejected == 0


@pytest.mark.parametrize("stamp", [None, 100.0, float("nan")])
def test_event_without_clock_evidence_preserves_its_arrival(stamp: float | None) -> None:
    """An unverified remote timestamp must not acquire source authority."""
    event = LslMarkersAdapter().build_marker_event(["cue"], stamp, arrival_mono_ns=5_000)
    assert event.time.role is TimeRole.HOST_RECEIVE
    assert event.time.origin is TimeOrigin.HOST_OBSERVED
    assert event.time.ticks == 5_000
    assert [q.code for q in event.quality] == ["lsl_source_clock_unverified"]
    assert "source_timestamp_ns" not in event.model_dump()


@pytest.mark.parametrize("rate", [-5.0, float("nan"), float("inf")])
def test_bad_marker_rate_is_rejected_before_starting_an_epoch(rate: float) -> None:
    """A saved header must satisfy the same rate check as a live source."""
    source = LslStreamMetadata("Experiment", "Markers", "experiment", rate, 1)
    with pytest.raises(RuntimeError, match="invalid nominal_srate"):
        LslMarkerEventFactory(source, epoch_id="session-1")


def test_marker_clock_step_and_unsafe_header_retain_their_evidence() -> None:
    """Combine two measured offsets with XML fallback and preserve the host time."""
    metadata = parse_lsl_stream_metadata(
        "<!DOCTYPE bad><info/>",
        fallback_name="Experiment",
        fallback_type="Markers",
        fallback_source_id="marker-1",
        nominal_srate=0.0,
        channel_count=1,
    )
    assert metadata.metadata_warning
    factory = LslMarkerEventFactory(metadata, epoch_id="session-1")
    clock = LslInletClock()
    clock.observe(0.005, 100.0, before_ns=1_000_000_000, after_ns=1_000_000_000)
    clock.observe(0.007, 100.01, before_ns=1_009_999_976, after_ns=1_010_000_024)
    with pytest.raises(LslMarkerSampleError, match="empty"):
        factory.build([], 100.0, arrival_mono_ns=1_010_000_000, clock_state=clock.snapshot)
    event = factory.build(["go"], 100.01, arrival_mono_ns=1_020_000_000, clock_state=clock.snapshot)
    assert event.frame_id == "session-1:1"
    assert event.stream_id == "lsl.markers:Experiment"
    assert event.fields["marker"].value == "go"
    assert event.source.source_id == "marker-1"
    assert event.source.model == "Experiment"
    assert event.time.sequence == 1
    assert event.time.role is TimeRole.EXPERIMENT_CORRECTED
    assert event.time.origin is TimeOrigin.CORRECTED_ESTIMATE
    assert event.time.ticks == 1_017_000_000
    assert event.time.uncertainty_ns == 3_000_024
    fields = event.model_dump()
    assert fields["arrival_monotonic_ns"] == 1_020_000_000
    assert fields["source_timestamp_ns"] == event.time.ticks
    assert fields["clock_drift_ns"] == -3_000_000
    assert fields["lsl_time_correction_s"] == 0.007
    assert fields["lsl_clock_uncertainty_ns"] == event.time.uncertainty_ns
    assert [item.code for item in event.quality] == [LSL_XML_FALLBACK_QUALITY_CODE]
    assert event.quality[0].detail == metadata.metadata_warning


def test_new_source_without_clock_cannot_inherit_a_previous_correction() -> None:
    """No clock API and a later non-finite measurement both leave the arrival authoritative."""
    clock = LslInletClock()
    clock.observe(0.005, 100.0, before_ns=1, after_ns=5)
    assert clock.snapshot is not None
    clock.start(None, None)
    source = parse_lsl_stream_metadata(
        "",
        fallback_name="Second",
        fallback_type="Markers",
        fallback_source_id="marker-2",
        nominal_srate=0.0,
        channel_count=1,
    )
    assert source.model == "Second" and source.metadata_warning is None
    factory = LslMarkerEventFactory(source, epoch_id="session-2")
    for sequence in (1, 2):
        if sequence == 2:
            clock.observe(float("nan"), 101.0, before_ns=6, after_ns=10)
        assert clock.snapshot is None
        event = factory.build(["cue"], 100.0, arrival_mono_ns=5_000, clock_state=clock.snapshot)
        assert event.time.sequence == sequence
        assert event.time.ticks == 5_000
        assert event.time.role is TimeRole.HOST_RECEIVE
        assert event.time.origin is TimeOrigin.HOST_OBSERVED
        assert [item.code for item in event.quality] == ["lsl_source_clock_unverified"]
        assert "source_timestamp_ns" not in event.model_dump()
        assert event.source.source_id == "marker-2"


def test_invalid_samples_do_not_reserve_event_numbers() -> None:
    """Direct construction rejects bad fields without changing live inlet counters."""
    adapter = LslMarkersAdapter(name="Experiment")
    assert adapter.metadata is None
    first = adapter.build_marker_event(["ready"], None)
    assert first.time.sequence == 1
    for invalid in (
        [],
        [float("nan")],
        [1, float("inf")],
        ["invalid", float("-inf")],
        [1, 10**400],
        ["text"] * (MAX_EVENT_FIELDS + 1),
        [0] * (MAX_VECTOR_VALUES + 1),
    ):
        with pytest.raises(LslMarkerSampleError):
            adapter.build_marker_event(invalid, None)
    with pytest.raises(ValidationError, match="ticks"):
        adapter.build_marker_event(["invalid time"], None, arrival_mono_ns=-1)
    second = adapter.build_marker_event(["go"], None)
    assert second.time.sequence == 2
    assert first.time.epoch_id == second.time.epoch_id
    assert adapter.events_received == adapter.events_rejected == 0
