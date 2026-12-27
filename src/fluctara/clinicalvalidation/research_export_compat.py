# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compatibility
"""Standalone-compatible research export service.

**Authorisation (lead first):**
- The service holds per-account state — a consent store, an audit log and a
  pseudonym mapping. It is resolved per authenticated account through
  `get_research_export_compat_service(user_id)`, which hands each account a
  private instance, so no account can read, withdraw or enumerate another
  account's consent records or read another account's audit trail. The
  standalone origin was single-tenant, so this isolation restores no lost
  cross-account behaviour — `participant_id` and `study_id` are the
  researcher's own free-text data, not the caller's identity.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from threading import Lock
from typing import Any

from fluctara.clinicalvalidation.research_export_fields import (
    ALL_MEASUREMENTS,
    TIME_FIELDS,
    keep_scalar,
    measurement_fields,
)
from fluctara.config import require_privacy_hmac_key
from fluctara.refusals import refusal_detail


def _now() -> datetime:
    """Return the current UTC time for export and consent events."""
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    """Serialize a timestamp in UTC or preserve a missing value."""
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


def _stringify_cell(value: Any) -> str:
    """Encode nested values as JSON and leave null CSV cells empty."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value)


#: Record fields that name the participant a record belongs to.
PARTICIPANT_FIELDS = ("participant_id", "user_id", "subject_id")


def _named_participants(record: dict[str, Any]) -> set[str]:
    """Return the participant ids a record names, as text without surrounding spaces.

    A key names a participant when its lower-case form is in :data:`PARTICIPANT_FIELDS`, the
    reading :class:`Deidentifier` uses, so every id it would pseudonymise is seen here.
    """
    return {
        str(value).strip()
        for key, value in record.items()
        if key.lower() in PARTICIPANT_FIELDS and value is not None
    }


#: Non-secret research-export key for development only. Production refuses to use it
#: (:func:`fluctara.config.require_privacy_hmac_key`).
_DEVELOPMENT_ONLY_HMAC_KEY = b"fluctara-research-export-compat-key"


def _default_hmac_key() -> bytes:
    """Return the research-export pseudonymisation key; production refuses a missing one."""
    return require_privacy_hmac_key("research exports", _DEVELOPMENT_ONLY_HMAC_KEY)


_HIPAA_IDENTIFIERS = (
    "name",
    "first_name",
    "last_name",
    "email",
    "email_address",
    "phone",
    "phone_number",
    "telephone",
    "address",
    "street",
    "city",
    "zip",
    "postal_code",
    "ssn",
    "social_security",
    "medical_record",
    "mrn",
    "health_plan",
    "insurance",
    "account_number",
    "certificate",
    "license",
    "vehicle_id",
    "vin",
    "device_id",
    "serial_number",
    "ip_address",
    "mac_address",
    "url",
    "uri",
    "biometric_id",
    "photo",
    "image",
    "dob",
    "date_of_birth",
    "birth_date",
)

