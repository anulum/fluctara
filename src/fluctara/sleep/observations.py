# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep report provenance and input contracts
"""Validate reported inputs and project records without inferred physiology.

The retained frequency catalogue contains editorial tone choices. Neither its
names nor a posted stage establishes that sleep occurred or a signal was emitted.
Read projections preserve raw stored rows and never upgrade unknown provenance.
"""

from __future__ import annotations

import math
import re
from copy import deepcopy
from enum import StrEnum
from typing import Any


class SleepStage(StrEnum):
    """Accepted caller-declared stage labels; none is device detection."""

    AWAKE = "awake"
    N1 = "n1"
    N2 = "n2"
    N3 = "n3"
    REM = "rem"


class DreamProtocol(StrEnum):
    """Historical journal-intent identifiers, with no efficacy assertion."""

    LUCID_INDUCTION = "lucid_induction"
    DREAM_RECALL = "dream_recall"
    NIGHTMARE_RELIEF = "nightmare_relief"
    CREATIVE_INCUBATION = "creative_incubation"


STAGE_FREQUENCIES: dict[SleepStage, tuple[float, float]] = {
    SleepStage.N1: (4.0, 8.0),
    SleepStage.N2: (2.0, 6.0),
    SleepStage.N3: (0.5, 4.0),
    SleepStage.REM: (4.0, 30.0),
    SleepStage.AWAKE: (8.0, 30.0),
}
"""Unchanged declared tone ranges in Hz, not measured EEG or treatment targets."""

DREAM_FREQUENCIES: dict[DreamProtocol, float] = {
    DreamProtocol.LUCID_INDUCTION: 6.3,
    DreamProtocol.DREAM_RECALL: 5.0,
    DreamProtocol.NIGHTMARE_RELIEF: 7.83,
    DreamProtocol.CREATIVE_INCUBATION: 6.0,
}
"""Unvalidated editorial tone choices in Hz for historical journal labels."""

CHRONOTYPES = frozenset({"early", "morning", "intermediate", "late", "evening"})
"""Accepted self-descriptions, including the documented morning/evening aliases."""

MAX_STAGE_RECORDS = 1024
"""Maximum stage entries per bounded recording document."""


class SleepRecordConflict(ValueError):
    """A completed, full or concurrently changed record rejects a mutation."""


def validate_stage(stage: str, duration_min: float = 0.0) -> SleepStage:
    """Validate an accepted label and finite 0–1440 reported minutes.

    Parameters
    ----------
    stage : str
        Protocol stage to validate.
    duration_min : float
        Stage length in minutes.

    Returns
    -------
    SleepStage
        Validated stage with its duration.

    Raises
    ------
    ValueError
        Before any mutation if the label or duration is invalid.
    """
    result = SleepStage(stage)
    if not math.isfinite(duration_min) or not 0 <= duration_min <= 1440:
        raise ValueError("Reported minutes must be finite and within 0–1440")
    return result


def clock_minutes(value: str) -> int:
    """Parse strict HH:MM to minutes after midnight, raising on invalid input."""
    if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is None:
        raise ValueError("Clock preference must use valid HH:MM")
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def validate_profile(chronotype: str, wake_time: str, sleep_time: str) -> None:
    """Validate self-description and two distinct clock preferences."""
    if chronotype not in CHRONOTYPES:
        raise ValueError("Unknown self-reported chronotype")
    if clock_minutes(wake_time) == clock_minutes(sleep_time):
        raise ValueError("Wake and sleep clock preferences must differ")


def validate_report(report: str) -> None:
    """Bound a caller's dream narrative to 8000 Unicode characters."""
    if len(report) > 8000:
        raise ValueError("Dream report exceeds 8000 characters")


def validate_limit(limit: int) -> None:
    """Accept a bounded positive list limit of at most 100 records."""
    if not 1 <= limit <= 100:
        raise ValueError("List limit must be within 1–100")


def project_record(record: dict[str, Any], kind: str) -> dict[str, Any]:
    """Return an independent public view without rewriting historical storage.

    Parameters
    ----------
    record : dict[str, Any]
        Stored sleep, circadian or dream JSON. Unknown fields are retained.
    kind : str
        One of ``sleep_session``, ``circadian_profile`` or ``dream_session``.

    Returns
    -------
    dict[str, Any]
        Source-labelled view; unavailable measurements remain ``None``. Historical
        unlabelled rows retain ``legacy_unknown`` even after a new reported event.

    Raises
    ------
    ValueError
        If an unsupported record kind is supplied.
    """
    result = deepcopy(record)
    source = (
        "user_report" if record.get("measurement_source") == "user_report" else "legacy_unknown"
    )
    result["measurement_source"] = source
    if kind == "sleep_session":
        result["sleep_score"] = None
        result.setdefault("ended_at", None)
    elif kind == "circadian_profile":
        result.update(optimal_nap_window=None, melatonin_onset_est=None, light_exposure_min=None)
    elif kind == "dream_session":
        result.update(rem_detected=None, lucidity_cues_sent=0, output_emitted=False)
        result.setdefault("cue_requests", 0)
        result["frequency_source"] = (
            "editorial_catalogue" if source == "user_report" else "legacy_unknown"
        )
    else:
        raise ValueError("Unknown sleep record kind")
    return result


def require_open(record: dict[str, Any]) -> None:
    """Reject mutation of a completed record without altering its prior state."""
    if record.get("ended_at") is not None:
        raise SleepRecordConflict("Record has already ended")


def append_stage(record: dict[str, Any], stage: str, duration_min: float, at: str) -> None:
    """Append one reported stage and exact reported-minute tallies in place.

    All validation and lifecycle/resource checks precede mutation. Timestamp
    ``at`` is recording time, with no assertion that the report occurred then.
    """
    validate_stage(stage, duration_min)
    require_open(record)
    history = record["stages_history"]
    if len(history) >= MAX_STAGE_RECORDS:
        raise SleepRecordConflict("Stage recording document is full")
    record["current_stage"] = stage
    history.append(
        {
            "stage": stage,
            "duration_min": duration_min,
            "at": at,
            "measurement_source": "user_report",
        }
    )
    if stage == "n3":
        record["total_deep_min"] = record.get("total_deep_min", 0.0) + duration_min
    elif stage == "rem":
        record["total_rem_min"] = record.get("total_rem_min", 0.0) + duration_min


def cue_receipt(record: dict[str, Any]) -> dict[str, Any]:
    """Return recorded intent and the actual absence of an output transport."""
    return {
        "session_id": record["session_id"],
        "cue_requests": record.get("cue_requests", 0),
        "cues_sent": 0,
        "output_emitted": False,
        "frequency": record["target_frequency"],
        "frequency_source": record.get("frequency_source", "legacy_unknown"),
        "status": "intent_recorded",
        "reason": "No audio, haptic or device output transport is attached",
    }
