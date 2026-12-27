# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research consent records
"""Record grants and withdrawals for participant and study pairs within one account."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from fluctara.clinicalvalidation.research_export_model import _iso, _now


class ConsentStatus(StrEnum):
    """State of a participant's recorded consent to a study."""

    NOT_REQUESTED = "not_requested"
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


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
