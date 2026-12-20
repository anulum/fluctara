# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research export EEG rows to BIDS-EEG recordings
"""Turn research-export EEG rows into faithful BIDS-EEG recordings, or refuse them.

Every EEG row arrives twice, in the same order: as the consented **source** row and as
the **shown** row that the export publishes after de-identification. The two copies have
different jobs:

- The source row gives the participant id, used only for the consent check and the subject
  pseudonym, and the sample time, used only for ordering and the interval between samples.
  At ``FULL`` de-identification the shown times are generalised to the month, so they
  cannot do that job.
- The shown row gives everything that is written: channel values, device, protocol,
  session label, and age.

Rows are grouped per participant and session. Each group becomes one recording only when
its samples are complete and regular. Two rows for the same channel at one time, a time
missing a channel, irregular sampling, and a missing sampling rate are all refused with
:class:`BidsConversionError`. Nothing is filled in or guessed.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from fluctara.research.bids_model import BidsChannelSpec, BidsEegRecording, BidsEventRecord

PARTICIPANT_KEYS = ("participant_id", "user_id", "subject_id")
"""Case-insensitive row keys that must agree on a single participant."""

RATE_KEYS = ("sampling_frequency_hz", "sampling_rate_hz", "sampling_frequency", "sampling_rate")
"""Row keys that declare a sampling rate in hertz."""

INTERVAL_TOLERANCE = 0.01
"""Largest relative deviation of one sample interval from the median interval."""

TASK_NAME = "fluctara"
"""BIDS task label of every research-export recording."""


class BidsConversionError(ValueError):
    """Raised when EEG rows cannot become a faithful BIDS recording."""


def _timing_float(value: int | float) -> float:
    """Convert a numeric time or rate, refusing integers outside floating-point range."""
    try:
        return float(value)
    except OverflowError as exc:
        raise BidsConversionError("EEG timing exceeds the supported numeric range.") from exc


def _timestamp_seconds(value: object) -> float | None:
    """Return a row time as POSIX seconds, or ``None`` when it is absent or unreadable.

    Parameters
    ----------
    value : object
        Seconds since the epoch, a :class:`~datetime.datetime`, or an ISO 8601 string.
        Times without an explicit offset are interpreted as UTC.

    Returns
    -------
    float | None
        The time in seconds.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        seconds = _timing_float(value)
        return seconds if math.isfinite(seconds) else None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.timestamp()


