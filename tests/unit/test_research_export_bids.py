# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research export EEG rows to BIDS-EEG recordings tests
"""Grouping, sample assembly and sampling rates of the research-export BIDS conversion."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from fluctara.clinicalvalidation.research_export_bids import (
    BidsConversionError,
    bids_recordings_from_rows,
)

T0 = 1_775_642_400.0


def _row(participant: str, session: str, t: float | None, **values: float) -> dict[str, Any]:
    """Return one nested-format EEG row."""
    row: dict[str, Any] = {"participant_id": participant, "session_id": session, "channels": values}
    if t is not None:
        row["timestamp"] = t
    return row


def test_participants_sharing_a_session_label_become_separate_recordings() -> None:
    """Rows group per participant and session, so a shared session label never mixes two people."""
    rows = [
        _row("alice", "s1", T0, Cz=1.0),
        _row("bob", "s1", T0, Cz=9.0),
        _row("alice", "s1", T0 + 1, Cz=2.0),
        _row("bob", "s1", T0 + 1, Cz=8.0),
    ]
    recordings, _ages = bids_recordings_from_rows(rows, rows)
    by_participant = {rec.participant_id: rec.samples_uv for rec in recordings}
    assert by_participant == {"alice": ((1.0,), (2.0,)), "bob": ((9.0,), (8.0,))}


def test_content_comes_from_the_shown_rows_and_identity_from_the_source_rows() -> None:
    """Written content comes from de-identified rows; source rows give only the id and the times."""
    source = [
        {**_row("raw-id", "s1", T0, Cz=1.0), "protocol_name": "Secret protocol", "age": 41},
        {**_row("raw-id", "s1", T0 + 0.5, Cz=2.0), "protocol_name": "Secret protocol"},
    ]
    shown: list[dict[str, Any]] = [
        {
            "participant_id": "SUB_1",
            "session_id": "s1",
            "timestamp": "2026-04-01T00:00:00+00:00",
            "channels": {"Cz": 1.0},
            "age": 41,
        },
        {
            "participant_id": "SUB_1",
            "session_id": "s1",
            "timestamp": "2026-04-01T00:00:00+00:00",
            "channels": {"Cz": 2.0},
        },
    ]
    recordings, ages = bids_recordings_from_rows(source, shown)
    (rec,) = recordings
    assert rec.participant_id == "raw-id"
    assert rec.sampling_frequency_hz == pytest.approx(2.0)
    description = rec.extra_sidecar_metadata["TaskDescription"]
    assert "Secret protocol" not in description
    assert "session s1" in description
    assert ages == {"raw-id": "41"}


def test_the_rate_is_one_over_the_sample_interval_not_count_over_span() -> None:
    """Three samples one second apart are 1 Hz (v2 wrote 1.5 Hz)."""
    rows = [_row("p", "s", T0 + i, Cz=float(i)) for i in range(3)]
    (rec,), _ages = bids_recordings_from_rows(rows, rows)
    assert rec.sampling_frequency_hz == pytest.approx(1.0)
    assert rec.extra_sidecar_metadata["RecordingDuration"] == pytest.approx(3.0)
    assert rec.events[-1].onset_s == pytest.approx(3.0)


def test_a_declared_rate_is_used_and_must_agree_with_the_sample_times() -> None:
    """A declared rate wins, and one that disagrees with the times is refused."""
    rows = [{**_row("p", "s", T0 + i * 0.004, Cz=0.0), "sampling_rate_hz": 250} for i in range(4)]
    (rec,), _ages = bids_recordings_from_rows(rows, rows)
    assert rec.sampling_frequency_hz == 250.0

    wrong = [{**row, "sampling_rate_hz": 100} for row in rows]
    with pytest.raises(
        BidsConversionError, match=r"give 250(\.\d+)? Hz but the rows declare 100 Hz"
    ):
        bids_recordings_from_rows(wrong, wrong)


@pytest.mark.parametrize(
    ("declared", "message"),
    [
        ("fast", "is not a number"),
        (True, "is not a number"),
        (-1.0, "must be positive"),
        (float("nan"), "must be positive"),
    ],
)
def test_a_declared_rate_must_be_a_positive_number(declared: object, message: str) -> None:
    """A declared rate that is not a positive finite number is refused."""
    rows = [{**_row("p", "s", None, Cz=1.0), "sampling_frequency": declared}]
    with pytest.raises(BidsConversionError, match=message):
        bids_recordings_from_rows(rows, rows)


def test_rows_of_one_recording_must_not_declare_different_rates() -> None:
    """Rows of one recording that declare different rates are refused."""
    rows = [
        {**_row("p", "s", None, Cz=1.0), "sampling_rate": 100},
        {**_row("p", "s", None, Cz=2.0), "sampling_rate": 200},
    ]
    with pytest.raises(BidsConversionError, match="declare different sampling rates"):
        bids_recordings_from_rows(rows, rows)


def test_rows_without_times_keep_their_order_under_a_declared_rate() -> None:
    """Untimed rows become samples in their given order when a rate is declared."""
    rows = [{**_row("p", "s", None, Cz=float(i)), "sampling_frequency_hz": 128} for i in range(3)]
    (rec,), _ages = bids_recordings_from_rows(rows, rows)
    assert rec.samples_uv == ((0.0,), (1.0,), (2.0,))
    assert rec.sampling_frequency_hz == 128.0


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([_row("p", "s", None, Cz=1.0)], "need a declared sampling rate"),
        ([_row("p", "s", T0, Cz=1.0)], "need a declared sampling rate"),
        (
            [
                _row("p", "s", T0, Cz=1.0),
                _row("p", "s", T0 + 1, Cz=1.0),
                _row("p", "s", T0 + 3, Cz=1.0),
            ],
            "irregular",
        ),
        (
            [_row("p", "s", T0, Cz=1.0), _row("p", "s", None, Cz=1.0)],
            "have a time and others do not",
        ),
        ([{"session_id": "s", "channels": {"Cz": 1.0}, "timestamp": T0}], "names no participant"),
        ([{"participant_id": "p", "timestamp": T0}], "neither 'channels' nor"),
        ([{"participant_id": "p", "timestamp": T0, "channel": "Cz"}], "neither 'channels' nor"),
        ([{"participant_id": "p", "timestamp": T0, "channels": {}}], "empty 'channels'"),
        ([_row("p", "s", T0, Cz=float("inf"))], "not a finite number"),
        (
            [{"participant_id": "p", "timestamp": T0, "channels": {"Cz": "1.0"}}],
            "not a finite number",
        ),
        (
            [{"participant_id": "p", "timestamp": T0, "channel": "Cz", "voltage": True}],
            "not a finite number",
        ),
    ],
)
def test_rows_that_cannot_become_a_faithful_recording_are_refused(
    rows: list[dict[str, Any]], message: str
) -> None:
    """Every way a row set could only be exported by guessing is refused with its reason."""
    with pytest.raises(BidsConversionError, match=message):
        bids_recordings_from_rows(rows, rows)


def test_long_format_rows_are_assembled_per_time_and_must_be_complete() -> None:
    """One-channel rows merge per time.

    A missing or repeated channel is refused; v2 filled missing channels with zeros.
    """

    def long(t: float, channel: str, value: float) -> dict[str, Any]:
        return {
            "participant_id": "p",
            "session_id": "s",
            "timestamp": t,
            "channel": channel,
            "voltage": value,
        }

    complete = [
        long(T0, "AF7", 1.0),
        long(T0, "AF8", 2.0),
        long(T0 + 1, "AF8", 4.0),
        long(T0 + 1, "AF7", 3.0),
    ]
    (rec,), _ages = bids_recordings_from_rows(complete, complete)
    assert [c.name for c in rec.channels] == ["AF7", "AF8"]
    assert rec.samples_uv == ((1.0, 2.0), (3.0, 4.0))

    gaps = [long(T0, "AF7", 1.0), long(T0 + 0.5, "AF8", 2.0)]
    with pytest.raises(BidsConversionError, match="lacks channels"):
        bids_recordings_from_rows(gaps, gaps)

    twice = [long(T0, "AF7", 1.0), long(T0, "AF7", 2.0)]
    with pytest.raises(BidsConversionError, match="appears twice in one sample"):
        bids_recordings_from_rows(twice, twice)


def test_several_sessions_of_one_participant_are_numbered_runs_in_time_order() -> None:
    """A participant's sessions become runs 01, 02, … in order of their first sample."""
    rows = [
        _row("p", "later", T0 + 100, Cz=5.0),
        _row("p", "later", T0 + 101, Cz=6.0),
        _row("p", "earlier", T0, Cz=1.0),
        _row("p", "earlier", T0 + 1, Cz=2.0),
        _row("q", "only", T0, Cz=7.0),
        _row("q", "only", T0 + 1, Cz=8.0),
    ]
    recordings, _ages = bids_recordings_from_rows(rows, rows)
    summary = [(r.participant_id, r.run_label, r.samples_uv[0][0]) for r in recordings]
    assert summary == [("p", "01", 1.0), ("p", "02", 5.0), ("q", None, 7.0)]


