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

from fluctara.clinicalvalidation.export import BIDSMetadata
from fluctara.config import require_privacy_hmac_key


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat()


def _parse_datetime(value: Any) -> datetime | None:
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
        """Return the dictionary of the requested types (all of them for ``ALL``)."""
        variables: dict[str, dict[str, dict[str, str]]] = {}
        if DataType.ALL in data_types:
            variables = dict(_DATA_DICTIONARY)
        else:
            for data_type in data_types:
                entry = _DATA_DICTIONARY.get(data_type.value)
                if entry is not None:
                    variables[data_type.value] = entry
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

        Raises
        ------
        RuntimeError
            In production, when neither is given and ``FLUCTARA_PRIVACY_HMAC_KEY`` is unset
            or shorter than 32 bytes.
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
        phone, …) and move every date to the first of its month at midnight; ``NONE`` copies.
        """
        if level is DeidentificationLevel.NONE:
            return dict(record)

        result: dict[str, Any] = {}
        for key, value in record.items():
            normalized_key = key.lower()
            current = value
            if normalized_key in {"participant_id", "user_id", "subject_id"} and value:
                current = self.pseudonymize_id(str(value))
            if level is DeidentificationLevel.FULL and self._should_remove_field(normalized_key):
                continue
            if level is DeidentificationLevel.FULL:
                current = self._generalize_datetime(current)
            result[key] = current
        return result

    def _generalize_datetime(self, value: Any) -> Any:
        parsed = _parse_datetime(value)
        if parsed is None:
            return value
        return parsed.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()

    def _should_remove_field(self, normalized_key: str) -> bool:
        return any(identifier in normalized_key for identifier in _HIPAA_IDENTIFIERS)


class ConsentManager:
    """Consent records in memory, one per participant and study."""

    def __init__(self) -> None:
        """Start with no records."""
        self._records: dict[str, ConsentRecord] = {}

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
        self._records[self._key(participant_id, study_id)] = record
        return record

    def withdraw_consent(
        self,
        participant_id: str,
        study_id: str,
        reason: str | None = None,
    ) -> ConsentRecord | None:
        """Mark the consent withdrawn (keeping ``reason``); ``None`` when there is no record."""
        record = self._records.get(self._key(participant_id, study_id))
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
        record = self._records.get(self._key(participant_id, study_id))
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

    @staticmethod
    def _key(participant_id: str, study_id: str) -> str:
        return f"{participant_id}:{study_id}"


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
                "description": "Direct identifiers removed and dates generalized",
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

        Raises :class:`ResearchExportRefusal` when ``data`` has a key outside
        :data:`RECORD_TYPES`: the keys name the export's files, so nothing else may reach a path.
        """
        if any(key not in RECORD_TYPES for key in data):
            raise ResearchExportRefusal(
                f"data keys must be among: {', '.join(sorted(RECORD_TYPES))}"
            )
        selected = self._select_data_types(data, config.data_types)
        filtered = self._filter_data_by_date(selected, config)
        if config.participant_ids:
            filtered = self._filter_data_by_participants(filtered, config.participant_ids)
        filtered, withheld_records, withheld_participants = self._withhold_participants(
            filtered, self.consent_manager.withdrawn_participants(config.study_id)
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
                result = self._export_bids(deidentified, export_path, config)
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
        result["config"] = config.to_dict()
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
        filtered: dict[str, list[dict[str, Any]]] = {}
        allowed = set(participant_ids)
        for data_type, records in data.items():
            filtered[data_type] = [
                record
                for record in records
                if record.get("participant_id") in allowed
                or record.get("user_id") in allowed
                or record.get("subject_id") in allowed
            ]
        return filtered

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
        for field_name in (
            "timestamp",
            "start_time",
            "end_time",
            "created_at",
            "recorded_at",
            "date",
        ):
            parsed = _parse_datetime(record.get(field_name))
            if parsed is not None:
                return parsed
        return None

    def _deidentify_data(
        self,
        data: dict[str, list[dict[str, Any]]],
        level: DeidentificationLevel,
    ) -> dict[str, list[dict[str, Any]]]:
        if level is DeidentificationLevel.NONE:
            return data
        return {
            data_type: [self.deidentifier.deidentify_record(record, level) for record in records]
            for data_type, records in data.items()
        }

    def _export_csv(
        self,
        data: dict[str, list[dict[str, Any]]],
        export_path: Path,
        config: ExportConfig,
    ) -> dict[str, Any]:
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
                        "config": config.to_dict(),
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
        file_path = export_path / "data.json"
        file_path.write_text(
            json.dumps(
                {
                    "export_timestamp": _iso(_now()),
                    "format": ExportFormat.JSON.value,
                    "config": config.to_dict(),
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
    ) -> dict[str, Any]:
        files: list[str] = []
        description_path = export_path / "dataset_description.json"
        description_path.write_text(
            json.dumps(
                {
                    "Name": f"Fluctara Research Export {_now().strftime('%Y-%m-%d')}",
                    "BIDSVersion": "1.9.0",
                    "DatasetType": "raw",
                    "License": "AGPL-3.0-or-later",
                    "GeneratedBy": [{"Name": "Fluctara", "Version": "compat-research-export"}],
                    "StudyID": config.study_id or "",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        files.append(str(description_path))

        participants = self._collect_participants(data)
        eeg_records = data.get("eeg", [])
        grouped: dict[str, list[dict[str, Any]]] = {}
        for record in eeg_records:
            session_id = str(record.get("session_id", "session"))
            grouped.setdefault(session_id, []).append(record)

        for session_id, records in grouped.items():
            participant_id = self._participant_id(records[0], session_id)
            safe_participant = self._sanitize_for_path(participant_id)
            eeg_dir = export_path / f"sub-{safe_participant}" / "eeg"
            eeg_dir.mkdir(parents=True, exist_ok=True)
            base_name = f"sub-{safe_participant}_task-fluctara"

            eeg_path = eeg_dir / f"{base_name}_eeg.tsv"
            channels = self._collect_channels(records)
            with eeg_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(channels)
                for record in records:
                    writer.writerow(self._channel_row(record, channels))
            files.append(str(eeg_path))

            metadata_path = eeg_dir / f"{base_name}_eeg.json"
            metadata = BIDSMetadata(
                task_name="ccw",
                task_description="CCW Standalone compatibility research export",
                manufacturer=str(records[0].get("device_type", "Fluctara")),
                sampling_frequency=self._estimate_sampling_frequency(records),
                protocol_id=session_id,
                protocol_name=str(records[0].get("protocol_name", "research_export")),
                session_duration_s=self._estimate_duration(records),
            )
            metadata_path.write_text(metadata.to_json(), encoding="utf-8")
            files.append(str(metadata_path))

            channels_path = eeg_dir / f"{base_name}_channels.tsv"
            with channels_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["name", "type", "units", "description"])
                for channel in channels:
                    writer.writerow([channel, "EEG", "uV", f"EEG channel {channel}"])
            files.append(str(channels_path))

            events_path = eeg_dir / f"{base_name}_events.tsv"
            with events_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["onset", "duration", "trial_type", "value"])
                duration = self._estimate_duration(records)
                writer.writerow([0.0, 0.0, "session_start", session_id])
                writer.writerow([duration, 0.0, "session_end", ""])
            files.append(str(events_path))

        if participants:
            participants_path = export_path / "participants.tsv"
            with participants_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["participant_id", "age"])
                for participant_id, age in participants:
                    writer.writerow(
                        [
                            f"sub-{self._sanitize_for_path(participant_id)}",
                            age or "n/a",
                        ]
                    )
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
        return {data_type: len(records) for data_type, records in data.items()}

    def _collect_participants(
        self,
        data: dict[str, list[dict[str, Any]]],
    ) -> list[tuple[str, Any]]:
        participants: dict[str, Any] = {}
        for records in data.values():
            for record in records:
                participant_id = record.get("participant_id") or record.get("user_id")
                if not participant_id:
                    continue
                participants.setdefault(str(participant_id), record.get("age"))
        return sorted(participants.items())

    def _collect_channels(self, records: list[dict[str, Any]]) -> list[str]:
        channels: set[str] = set()
        for record in records:
            nested = record.get("channels")
            if isinstance(nested, dict):
                channels.update(str(name) for name in nested)
                continue
            channel = record.get("channel")
            if channel:
                channels.add(str(channel))
        if not channels:
            channels.add("EEG")
        return sorted(channels)

    def _channel_row(
        self,
        record: dict[str, Any],
        channels: list[str],
    ) -> list[Any]:
        nested = record.get("channels")
        if isinstance(nested, dict):
            return [nested.get(channel, 0.0) for channel in channels]
        channel_name = str(record.get("channel", channels[0]))
        voltage = record.get("voltage", 0.0)
        return [voltage if channel == channel_name else 0.0 for channel in channels]

    def _estimate_sampling_frequency(self, records: list[dict[str, Any]]) -> float:
        timestamps = [
            parsed.timestamp()
            for record in records
            if (parsed := _parse_datetime(record.get("timestamp"))) is not None
        ]
        if len(timestamps) < 2:
            return 256.0
        duration = max(timestamps) - min(timestamps)
        if duration <= 0:
            return 256.0
        return round(len(timestamps) / duration, 3)

    def _estimate_duration(self, records: list[dict[str, Any]]) -> float:
        timestamps = [
            parsed.timestamp()
            for record in records
            if (parsed := _parse_datetime(record.get("timestamp"))) is not None
        ]
        if len(timestamps) >= 2:
            return round(max(timestamps) - min(timestamps), 3)
        duration = records[-1].get("duration_seconds") if records else None
        return float(duration) if duration is not None else 0.0

    def _participant_id(self, record: dict[str, Any], fallback: str) -> str:
        candidate = (
            record.get("participant_id")
            or record.get("user_id")
            or record.get("subject_id")
            or fallback[:8]
        )
        return str(candidate)

    def _sanitize_for_path(self, value: str) -> str:
        return "".join(
            character if character.isalnum() or character in {"_", "-"} else "_"
            for character in value
        )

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