_DATA_DICTIONARY: dict[str, dict[str, dict[str, str]]] = {
    "sessions": {
        "session_id": {"type": "string", "description": "Session identifier"},
        "participant_id": {
            "type": "string",
            "description": "Participant identifier, pseudonymized when requested",
        },
        "start_time": {"type": "datetime", "description": "Session start time"},
        "end_time": {"type": "datetime", "description": "Session end time"},
        "duration_seconds": {"type": "float", "description": "Session duration"},
        "protocol_id": {"type": "string", "description": "Protocol identifier"},
        "beat_frequency": {"type": "float", "description": "Beat frequency in hertz"},
        "carrier_frequency": {
            "type": "float",
            "description": "Carrier frequency in hertz",
        },
    },
    "questionnaires": {
        "response_id": {"type": "string", "description": "Response identifier"},
        "participant_id": {"type": "string", "description": "Participant identifier"},
        "session_id": {"type": "string", "description": "Associated session identifier"},
        "questionnaire_id": {
            "type": "string",
            "description": "Questionnaire template identifier",
        },
        "timing": {"type": "string", "description": "Assessment timing"},
        "timestamp": {"type": "datetime", "description": "Submission timestamp"},
        "response_value": {"type": "mixed", "description": "Participant response"},
    },
    "eeg": {
        "timestamp": {"type": "float", "description": "Sample timestamp"},
        "channel": {"type": "string", "description": "EEG channel name"},
        "voltage": {"type": "float", "description": "Voltage in microvolts"},
        "quality": {"type": "float", "description": "Signal quality"},
        "delta_power": {"type": "float", "description": "Delta-band power"},
        "theta_power": {"type": "float", "description": "Theta-band power"},
        "alpha_power": {"type": "float", "description": "Alpha-band power"},
        "beta_power": {"type": "float", "description": "Beta-band power"},
        "gamma_power": {"type": "float", "description": "Gamma-band power"},
    },
    "biometrics": {
        "timestamp": {"type": "datetime", "description": "Measurement timestamp"},
        "heart_rate": {"type": "float", "description": "Heart rate in BPM"},
        "hrv_rmssd": {"type": "float", "description": "RMSSD in milliseconds"},
        "hrv_sdnn": {"type": "float", "description": "SDNN in milliseconds"},
        "stress_index": {"type": "float", "description": "Stress score"},
        "coherence": {"type": "float", "description": "Coherence score"},
    },
    "effectiveness": {
        "session_id": {"type": "string", "description": "Associated session identifier"},
        "overall_score": {"type": "float", "description": "Composite score"},
        "biometric_score": {"type": "float", "description": "Biometric contribution"},
        "subjective_score": {"type": "float", "description": "Self-report contribution"},
        "entrainment_score": {"type": "float", "description": "Entrainment contribution"},
        "engagement_score": {"type": "float", "description": "Engagement contribution"},
    },
    "audio_params": {
        "preset_id": {"type": "string", "description": "Preset identifier"},
        "carrier_frequency": {"type": "float", "description": "Carrier frequency"},
        "beat_frequency": {"type": "float", "description": "Beat frequency"},
        "modulation_depth": {"type": "float", "description": "Modulation depth"},
        "volume": {"type": "float", "description": "Relative output volume"},
    },
}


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


class ConsentStatus(StrEnum):
    """State of a participant's recorded consent to a study."""

    NOT_REQUESTED = "not_requested"
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


class DeidentificationLevel(StrEnum):
    """How far an export is de-identified: not, ids pseudonymised, or also identifiers dropped."""

    NONE = "none"
    PSEUDONYMIZED = "pseudonymized"
    FULL = "full"


@dataclass
class ConsentRecord:
    """A participant's consent to a study: version, status, dates, consent types, metadata."""

    participant_id: str
    study_id: str
    consent_version: str
    status: ConsentStatus
    granted_date: datetime | None = None
    withdrawn_date: datetime | None = None
    consent_types: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return the record in its wire shape, dates in ISO 8601."""
        return {
            "participant_id": self.participant_id,
            "study_id": self.study_id,
            "consent_version": self.consent_version,
            "status": self.status.value,
            "granted_date": _iso(self.granted_date),
            "withdrawn_date": _iso(self.withdrawn_date),
            "consent_types": list(self.consent_types),
            "metadata": dict(self.metadata),
        }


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


@dataclass
class AuditLogEntry:
    """One audited action: who, when, which data types and participants, with details."""

    timestamp: datetime
    action: str
    user_id: str
    data_types: list[str]
    participant_ids: list[str]
    export_format: str | None = None
    deidentification_level: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return the entry in its wire shape."""
        return {
            "timestamp": _iso(self.timestamp),
            "action": self.action,
            "user_id": self.user_id,
            "data_types": list(self.data_types),
            "participant_ids": list(self.participant_ids),
            "export_format": self.export_format,
            "deidentification_level": self.deidentification_level,
            "details": dict(self.details),
        }


class DataDictionary:
    """The variables an export can contain, per data type, with their types and meanings."""

    @classmethod
    def generate(cls, data_types: list[DataType]) -> dict[str, Any]:
        """Return an independent copy of the selected variables, or every type for ALL."""
        if DataType.ALL in data_types:
            selected = _DATA_DICTIONARY
        else:
            selected = {
                item.value: _DATA_DICTIONARY[item.value]
                for item in data_types
                if item.value in _DATA_DICTIONARY
            }
        variables = {
            kind: {name: details.copy() for name, details in fields.items()}
            for kind, fields in selected.items()
        }
        return {
            "title": "Fluctara Research Data Dictionary",
            "version": "1.0",
            "generated": _iso(_now()),
            "variables": variables,
        }

    @classmethod
    def to_csv(cls, data_types: list[DataType]) -> str:
        """Return the dictionary as CSV, commas in descriptions replaced by semicolons."""
        dictionary = cls.generate(data_types)
        output: list[str] = [
            "Data Type,Variable Name,Type,Description",
        ]
        for data_type, variables in dictionary["variables"].items():
            for variable_name, metadata in variables.items():
                row = [
                    data_type,
                    variable_name,
                    metadata.get("type", ""),
                    metadata.get("description", "").replace(",", ";"),
                ]
                output.append(",".join(row))
        return "\n".join(output) + "\n"


