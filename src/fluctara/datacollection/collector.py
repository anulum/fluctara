# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data Collector
"""GDPR-compliant data collection: consent, outcomes, self-reports, research export."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ConsentPurpose(StrEnum):
    """Purposes a subject can consent to for collected data."""

    ANALYTICS = "analytics"
    RESEARCH = "research"
    PERSONALIZATION = "personalization"
    MARKETING = "marketing"
    THIRD_PARTY = "third_party"


class ExportFormat(StrEnum):
    """Formats a data export can be requested in."""

    JSON = "json"
    CSV = "csv"
    FHIR = "fhir"


@dataclass
class ConsentRecord:
    """One grant of consent for one purpose; revocation sets ``revoked_at``."""

    consent_id: str
    user_id: str
    purpose: str
    granted: bool
    granted_at: str
    revoked_at: str | None = None
    ip_address: str = ""
    version: str = "1.0"


@dataclass
class OutcomeRecord:
    """A session's outcome: scores before and after and their difference."""

    outcome_id: str
    user_id: str
    session_id: str
    protocol_id: str
    pre_score: float | None = None
    post_score: float | None = None
    improvement: float | None = None
    self_report: dict[str, Any] = field(default_factory=dict)
    biometrics: dict[str, Any] = field(default_factory=dict)
    recorded_at: str = ""


@dataclass
class SelfReport:
    """A subject's self-report; mood, stress, energy and sleep run 1 to 10, pain 0 to 10."""

    report_id: str
    user_id: str
    session_id: str | None = None
    mood: int | None = None  # 1-10
    stress: int | None = None  # 1-10
    energy: int | None = None  # 1-10
    sleep_quality: int | None = None  # 1-10
    pain_level: int | None = None  # 0-10
    notes: str = ""
    recorded_at: str = ""


class DataCollector:
    """In-memory GDPR data collection: consents, outcomes, self-reports, export/erasure."""

    def __init__(self) -> None:
        """Start with no consents, outcomes or self-reports."""
        self._consents: dict[str, list[ConsentRecord]] = {}
        self._outcomes: dict[str, list[OutcomeRecord]] = {}
        self._reports: dict[str, list[SelfReport]] = {}

    # --- Consent ---

    def grant_consent(self, user_id: str, purpose: str, ip_address: str = "") -> ConsentRecord:
        """Record a new grant of ``purpose`` and return it.

        A repeated grant adds a record; it does not replace the earlier one.
        """
        cid = uuid.uuid4().hex[:12]
        record = ConsentRecord(
            consent_id=cid,
            user_id=user_id,
            purpose=purpose,
            granted=True,
            granted_at=datetime.now(UTC).isoformat(),
            ip_address=ip_address,
        )
        self._consents.setdefault(user_id, []).append(record)
        return record

    def revoke_consent(self, user_id: str, purpose: str) -> bool:
        """Revoke every active grant of ``purpose``; return whether any was active.

        A purpose granted more than once has several active records, and
        :meth:`has_consent` reads the newest. Revoking only the oldest would leave
        the consent in force, so every active grant is revoked, as
        ``ORMDataCollectionStore.revoke_consent_by_purpose`` does.
        """
        revoked_at = datetime.now(UTC).isoformat()
        revoked_any = False
        for c in self._consents.get(user_id, []):
            if c.purpose == purpose and c.granted and not c.revoked_at:
                c.granted = False
                c.revoked_at = revoked_at
                revoked_any = True
        return revoked_any

    def get_consents(self, user_id: str) -> list[dict[str, Any]]:
        """Return every consent record of the subject, granted and revoked, in grant order."""
        return [asdict(c) for c in self._consents.get(user_id, [])]

    def has_consent(self, user_id: str, purpose: str) -> bool:
        """Return whether the subject's newest record for ``purpose`` is granted."""
        for c in reversed(self._consents.get(user_id, [])):
            if c.purpose == purpose:
                return c.granted
        return False

    # --- Outcomes ---

    def record_outcome(
        self,
        user_id: str,
        session_id: str,
        protocol_id: str,
        pre_score: float | None = None,
        post_score: float | None = None,
        biometrics: dict[str, Any] | None = None,
    ) -> OutcomeRecord:
        """Record a session outcome and return it.

        ``improvement`` is ``post_score - pre_score`` when both scores are given, otherwise
        ``None``.
        """
        oid = uuid.uuid4().hex[:12]
        improvement = None
        if pre_score is not None and post_score is not None:
            improvement = post_score - pre_score
        record = OutcomeRecord(
            outcome_id=oid,
            user_id=user_id,
            session_id=session_id,
            protocol_id=protocol_id,
            pre_score=pre_score,
            post_score=post_score,
            improvement=improvement,
            biometrics=biometrics or {},
            recorded_at=datetime.now(UTC).isoformat(),
        )
        self._outcomes.setdefault(user_id, []).append(record)
        return record

    def get_outcomes(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the subject's newest ``limit`` outcomes, oldest first."""
        return [asdict(o) for o in self._outcomes.get(user_id, [])[-limit:]]

    # --- Self Reports ---

    def submit_report(
        self,
        user_id: str,
        session_id: str | None = None,
        mood: int | None = None,
        stress: int | None = None,
        energy: int | None = None,
        sleep_quality: int | None = None,
        pain_level: int | None = None,
        notes: str = "",
    ) -> SelfReport:
        """Record a self-report and return it."""
        rid = uuid.uuid4().hex[:12]
        report = SelfReport(
            report_id=rid,
            user_id=user_id,
            session_id=session_id,
            mood=mood,
            stress=stress,
            energy=energy,
            sleep_quality=sleep_quality,
            pain_level=pain_level,
            notes=notes,
            recorded_at=datetime.now(UTC).isoformat(),
        )
        self._reports.setdefault(user_id, []).append(report)
        return report

    def get_reports(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the subject's newest ``limit`` self-reports, oldest first."""
        return [asdict(r) for r in self._reports.get(user_id, [])[-limit:]]

    # --- Export ---

    def export_user_data(self, user_id: str, fmt: str = "json") -> dict[str, Any]:
        """Return everything held about the subject, labelled with the requested ``fmt``.

        The sections are always plain dictionaries; ``fmt`` is recorded, not applied.
        """
        return {
            "user_id": user_id,
            "format": fmt,
            "exported_at": datetime.now(UTC).isoformat(),
            "consents": self.get_consents(user_id),
            "outcomes": self.get_outcomes(user_id, limit=10000),
            "self_reports": self.get_reports(user_id, limit=10000),
        }

    def delete_user_data(self, user_id: str) -> dict[str, Any]:
        """Erase the subject's consents, outcomes and self-reports; return the counts erased."""
        counts = {
            "consents_deleted": len(self._consents.pop(user_id, [])),
            "outcomes_deleted": len(self._outcomes.pop(user_id, [])),
            "reports_deleted": len(self._reports.pop(user_id, [])),
        }
        return {"user_id": user_id, "deleted_at": datetime.now(UTC).isoformat(), **counts}
