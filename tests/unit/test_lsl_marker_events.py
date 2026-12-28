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

from fluctara.contracts.frames import TimeOrigin, TimeRole
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter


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
