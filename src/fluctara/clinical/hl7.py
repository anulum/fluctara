# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hl7
"""HL7 v2.5 message generation for clinical reporting and EHR integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

_SEP = "|"
_COMP = "^"
_REP = "~"
_ESC = "\\"
_SUB = "&"
_ENCODING = f"{_COMP}{_REP}{_ESC}{_SUB}"

# HL7 v2 escape sequences for the encoding characters. The escape character
# itself must be replaced first, otherwise the backslashes introduced for the
# other separators would be escaped a second time.
_HL7_ESCAPES = (
    (_ESC, "\\E\\"),  # \ -> \E\
    (_SEP, "\\F\\"),  # | -> \F\
    (_COMP, "\\S\\"),  # ^ -> \S\
    (_SUB, "\\T\\"),  # & -> \T\
    (_REP, "\\R\\"),  # ~ -> \R\
)


def _escape(value: str) -> str:
    """Escape HL7 delimiters in free text.

    Escape HL7 encoding characters in free-text so a value cannot forge field,
    component, repetition or sub-component boundaries when interpolated into a segment
    (e.g. a patient name ``Smith|Jr`` or ``A^B``).
    """
    for char, seq in _HL7_ESCAPES:
        value = value.replace(char, seq)
    return value


def _ts(dt: datetime | None = None) -> str:
    """HL7 timestamp: YYYYMMDDHHMMSS."""
    t = dt or datetime.now(UTC)
    return t.strftime("%Y%m%d%H%M%S")


@dataclass
class PatientInfo:
    """Supply the patient identifier and demographics for the PID segment.

    Pass names as plain text so the segment builder can escape delimiters.
    Use ``YYYYMMDD`` for the date of birth and ``U`` for unknown sex.
    """

    patient_id: str
    last_name: str = ""
    first_name: str = ""
    dob: str = ""  # YYYYMMDD
    sex: str = "U"  # M, F, O, U


@dataclass
class Observation:
    """Describe one OBX result with optional units and observation time.

    The builder emits the supplied value as text and selects the numeric
    field type when Python can parse it as a float. The default status
    ``F`` marks a final result. An omitted timestamp uses the current UTC time.
    """

    code: str
    display: str
    value: str
    units: str = ""
    status: str = "F"  # F=final, P=preliminary
    timestamp: datetime | None = None


def build_msh(
    sending_app: str = "FLUCTARA",
    sending_facility: str = "FLUCTARA_ENGINE",
    receiving_app: str = "",
    receiving_facility: str = "",
    message_type: str = "ORU^R01",
    control_id: str = "",
) -> str:
    """MSH — Message Header Segment (HL7 v2.5 §2.15.9)."""
    if not control_id:
        control_id = _ts()
    fields = [
        "MSH",
        _ENCODING,
        sending_app,
        sending_facility,
        receiving_app,
        receiving_facility,
        _ts(),
        "",  # security
        message_type,
        _escape(control_id),
        "P",  # processing ID: P=production
        "2.5",  # version
    ]
    return _SEP.join(fields)


def build_pid(patient: PatientInfo) -> str:
    """PID — Patient Identification Segment (HL7 v2.5 §3.4.2)."""
    name = f"{_escape(patient.last_name)}{_COMP}{_escape(patient.first_name)}"
    fields = [
        "PID",
        "1",  # set ID
        "",  # external ID
        _escape(patient.patient_id),
        "",  # alternate ID
        name,
        "",  # mother's maiden name
        _escape(patient.dob),
        _escape(patient.sex),
    ]
    return _SEP.join(fields)


def build_obr(
    order_id: str,
    procedure_code: str = "ENTRAINMENT",
    procedure_name: str = "Audio Entrainment Session",
    observation_time: datetime | None = None,
) -> str:
    """OBR — Observation Request Segment (HL7 v2.5 §4.5.3)."""
    proc = f"{_escape(procedure_code)}{_COMP}{_escape(procedure_name)}"
    fields = [
        "OBR",
        "1",  # set ID
        _escape(order_id),
        "",  # filler order number
        proc,
        "",  # priority
        _ts(observation_time),
    ]
    return _SEP.join(fields)


def build_obx(obs: Observation, set_id: int = 1) -> str:
    """OBX — Observation Result Segment (HL7 v2.5 §7.4.2)."""
    identifier = f"{_escape(obs.code)}{_COMP}{_escape(obs.display)}"
    value_type = "NM" if _is_numeric(obs.value) else "ST"
    fields = [
        "OBX",
        str(set_id),
        value_type,
        identifier,
        "",  # sub-ID
        _escape(obs.value),
        _escape(obs.units),
        "",  # reference range
        "",  # abnormal flags
        "",  # probability
        "",  # nature of abnormal test
        _escape(obs.status),
        "",  # effective date
        _ts(obs.timestamp),
    ]
    return _SEP.join(fields)


def build_oru_r01(
    patient: PatientInfo,
    observations: list[Observation],
    order_id: str = "",
    sending_app: str = "FLUCTARA",
) -> str:
    """Build complete ORU^R01 (Unsolicited Observation) message."""
    if not order_id:
        order_id = _ts()

    segments = [
        build_msh(sending_app=sending_app, message_type="ORU^R01", control_id=order_id),
        build_pid(patient),
        build_obr(order_id),
    ]
    for i, obs in enumerate(observations, 1):
        segments.append(build_obx(obs, set_id=i))

    return "\r".join(segments) + "\r"


def session_to_observations(
    evs_avg: float | None,
    evs_peak: float | None,
    evs_grade: str | None,
    duration_min: float | None,
    protocol_id: str | None,
    hrv_rmssd: float | None = None,
) -> list[Observation]:
    """Convert session metrics to HL7 Observation list."""
    obs: list[Observation] = []
    if evs_avg is not None:
        obs.append(Observation("EVS_AVG", "EVS Average Score", f"{evs_avg:.1f}", "%"))
    if evs_peak is not None:
        obs.append(Observation("EVS_PEAK", "EVS Peak Score", f"{evs_peak:.1f}", "%"))
    if evs_grade:
        obs.append(Observation("EVS_GRADE", "EVS Grade", evs_grade))
    if duration_min is not None:
        obs.append(Observation("DURATION", "Session Duration", f"{duration_min:.1f}", "min"))
    if protocol_id:
        obs.append(Observation("PROTOCOL", "Protocol ID", protocol_id))
    if hrv_rmssd is not None:
        obs.append(Observation("HRV_RMSSD", "HRV RMSSD", f"{hrv_rmssd:.1f}", "ms"))
    return obs


def _is_numeric(value: str) -> bool:
    """Return whether Python can parse the value as a float for the OBX type."""
    try:
        float(value)
        return True
    except ValueError, TypeError:
        return False