def test_times_may_be_iso_text_or_datetimes_and_unreadable_ones_count_as_missing() -> None:
    """ISO text and datetimes are times; unreadable values count as missing."""
    iso = [
        _row("p", "s", None, Cz=1.0) | {"timestamp": "2026-04-08T10:00:00Z"},
        _row("p", "s", None, Cz=2.0) | {"timestamp": datetime(2026, 4, 8, 10, 0, 2, tzinfo=UTC)},
    ]
    (rec,), _ages = bids_recordings_from_rows(iso, iso)
    assert rec.sampling_frequency_hz == pytest.approx(0.5)

    unreadable = [
        _row("p", "s", None, Cz=1.0) | {"timestamp": "yesterday"},
        _row("p", "s", None, Cz=2.0) | {"timestamp": float("nan")},
        _row("p", "s", None, Cz=3.0) | {"timestamp": [T0]},
        _row("p", "s", None, Cz=4.0) | {"timestamp": False},
    ]
    with pytest.raises(BidsConversionError, match="need a declared sampling rate"):
        bids_recordings_from_rows(unreadable, unreadable)


def test_source_and_shown_rows_must_correspond_one_to_one() -> None:
    """Source and de-identified row lists of different lengths are a programming error."""
    with pytest.raises(ValueError, match="one to one"):
        bids_recordings_from_rows([_row("p", "s", T0, Cz=1.0)], [])


def test_a_protocol_the_shown_rows_keep_is_described_and_a_missing_session_reads_n_a() -> None:
    """A kept protocol name is described, and a missing session gives ``n/a``."""
    rows = [
        {
            "participant_id": "p",
            "timestamp": T0 + i,
            "channels": {"Cz": 1.0},
            "protocol_name": "alpha",
        }
        for i in range(2)
    ]
    (rec,), _ages = bids_recordings_from_rows(rows, rows)
    assert rec.extra_sidecar_metadata["TaskDescription"] == (
        "Fluctara BIDS-EEG v1.9.0 research export, protocol alpha"
    )
    assert rec.events[0].value == "n/a"
    assert rec.manufacturer == "Fluctara"