class Deidentifier:
    """Replaces participant ids with keyed pseudonyms and, at the full level, drops identifiers."""

    def __init__(self, key: bytes | None = None) -> None:
        """Key the pseudonyms with ``key``, else the configured privacy key.

        Without either, a fixed development key is used outside production.

        Parameters
        ----------
        key : bytes | None
            Key for pseudonymous record identifiers.

        Notes
        -----
        ``RuntimeError`` — In production, when neither is given and
        ``FLUCTARA_PRIVACY_HMAC_KEY`` is unset or shorter than 32 bytes.
        """
        self._key = key or _default_hmac_key()
        self._id_mapping: dict[str, str] = {}

    def pseudonymize_id(self, original_id: str, prefix: str = "SUB") -> str:
        """Return ``<prefix>_`` and the first 8 hex digits of the id's HMAC-SHA256.

        The first pseudonym given for an id is reused, whatever ``prefix`` a later call passes.
        """
        cached = self._id_mapping.get(original_id)
        if cached is not None:
            return cached
        digest = hmac.new(self._key, original_id.encode(), hashlib.sha256).hexdigest()
        pseudonym = f"{prefix}_{digest[:8].upper()}"
        self._id_mapping[original_id] = pseudonym
        return pseudonym

    def deidentify_record(
        self,
        record: dict[str, Any],
        level: DeidentificationLevel,
    ) -> dict[str, Any]:
        """Return a copy with ``participant_id``/``user_id``/``subject_id`` pseudonymised.

        At ``FULL`` also drop every field whose name contains a listed identifier (name, email,
        phone, …) and move dates to the first of the month at midnight. Keep flags
        and numeric readings known to any table. ``NONE`` copies the record.
        """
        return self._deidentify_record(record, level, ALL_MEASUREMENTS)

    def deidentify_table(
        self,
        data_type: str,
        records: list[dict[str, Any]],
        level: DeidentificationLevel,
    ) -> list[dict[str, Any]]:
        """Apply the requested level using only measurements declared for this table."""
        measurements = measurement_fields(data_type)
        return [self._deidentify_record(record, level, measurements) for record in records]

    def _deidentify_record(
        self,
        record: dict[str, Any],
        level: DeidentificationLevel,
        measurements: frozenset[str],
    ) -> dict[str, Any]:
        """Pseudonymise participants and check direct identifiers before keeping readings."""
        if level is DeidentificationLevel.NONE:
            return dict(record)

        result: dict[str, Any] = {}
        for key, value in record.items():
            normalised_key = key.lower()
            current = value
            if normalised_key in PARTICIPANT_FIELDS and value is not None and value != "":
                current = self.pseudonymize_id(str(value))
            if level is DeidentificationLevel.FULL and self._should_remove_field(normalised_key):
                continue
            if level is DeidentificationLevel.FULL and not keep_scalar(
                normalised_key, current, measurements
            ):
                current = self._generalize_datetime(current)
            result[key] = current
        return result

    def _generalize_datetime(self, value: Any) -> Any:
        """Reduce a recognized date to the start of its month."""
        parsed = _parse_datetime(value)
        if parsed is None:
            return value
        return parsed.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()

    def _should_remove_field(self, normalized_key: str) -> bool:
        """Check the normalized field name for a direct identifier."""
        return any(identifier in normalized_key for identifier in _HIPAA_IDENTIFIERS)