def _identifier(value: object) -> str:
    """Read a text or finite numeric identifier, preserving zero and treating null as absent."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise BidsConversionError("An EEG identifier must be text or a number.")
    if isinstance(value, float) and not math.isfinite(value):
        raise BidsConversionError("A numeric EEG identifier must be finite.")
    return str(value)


def _participant(source: dict[str, Any]) -> str:
    """Return the participant a source row names.

    Parameters
    ----------
    source : dict[str, Any]
        A consented source row.

    Returns
    -------
    str
        The participant id.

    Raises
    ------
    BidsConversionError
        When the row has no usable participant ID or names different participants.
    """
    participants = {
        identifier
        for key, value in source.items()
        if key.lower() in PARTICIPANT_KEYS and (identifier := _identifier(value).strip())
    }
    if len(participants) > 1:
        raise BidsConversionError("An EEG row contains conflicting participant IDs.")
    if participants:
        return participants.pop()
    raise BidsConversionError("An EEG row names no participant, so its consent cannot be checked.")


def _shown_values(shown: dict[str, Any]) -> dict[str, float]:
    """Return the channel values a shown row carries.

    A row carries either ``channels`` (name to value) or one ``channel`` with its
    ``voltage``.

    Parameters
    ----------
    shown : dict[str, Any]
        A de-identified row.

    Returns
    -------
    dict[str, float]
        Value by channel name.

    Raises
    ------
    BidsConversionError
        When the row carries no channel or a value that is not a finite number.
    """
    nested = shown.get("channels")
    if isinstance(nested, dict):
        values: dict[str, Any] = {str(name): value for name, value in nested.items()}
    elif shown.get("channel") is not None and "voltage" in shown:
        values = {str(shown["channel"]): shown["voltage"]}
    else:
        raise BidsConversionError(
            "An EEG row carries neither 'channels' nor 'channel' and 'voltage'."
        )
    if not values:
        raise BidsConversionError("An EEG row carries an empty 'channels' object.")
    result: dict[str, float] = {}
    for name, value in values.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise BidsConversionError(
                f"EEG channel {name!r} carries a value that is not a finite number."
            )
        result[name] = float(value)
    return result


def _declared_rate(shown_rows: Sequence[dict[str, Any]]) -> float | None:
    """Return the sampling rate the rows declare, when they declare one.

    Parameters
    ----------
    shown_rows : Sequence[dict[str, Any]]
        The group's de-identified rows.

    Returns
    -------
    float | None
        The declared rate in hertz.

    Raises
    ------
    BidsConversionError
        When a declared rate is not a positive finite number, or the rows disagree.
    """
    rates: set[float] = set()
    for shown in shown_rows:
        for key in RATE_KEYS:
            value = shown.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise BidsConversionError(f"Declared sampling rate {key!r} is not a number.")
            rate = _timing_float(value)
            if not math.isfinite(rate) or rate <= 0:
                raise BidsConversionError(f"Declared sampling rate {key!r} must be positive.")
            rates.add(rate)
    if len(rates) > 1:
        raise BidsConversionError("EEG rows of one recording declare different sampling rates.")
    return next(iter(rates), None)


def _rate_from_times(times: Sequence[float]) -> float:
    """Infer the sampling rate from ordered, distinct sample times.

    Parameters
    ----------
    times : Sequence[float]
        At least two sample times in seconds, ascending and distinct.

    Returns
    -------
    float
        The rate in hertz: one over the median interval.

    Raises
    ------
    BidsConversionError
        When an interval deviates from the median by more than :data:`INTERVAL_TOLERANCE`.
    """
    intervals = [later - earlier for earlier, later in zip(times, times[1:], strict=False)]
    median = statistics.median(intervals)
    if any(abs(interval - median) > INTERVAL_TOLERANCE * median for interval in intervals):
        raise BidsConversionError(
            "EEG sample times are irregular; a BIDS recording needs a constant sampling rate."
        )
    rate = 1.0 / median
    if not math.isfinite(rate) or rate <= 0:
        raise BidsConversionError("EEG timing cannot yield a finite positive sampling rate.")
    return rate


def _samples(
    sample_times: Sequence[float | None], shown_rows: Sequence[dict[str, Any]]
) -> tuple[list[str], list[tuple[float, ...]], list[float] | None]:
    """Assemble the sample matrix of one group.

    Parameters
    ----------
    sample_times : Sequence[float | None]
        Parsed timestamps in the same order as the shown rows.
    shown_rows : Sequence[dict[str, Any]]
        The group's de-identified rows, for values.

    Returns
    -------
    tuple[list[str], list[tuple[float, ...]], list[float] | None]
        Sorted channel names, one row of values per sample, and the ascending sample times
        (``None`` when no row has a time, in which case each row is one sample in order).

    Raises
    ------
    BidsConversionError
        When some rows have times and others do not, a channel repeats at one time, or a
        sample lacks a channel.
    """
    times = [t for t in sample_times if t is not None]
    by_time: dict[float | int, dict[str, float]] = {}
    if not times:
        for index, shown in enumerate(shown_rows):
            by_time[index] = _shown_values(shown)
    elif len(times) != len(sample_times):
        raise BidsConversionError("Some EEG rows of one recording have a time and others do not.")
    else:
        for t, shown in zip(times, shown_rows, strict=True):
            sample = by_time.setdefault(t, {})
            for name, value in _shown_values(shown).items():
                if name in sample:
                    raise BidsConversionError(f"EEG channel {name!r} appears twice in one sample.")
                sample[name] = value
    channels = sorted({name for sample in by_time.values() for name in sample})
    ordered = sorted(by_time)
    matrix: list[tuple[float, ...]] = []
    for index, key in enumerate(ordered):
        sample = by_time[key]
        missing = [name for name in channels if name not in sample]
        if missing:
            raise BidsConversionError(f"EEG sample {index} lacks channels {missing!r}.")
        matrix.append(tuple(sample[name] for name in channels))
    return channels, matrix, ([float(key) for key in ordered] if times else None)


def _first(shown_rows: Sequence[dict[str, Any]], key: str) -> str | None:
    """Return the first non-empty value of ``key`` in the shown rows, as text.

    Parameters
    ----------
    shown_rows : Sequence[dict[str, Any]]
        De-identified rows.
    key : str
        The key to read.

    Returns
    -------
    str | None
        The value, or ``None`` when no row has one.
    """
    for shown in shown_rows:
        value = shown.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _recording(
    participant: str,
    sample_times: Sequence[float | None],
    shown_rows: Sequence[dict[str, Any]],
    run_label: str | None,
) -> BidsEegRecording:
    """Build one recording from a participant's session.

    Parameters
    ----------
    participant : str
        The source participant id, for consent and the pseudonym.
    sample_times : Sequence[float | None]
        Source timestamps in seconds, or None for untimed rows.
    shown_rows : Sequence[dict[str, Any]]
        The session's de-identified rows.
    run_label : str | None
        BIDS run label when the participant has more than one session.

    Returns
    -------
    BidsEegRecording
        The recording.

    Raises
    ------
    BidsConversionError
        When the samples are incomplete or irregular, or no sampling rate can be found.
    """
    channels, matrix, times = _samples(sample_times, shown_rows)
    declared = _declared_rate(shown_rows)
    if times is not None and len(times) > 1:
        inferred = _rate_from_times(times)
        if declared is not None and abs(inferred - declared) > INTERVAL_TOLERANCE * declared:
            raise BidsConversionError(
                f"EEG sample times give {inferred:.6g} Hz but the rows declare {declared:g} Hz."
            )
        rate = declared if declared is not None else inferred
    elif declared is not None:
        rate = declared
    else:
        raise BidsConversionError(
            "A single EEG sample, or EEG rows without times, need a declared sampling rate "
            f"({', '.join(RATE_KEYS)})."
        )
    duration = len(matrix) / rate
    interval_us = 1e6 / rate
    if not math.isfinite(duration) or not math.isfinite(interval_us) or round(interval_us, 6) == 0:
        raise BidsConversionError("EEG timing exceeds the BrainVision recording range.")
    session_text = _first(shown_rows, "session_id")
    protocol = _first(shown_rows, "protocol_name")
    description = "Fluctara BIDS-EEG v1.9.0 research export"
    if session_text is not None:
        description += f", session {session_text}"
    if protocol is not None:
        description += f", protocol {protocol}"
    return BidsEegRecording(
        participant_id=participant,
        task_name=TASK_NAME,
        sampling_frequency_hz=rate,
        channels=tuple(BidsChannelSpec(name=name, sampling_frequency_hz=rate) for name in channels),
        samples_uv=tuple(matrix),
        events=(
            BidsEventRecord(
                onset_s=0.0, duration_s=0.0, trial_type="session_start", value=session_text or "n/a"
            ),
            BidsEventRecord(onset_s=duration, duration_s=0.0, trial_type="session_end"),
        ),
        manufacturer=_first(shown_rows, "device_type") or "Fluctara",
        run_label=run_label,
        extra_sidecar_metadata={
            "TaskDescription": description,
            "RecordingDuration": duration,
            "SoftwareVersions": "Fluctara",
        },
    )


def bids_recordings_from_rows(
    source_rows: Sequence[dict[str, Any]], shown_rows: Sequence[dict[str, Any]]
) -> tuple[list[BidsEegRecording], dict[str, str]]:
    """Group EEG rows per participant and session and build one recording per group.

    Parameters
    ----------
    source_rows : Sequence[dict[str, Any]]
        Consented source rows (withdrawn participants already removed).
    shown_rows : Sequence[dict[str, Any]]
        The same rows after de-identification, in the same order.

    Returns
    -------
    tuple[list[BidsEegRecording], dict[str, str]]
        The recordings, ordered by participant and first sample, and each participant's
        age when a shown row gives one.

    Raises
    ------
    ValueError
        When the two row lists differ in length.

    Notes
    -----
    ``BidsConversionError`` — When identity is ambiguous or invalid, or a recording
    cannot be built faithfully.
    """
    if len(source_rows) != len(shown_rows):
        raise ValueError("Source and de-identified EEG rows must correspond one to one.")
    groups: dict[tuple[str, str], tuple[list[float | None], list[dict[str, Any]]]] = {}
    for source, shown in zip(source_rows, shown_rows, strict=True):
        key = (_participant(source), _identifier(source.get("session_id")))
        sample_times, shows = groups.setdefault(key, ([], []))
        sample_times.append(_timestamp_seconds(source.get("timestamp")))
        shows.append(shown)

    def start(
        item: tuple[tuple[str, str], tuple[list[float | None], list[dict[str, Any]]]],
    ) -> tuple[str, float, str]:
        """Order groups by participant, then first sample time, then session key."""
        (participant, session), (sample_times, _shows) = item
        times = (t for t in sample_times if t is not None)
        return participant, min(times, default=math.inf), session

    ordered = sorted(groups.items(), key=start)
    sessions_per_participant: dict[str, int] = {}
    for (participant, _session), _rows in ordered:
        sessions_per_participant[participant] = sessions_per_participant.get(participant, 0) + 1

    recordings: list[BidsEegRecording] = []
    ages: dict[str, str] = {}
    run_index: dict[str, int] = {}
    for (participant, _session), (sample_times, shows) in ordered:
        run_index[participant] = run_index.get(participant, 0) + 1
        run_label = (
            f"{run_index[participant]:02d}" if sessions_per_participant[participant] > 1 else None
        )
        recordings.append(_recording(participant, sample_times, shows, run_label))
        age = _first(shows, "age")
        if age is not None:
            ages.setdefault(participant, age)
    return recordings, ages
