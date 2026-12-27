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

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

from fluctara.clinicalvalidation.research_export_archive import build_archive
from fluctara.clinicalvalidation.research_export_consent import (
    ConsentManager,
    ConsentRecord,
    ConsentStatus,
)
from fluctara.clinicalvalidation.research_export_dictionary import DataDictionary
from fluctara.clinicalvalidation.research_export_fields import TIME_FIELDS
from fluctara.clinicalvalidation.research_export_model import (
    RECORD_TYPES,
    DataType,
    DeidentificationLevel,
    ExportConfig,
    ExportFormat,
    ResearchExportRefusal,
    _iso,
    _now,
    _parse_datetime,
)
from fluctara.clinicalvalidation.research_export_privacy import (
    PARTICIPANT_FIELDS,
    Deidentifier,
    _named_participants,
)
from fluctara.clinicalvalidation.research_export_privacy import (
    _default_hmac_key as _default_hmac_key,
)

__all__ = [
    "PARTICIPANT_FIELDS",
    "RECORD_TYPES",
    "AuditLogEntry",
    "ConsentManager",
    "ConsentRecord",
    "ConsentStatus",
    "DataDictionary",
    "DataType",
    "DeidentificationLevel",
    "Deidentifier",
    "ExportConfig",
    "ExportFormat",
    "ResearchExportCompatibilityService",
    "ResearchExportRefusal",
    "erase_user_data",
    "get_research_export_compat_service",
]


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

        result = build_archive(
            deidentified,
            config,
            base_dir=self._base_dir,
            source_eeg=filtered.get("eeg", []) if config.format is ExportFormat.BIDS else [],
            withdrawn_ids=withdrawn_ids,
        )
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