class ConsentManager:
    """Consent records in memory, one per participant and study."""

    def __init__(self) -> None:
        """Start with no records."""
        self._records: dict[tuple[str, str], ConsentRecord] = {}

    def record_consent(
        self,
        participant_id: str,
        study_id: str,
        consent_version: str,
        consent_types: list[str],
        metadata: dict[str, Any] | None = None,
    ) -> ConsentRecord:
        """Record granted consent, replacing any earlier record for the participant and study."""
        record = ConsentRecord(
            participant_id=participant_id,
            study_id=study_id,
            consent_version=consent_version,
            status=ConsentStatus.GRANTED,
            granted_date=_now(),
            consent_types=list(consent_types),
            metadata=dict(metadata or {}),
        )
        self._records[participant_id, study_id] = record
        return record

    def withdraw_consent(
        self,
        participant_id: str,
        study_id: str,
        reason: str | None = None,
    ) -> ConsentRecord | None:
        """Mark the consent withdrawn (keeping ``reason``); ``None`` when there is no record."""
        record = self._records.get((participant_id, study_id))
        if record is None:
            return None
        record.status = ConsentStatus.WITHDRAWN
        record.withdrawn_date = _now()
        if reason:
            record.metadata["withdrawal_reason"] = reason
        return record

    def check_consent(
        self,
        participant_id: str,
        study_id: str,
        consent_type: str | None = None,
    ) -> tuple[bool, ConsentRecord | None]:
        """Return whether consent is granted (for ``consent_type`` if given) and the record."""
        record = self._records.get((participant_id, study_id))
        if record is None:
            return False, None
        if record.status is not ConsentStatus.GRANTED:
            return False, record
        if consent_type and consent_type not in record.consent_types:
            return False, record
        return True, record

    def get_consented_participants(
        self,
        study_id: str,
        consent_type: str | None = None,
    ) -> list[str]:
        """Return, sorted, the participants with granted consent to the study (and the type)."""
        participants: list[str] = []
        for record in self._records.values():
            if record.study_id != study_id or record.status is not ConsentStatus.GRANTED:
                continue
            if consent_type is not None and consent_type not in record.consent_types:
                continue
            participants.append(record.participant_id)
        participants.sort()
        return participants

    def withdrawn_participants(self, study_id: str | None = None) -> set[str]:
        """Return the participants whose consent is withdrawn: to ``study_id``, or to any study.

        Ids are compared without surrounding spaces; a blank ``study_id`` counts as none, and
        a withdrawal recorded without a study applies to every study.
        """
        scope = (study_id or "").strip()
        return {
            record.participant_id.strip()
            for record in self._records.values()
            if record.status is ConsentStatus.WITHDRAWN
            and (not scope or record.study_id.strip() in ("", scope))
        }


