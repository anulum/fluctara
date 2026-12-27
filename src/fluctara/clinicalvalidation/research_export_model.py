# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research export options
"""Types, timestamps and delivery options shared by research export policies."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def _now() -> datetime:
    """Return the current UTC time for export and consent events."""
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    """Serialise a timestamp in UTC or preserve a missing value."""
    if value is None:
        return None
    return value.astimezone(UTC).isoformat()


def _parse_datetime(value: Any) -> datetime | None:
    """Read ISO dates, epoch seconds or datetimes, assuming UTC for naive values."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return None


class ExportFormat(StrEnum):
    """File format of an export; ``EXCEL`` is written as CSV."""

    CSV = "csv"
    JSON = "json"
    BIDS = "bids"
    EXCEL = "excel"


class DataType(StrEnum):
    """A kind of research data in an export; ``ALL`` selects every kind the caller sent."""

    SESSIONS = "sessions"
    QUESTIONNAIRES = "questionnaires"
    EEG = "eeg"
    BIOMETRICS = "biometrics"
    EFFECTIVENESS = "effectiveness"
    AUDIO_PARAMS = "audio_params"
    ALL = "all"


#: The record kinds ``data`` may carry; each key also names a file of the export.
RECORD_TYPES: frozenset[str] = frozenset(
    item.value for item in DataType if item is not DataType.ALL
)


class ResearchExportRefusal(ValueError):
    """An export request the service refuses before writing anything."""


class DeidentificationLevel(StrEnum):
    """How far an export is de-identified: not, ids pseudonymised, or also identifiers dropped."""

    NONE = "none"
    PSEUDONYMIZED = "pseudonymized"
    FULL = "full"


@dataclass
class ExportConfig:
    """What an export selects (types, dates, participants), how it de-identifies and packages."""

    format: ExportFormat = ExportFormat.CSV
    data_types: list[DataType] = field(default_factory=lambda: [DataType.ALL])
    deidentification_level: DeidentificationLevel = DeidentificationLevel.PSEUDONYMIZED
    include_metadata: bool = True
    include_timestamps: bool = True
    date_range_start: datetime | None = None
    date_range_end: datetime | None = None
    participant_ids: list[str] | None = None
    study_id: str | None = None
    compress: bool = True
    include_data_dictionary: bool = True

    def delivery_options(self) -> dict[str, Any]:
        """Describe the export without copying the account's participant list into the ZIP."""
        options = self.to_dict()
        options["participant_filter_applied"] = bool(options.pop("participant_ids"))
        return options

    def to_dict(self) -> dict[str, Any]:
        """Return the configuration in its wire shape."""
        return {
            "format": self.format.value,
            "data_types": [item.value for item in self.data_types],
            "deidentification_level": self.deidentification_level.value,
            "include_metadata": self.include_metadata,
            "include_timestamps": self.include_timestamps,
            "date_range_start": _iso(self.date_range_start),
            "date_range_end": _iso(self.date_range_end),
            "participant_ids": list(self.participant_ids or []),
            "study_id": self.study_id,
            "compress": self.compress,
            "include_data_dictionary": self.include_data_dictionary,
        }