class ResearchExportCompatibilityService:
    """An account's research export tool: de-identified exports, consent records, audit log.

    Exports are built from the data the caller sends and handed back as a zip archive; no
    file outlives the call. A participant whose recorded consent is withdrawn is left out of
    every export (see :meth:`export_data`).
    """

    def __init__(self, base_dir: Path | None = None) -> None:
        """Build each export in a directory under ``base_dir`` (default: the system temp)."""
        self._base_dir = base_dir
        self.consent_manager = ConsentManager()
        self.deidentifier = Deidentifier()
        self._audit_log: list[AuditLogEntry] = []

    def get_export_formats(self) -> list[dict[str, str]]:
        """List CSV, JSON and BIDS (``excel`` is accepted but written as CSV, so not listed)."""
        return [
            {
                "id": ExportFormat.CSV.value,
                "name": "CSV",
                "description": "Comma-separated values",
            },
            {
                "id": ExportFormat.JSON.value,
                "name": "JSON",
                "description": "JavaScript Object Notation",
            },
            {
                "id": ExportFormat.BIDS.value,
                "name": "BIDS",
                "description": "Brain Imaging Data Structure",
            },
        ]

    def get_data_types(self) -> list[dict[str, str]]:
        """List every data type with a readable name."""
        return [
            {"id": item.value, "name": item.value.replace("_", " ").title()} for item in DataType
        ]

    def get_deidentification_levels(self) -> list[dict[str, str]]:
        """List the three de-identification levels with what each does."""
        return [
            {
                "id": DeidentificationLevel.NONE.value,
                "name": "None",
                "description": "Full data with identifiers",
            },
            {
                "id": DeidentificationLevel.PSEUDONYMIZED.value,
                "name": "Pseudonymized",
                "description": "Identifiers replaced with stable study IDs",
            },
            {
                "id": DeidentificationLevel.FULL.value,
                "name": "Full",
                "description": (
                    "Direct identifiers removed, dates reduced to the first of the month, "
                    "declared measurements and flags retained"
                ),
            },
        ]

    def export_data(
        self,
        config: ExportConfig,
        data: dict[str, list[dict[str, Any]]],
        user_id: str = "system",
    ) -> dict[str, Any]:
        """Build an export of ``data`` and return it as a zip archive with its summary.

        The data is selected by type, date range and participant, de-identified, written in
        the format (with the data dictionary if configured) inside a directory made for this
        call, and audited under ``user_id``. The result carries the archive bytes
        (``archive``), its file name, the member names (``files``), the record counts and the
        configuration; ``compress=False`` stores the members uncompressed. The directory is
        removed before returning, also when writing fails.

        Records naming a participant whose consent is withdrawn are withheld before
        de-identification: withdrawn from ``config.study_id`` when it is set, from any study
        when it is not or is blank (the records do not say which study they belong to). A key
        names a participant in any letter case, as for de-identification. Their number is
        ``withheld_records`` and the audit entry lists the participants; recording the
        participant's consent again lets the records through.

        Set ``participant_ids`` to None to omit the participant filter. An explicit
        empty list or blank ID raises :class:`ResearchExportRefusal` before creating an archive
        or audit entry. The same exception applies to a data key outside
        :data:`RECORD_TYPES`: the keys name the export's files, so nothing else may reach a path.
        """
        if config.participant_ids is not None and (
            not config.participant_ids or any(not item.strip() for item in config.participant_ids)
        ):
            raise ResearchExportRefusal("participant_ids must contain nonblank IDs")
        if any(key not in RECORD_TYPES for key in data):
            raise ResearchExportRefusal(
                f"data keys must be among: {', '.join(sorted(RECORD_TYPES))}"
            )
        selected = self._select_data_types(data, config.data_types)
        filtered = self._filter_data_by_date(selected, config)
        if config.participant_ids is not None:
            filtered = self._filter_data_by_participants(filtered, config.participant_ids)
        withdrawn_ids = self.consent_manager.withdrawn_participants(config.study_id)
        filtered, withheld_records, withheld_participants = self._withhold_participants(
            filtered, withdrawn_ids
        )
        deidentified = self._deidentify_data(filtered, config.deidentification_level)

        export_name = (
            f"fluctara_research_export_{_now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        )
        if self._base_dir is not None:
            self._base_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix="fluctara-research-export-", dir=self._base_dir
        ) as workdir:
            export_path = Path(workdir) / export_name
            export_path.mkdir()

            if config.format is ExportFormat.JSON:
                result = self._export_json(deidentified, export_path, config)
            elif config.format is ExportFormat.BIDS:
                result = self._export_bids(
                    deidentified,
                    export_path,
                    config,
                    source=filtered,
                    withdrawn_ids=withdrawn_ids,
                )
            else:
                result = self._export_csv(deidentified, export_path, config)
                if config.format is ExportFormat.EXCEL:
                    result["format"] = ExportFormat.EXCEL.value
                    result["excel_backend"] = "csv_fallback"

            if config.include_data_dictionary:
                dictionary_paths = self._write_data_dictionary(export_path, config.data_types)
                result["files"].extend(
                    [str(dictionary_paths["json"]), str(dictionary_paths["csv"])]
                )
                result["data_dictionary"] = dictionary_paths["json"].name
                result["data_dictionary_csv"] = dictionary_paths["csv"].name

            result["archive"] = self._archive(
                export_path, result["files"], compress=config.compress
            )
            result["files"] = [
                Path(path).relative_to(export_path).as_posix() for path in result["files"]
            ]
        del result["directory"]
        result["archive_name"] = f"{export_name}.zip"
        result["compressed"] = config.compress
        result["withheld_records"] = withheld_records
        result["config"] = config.delivery_options()
        self._log_audit(
            action="export_data",
            user_id=user_id,
            data_types=[item.value for item in config.data_types],
            participant_ids=list(config.participant_ids or []),
            export_format=config.format.value,
            deidentification_level=config.deidentification_level.value,
            details={
                "record_counts": dict(result["record_counts"]),
                "study_id": config.study_id,
                "withheld_records": withheld_records,
                "withheld_participants": withheld_participants,
            },
        )
        return result

    def get_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return the last ``limit`` audit entries, oldest first."""
        return [entry.to_dict() for entry in self._audit_log[-limit:]]

    def record_consent(
        self,
        participant_id: str,
        study_id: str,
        consent_version: str,
        consent_types: list[str],
        metadata: dict[str, Any] | None = None,
    ) -> ConsentRecord:
        """Record granted consent and audit it under the participant's id."""
        record = self.consent_manager.record_consent(
            participant_id=participant_id,
            study_id=study_id,
            consent_version=consent_version,
            consent_types=consent_types,
            metadata=metadata,
        )
        self._log_audit(
            action="record_consent",
            user_id=participant_id,
            data_types=[],
            participant_ids=[participant_id],
            details={"study_id": study_id, "consent_types": list(consent_types)},
        )
        return record

    def withdraw_consent(
        self,
        participant_id: str,
        study_id: str,
        reason: str | None = None,
    ) -> ConsentRecord | None:
        """Withdraw consent and audit it; ``None`` when there is no record."""
        record = self.consent_manager.withdraw_consent(participant_id, study_id, reason)
        if record is not None:
            self._log_audit(
                action="withdraw_consent",
                user_id=participant_id,
                data_types=[],
                participant_ids=[participant_id],
                details={"study_id": study_id, "reason": reason},
            )
        return record

    def _select_data_types(
        self,
        data: dict[str, list[dict[str, Any]]],
        requested_types: list[DataType],
    ) -> dict[str, list[dict[str, Any]]]:
        """Copy rows for the requested types, including empty sets for absent types."""
        if DataType.ALL in requested_types:
            return {key: [dict(record) for record in records] for key, records in data.items()}
        selected: dict[str, list[dict[str, Any]]] = {}
        for requested in requested_types:
            selected[requested.value] = [dict(record) for record in data.get(requested.value, [])]
        return selected

    def _filter_data_by_date(
        self,
        data: dict[str, list[dict[str, Any]]],
        config: ExportConfig,
    ) -> dict[str, list[dict[str, Any]]]:
        """Keep undated rows and rows inside the inclusive time range."""
        if config.date_range_start is None and config.date_range_end is None:
            return data
        filtered: dict[str, list[dict[str, Any]]] = {}
        for data_type, records in data.items():
            filtered_records: list[dict[str, Any]] = []
            for record in records:
                timestamp = self._extract_timestamp(record)
                if timestamp is not None:
                    if config.date_range_start and timestamp < config.date_range_start:
                        continue
                    if config.date_range_end and timestamp > config.date_range_end:
                        continue
                filtered_records.append(record)
            filtered[data_type] = filtered_records
        return filtered

    def _filter_data_by_participants(
        self,
        data: dict[str, list[dict[str, Any]]],
        participant_ids: list[str],
    ) -> dict[str, list[dict[str, Any]]]:
        """Require at least one participant and keep every named ID inside the selection."""
        allowed = {item.strip() for item in participant_ids}
        return {
            data_type: [
                record
                for record in records
                if (named := _named_participants(record)) and named <= allowed
            ]
            for data_type, records in data.items()
        }

    @staticmethod
    def _withhold_participants(
        data: dict[str, list[dict[str, Any]]],
        withheld_ids: set[str],
    ) -> tuple[dict[str, list[dict[str, Any]]], int, list[str]]:
        """Drop the records naming any of ``withheld_ids``.

        Returns the remaining data, the number of records dropped and, sorted, the withheld
        participants that had records.
        """
        if not withheld_ids:
            return data, 0, []
        kept: dict[str, list[dict[str, Any]]] = {}
        dropped = 0
        matched: set[str] = set()
        for data_type, records in data.items():
            kept[data_type] = []
            for record in records:
                named = _named_participants(record) & withheld_ids
                if named:
                    dropped += 1
                    matched |= named
                else:
                    kept[data_type].append(record)
        return kept, dropped, sorted(matched)

    def _extract_timestamp(self, record: dict[str, Any]) -> datetime | None:
        """Return the first readable timestamp in field priority order."""
        for field_name in TIME_FIELDS:
            parsed = _parse_datetime(record.get(field_name))
            if parsed is not None:
                return parsed
        return None

    def _deidentify_data(
        self,
        data: dict[str, list[dict[str, Any]]],
        level: DeidentificationLevel,
    ) -> dict[str, list[dict[str, Any]]]:
        """Apply the requested privacy level to each selected record."""
        if level is DeidentificationLevel.NONE:
            return data
        return {
            data_type: self.deidentifier.deidentify_table(data_type, records, level)
            for data_type, records in data.items()
        }

    def _export_csv(
        self,
        data: dict[str, list[dict[str, Any]]],
        export_path: Path,
        config: ExportConfig,
    ) -> dict[str, Any]:
        """Write the selected tables and optional metadata and return the file summary."""
        files: list[str] = []
        for data_type, records in data.items():
            if not records:
                continue
            field_names = sorted({key for record in records for key in record})
            file_path = export_path / f"{data_type}.csv"
            self._contained(export_path, file_path)
            with file_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=field_names, extrasaction="ignore")
                writer.writeheader()
                for record in records:
                    writer.writerow({key: _stringify_cell(record.get(key)) for key in field_names})
            files.append(str(file_path))

        if config.include_metadata:
            metadata_path = export_path / "export_metadata.json"
            metadata_path.write_text(
                json.dumps(
                    {
                        "export_timestamp": _iso(_now()),
                        "format": ExportFormat.CSV.value,
                        "config": config.delivery_options(),
                        "record_counts": self._record_counts(data),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            files.append(str(metadata_path))

        return {
            "format": ExportFormat.CSV.value,
            "directory": str(export_path),
            "files": files,
            "record_counts": self._record_counts(data),
        }

    def _export_json(
        self,
        data: dict[str, list[dict[str, Any]]],
        export_path: Path,
        config: ExportConfig,
    ) -> dict[str, Any]:
        """Write records and configuration to data.json and return the file summary."""
        file_path = export_path / "data.json"
        file_path.write_text(
            json.dumps(
                {
                    "export_timestamp": _iso(_now()),
                    "format": ExportFormat.JSON.value,
                    "config": config.delivery_options(),
                    "data": data,
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        return {
            "format": ExportFormat.JSON.value,
            "directory": str(export_path),
            "files": [str(file_path)],
            "record_counts": self._record_counts(data),
        }

    def _export_bids(
        self,
        data: dict[str, list[dict[str, Any]]],
        export_path: Path,
        config: ExportConfig,
        *,
        source: dict[str, list[dict[str, Any]]] | None = None,
        withdrawn_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Export EEG rows as a validated BIDS-EEG v1.9.0 dataset, or write a dataset shell.

        ``data`` holds the de-identified rows that are published, and ``source`` the same
        consented rows before de-identification. The source rows supply only participant
        ids (for the consent check and the pseudonym) and sample times; everything written
        comes from ``data``. Without EEG rows only the dataset description and participants
        are written.

        Parameters
        ----------
        data : dict[str, list[dict[str, Any]]]
            Fields supplied for the record.
        export_path : Path
            Destination of the BIDS dataset.
        config : ExportConfig
            Configuration for this run.
        source : dict[str, list[dict[str, Any]]] | None
            Origin of the supplied record.
        withdrawn_ids : set[str] | None
            Participants whose records must be excluded from the export.

        Returns
        -------
        dict[str, Any]
            Export outcome and dataset information.

        Raises
        ------
        ResearchExportRefusal
            When the EEG rows cannot become faithful recordings, two participants would
            share a subject label, no recording holds consent, or the staged dataset fails
            validation.
        """
        from fluctara.clinicalvalidation.research_export_bids import (
            BidsConversionError,
            bids_recordings_from_rows,
        )
        from fluctara.research.bids_export import export_bids_eeg_dataset
        from fluctara.research.bids_model import (
            BidsExportPolicy,
            ExportPrivacyClassification,
            ResearchConsentError,
        )

        shown_eeg = data.get("eeg", [])
        if shown_eeg:
            source_eeg = (source if source is not None else data).get("eeg", [])
            withdrawn = set(withdrawn_ids or ())
            identified = config.deidentification_level is DeidentificationLevel.NONE
            policy = BidsExportPolicy(
                study_name=f"Fluctara Research Export {_now().strftime('%Y-%m-%d')}",
                classification=(
                    ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED
                    if identified
                    else ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
                ),
            )
            try:
                recordings, ages = bids_recordings_from_rows(source_eeg, shown_eeg)
                manifest = export_bids_eeg_dataset(
                    recordings,
                    export_path,
                    policy=policy,
                    consent_checker=lambda pid: pid.strip() not in withdrawn,
                    telemetry_format="jsonl",
                    allow_replace=True,
                    pseudonymise_subjects=not identified,
                    participant_ages=ages or None,
                    extra_bidsignore=(
                        ("data_dictionary.json", "data_dictionary.csv")
                        if config.include_data_dictionary
                        else ()
                    ),
                )
            except (BidsConversionError, ResearchConsentError) as exc:
                raise ResearchExportRefusal(str(exc)) from exc
            except ValueError as exc:
                # Validator reports can contain file paths and private identifiers.
                raise ResearchExportRefusal(
                    refusal_detail(exc, "The EEG dataset failed BIDS validation.")
                ) from exc
            return {
                "format": ExportFormat.BIDS.value,
                "directory": str(export_path),
                "files": [str(export_path / rel) for rel in manifest.files],
                "record_counts": self._record_counts(data),
            }

        # Non-EEG (or all-withdrawn EEG) BIDS dataset shell
        files = []
        description_path = export_path / "dataset_description.json"
        description_path.write_text(
            json.dumps(
                {
                    "Name": f"Fluctara Research Export {_now().strftime('%Y-%m-%d')}",
                    "BIDSVersion": "1.9.0",
                    "DatasetType": "raw",
                    "License": "AGPL-3.0-or-later",
                    "Authors": ["Fluctara Research Export"],
                    "GeneratedBy": [{"Name": "Fluctara", "Version": "compat-research-export"}],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        files.append(str(description_path))

        participants = self._collect_participants(data)
        if participants:
            participants_path = export_path / "participants.tsv"
            with participants_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["participant_id", "age"])
                for participant_id, age in participants:
                    safe = "".join(ch for ch in participant_id if ch.isascii() and ch.isalnum())
                    writer.writerow([f"sub-{safe or '001'}", age or "n/a"])
            files.append(str(participants_path))

        return {
            "format": ExportFormat.BIDS.value,
            "directory": str(export_path),
            "files": files,
            "record_counts": self._record_counts(data),
        }

    def _write_data_dictionary(
        self,
        export_path: Path,
        data_types: list[DataType],
    ) -> dict[str, Path]:
        """Write JSON and CSV dictionaries and return both paths."""
        json_path = export_path / "data_dictionary.json"
        json_path.write_text(
            json.dumps(DataDictionary.generate(data_types), indent=2),
            encoding="utf-8",
        )
        csv_path = export_path / "data_dictionary.csv"
        csv_path.write_text(DataDictionary.to_csv(data_types), encoding="utf-8")
        return {"json": json_path, "csv": csv_path}

    def _archive(self, export_path: Path, files: list[str], *, compress: bool) -> bytes:
        """Zip the existing ``files`` under their paths below ``export_path``, in memory."""
        buffer = io.BytesIO()
        method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        root = export_path.resolve()
        with zipfile.ZipFile(buffer, "w", method) as archive:
            for file_path in files:
                path = self._contained(export_path, Path(file_path))
                if not path.exists():
                    continue
                archive.write(path, path.relative_to(root).as_posix())
        return buffer.getvalue()

    @staticmethod
    def _contained(export_path: Path, path: Path) -> Path:
        """Return ``path`` resolved if it lies inside ``export_path``, else ``RuntimeError``."""
        resolved = path.resolve()
        if not resolved.is_relative_to(export_path.resolve()):
            raise RuntimeError("research export file outside its directory")
        return resolved

    def _record_counts(
        self,
        data: dict[str, list[dict[str, Any]]],
    ) -> dict[str, int]:
        """Count retained records by data type."""
        return {data_type: len(records) for data_type, records in data.items()}

    def _collect_participants(
        self,
        data: dict[str, list[dict[str, Any]]],
    ) -> list[tuple[str, Any]]:
        """Pair each participant with the first reported age in ID order."""
        participants: dict[str, Any] = {}
        for records in data.values():
            for record in records:
                participant_id = record.get("participant_id") or record.get("user_id")
                if not participant_id:
                    continue
                participants.setdefault(str(participant_id), record.get("age"))
        return sorted(participants.items())

    def _log_audit(
        self,
        action: str,
        user_id: str,
        data_types: list[str],
        participant_ids: list[str],
        export_format: str | None = None,
        deidentification_level: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Append a timestamped entry describing a consent change or export."""
        self._audit_log.append(
            AuditLogEntry(
                timestamp=_now(),
                action=action,
                user_id=user_id,
                data_types=list(data_types),
                participant_ids=list(participant_ids),
                export_format=export_format,
                deidentification_level=deidentification_level,
                details=dict(details or {}),
            )
        )


_SYSTEM_KEY = "__system__"
_SERVICE_REGISTRY_LOCK = Lock()
_services: dict[str, ResearchExportCompatibilityService] = {}


def get_research_export_compat_service(
    user_id: str | None = None,
) -> ResearchExportCompatibilityService:
    """Return the export service isolated to one account.

    Each authenticated account owns a private service instance — its own
    consent store, audit log and pseudonym mapping — so no account can read,
    mutate or enumerate another account's consent records or read another
    account's audit trail. ``user_id=None`` selects the shared internal
    service for non-request callers (the static reference lookups carry no
    per-user state).
    """
    key = user_id if user_id is not None else _SYSTEM_KEY
    with _SERVICE_REGISTRY_LOCK:
        service = _services.get(key)
        if service is None:
            service = ResearchExportCompatibilityService()
            _services[key] = service
        return service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s isolated process-memory research-export service instance."""
    with _SERVICE_REGISTRY_LOCK:
        return int(_services.pop(user_id, None) is not None)
