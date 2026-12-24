# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Privacy Store
"""ORM-backed privacy store — persists consent + audit to SQLAlchemy models."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry as AuditORM
from fluctara.db.models import ConsentRecord as ConsentORM
from fluctara.db.models import Profile as ProfileORM
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.suite import (
    PII_FIELDS,
    AnonymizationLevel,
    AuditRecord,
    ConsentStatus,
    DataExport,
    _default_hmac_key,
    _hmac_pseudonymize,
)

# Profile columns emitted in a data-subject access export. These carry the
# subject's most sensitive personal data — the birth quadruple used for the
# astrological engine plus the GDPR Article 9 special-category health flags —
# so the right-of-access export is incomplete without them. Internal join keys
# (id, user_id) and the SQLAlchemy relationship attribute are deliberately
# excluded: user_id is the export's own subject and id is not the subject's data.
_PROFILE_EXPORT_FIELDS = (
    "birth_date",
    "birth_time",
    "birth_lat",
    "birth_lon",
    "iaf_hz",
    "chronotype",
    "dosha",
    "experience_level",
    "sound_sensitivity",
    "has_epilepsy",
    "has_pacemaker",
    "has_heart_condition",
    "is_pregnant",
    "has_psychiatric_condition",
    "goals_json",
    "onboarding_completed",
    "preferences",
    "updated_at",
)


class ORMPrivacyStore:
    """Drop-in for PrivacySuite with SQLAlchemy persistence."""

    def __init__(self, db: Session, hmac_key: bytes | None = None):
        """Persist through ``db``; ``hmac_key`` is used as in ``PrivacySuite``."""
        self._db = db
        self._hmac_key = hmac_key or _default_hmac_key()

    def record_consent(
        self,
        user_id: str,
        purpose: str,
        granted: bool,
        consent_text: str | None = None,
        ip_address: str | None = None,
    ) -> ConsentStatus:
        """Store a consent decision as a new row, audit it, and return its status.

        Rows are never updated: the newest row for a purpose is the decision in force. The subject
        is first anchored in the ORM user table, so the row's foreign key resolves whatever the
        connection's foreign-key setting. ``consent_text`` is hashed as in ``PrivacySuite``.
        """
        consent_hash = None
        if consent_text:
            consent_hash = hashlib.sha256(consent_text.encode()).hexdigest()[:16]
        # Anchor the auth-store user in the ORM database so the consent row's
        # foreign key resolves (credentials stay in the separate auth store).
        # Without this the row's integrity depends on the connection carrying
        # PRAGMA foreign_keys=ON: enforced it raises, unenforced it silently
        # orphans the consent evidence from its subject.
        ensure_orm_user(self._db, user_id)
        record = ConsentORM(
            user_id=user_id,
            purpose=purpose,
            granted=granted,
            consent_text_hash=consent_hash,
            ip_address=ip_address,
        )
        self._db.add(record)
        self._db.commit()
        self._log("consent_recorded", user_id, "consent", purpose, ip_address)
        return ConsentStatus(
            user_id=user_id,
            purpose=purpose,
            granted=granted,
            timestamp=record.created_at.isoformat(),
            consent_hash=consent_hash,
        )

    def check_consent(self, user_id: str, purpose: str) -> bool:
        """Return whether the newest row for ``purpose`` grants it; no row means no consent."""
        record = (
            self._db.query(ConsentORM)
            .filter(ConsentORM.user_id == user_id, ConsentORM.purpose == purpose)
            .order_by(ConsentORM.created_at.desc())
            .first()
        )
        return record.granted if record else False

    def withdraw_consent(self, user_id: str, purpose: str) -> bool:
        """Append and audit a withdrawal row for ``purpose``.

        Return ``False``, and write nothing, when the subject has no row for ``purpose``.
        """
        record = (
            self._db.query(ConsentORM)
            .filter(ConsentORM.user_id == user_id, ConsentORM.purpose == purpose)
            .order_by(ConsentORM.created_at.desc())
            .first()
        )
        if record is None:
            return False
        ensure_orm_user(self._db, user_id)
        new = ConsentORM(user_id=user_id, purpose=purpose, granted=False)
        self._db.add(new)
        self._db.commit()
        self._log("consent_withdrawn", user_id, "consent", purpose)
        return True

    def get_consents(self, user_id: str) -> list[ConsentStatus]:
        """Return the decision in force for each purpose, the most recently decided first."""
        records = (
            self._db.query(ConsentORM)
            .filter(ConsentORM.user_id == user_id)
            .order_by(ConsentORM.created_at.desc())
            .all()
        )
        seen: set[str] = set()
        result = []
        for r in records:
            if r.purpose in seen:
                continue
            seen.add(r.purpose)
            result.append(
                ConsentStatus(
                    user_id=r.user_id,
                    purpose=r.purpose,
                    granted=r.granted,
                    timestamp=r.created_at.isoformat(),
                    consent_hash=r.consent_text_hash,
                )
            )
        return result

    def export_user_data(self, user_id: str, profile: dict[str, Any] | None = None) -> DataExport:
        """Audit and assemble the subject's data-access export (GDPR Art. 15 and 20).

        Without an explicit ``profile`` the subject's profile row is loaded, so the export holds the
        personal data processed and not only the consent ledger.
        """
        self._log("data_exported", user_id, "user", user_id)
        # When the caller does not supply a profile section, load it from the
        # subject's own profile row so the access export actually contains the
        # personal data processed (GDPR Art. 15/20), not just the consent
        # ledger. An explicit profile argument still overrides the lookup.
        if profile is None:
            profile = self._profile_section(user_id)
        sections: dict[str, Any] = {"consents": [asdict(c) for c in self.get_consents(user_id)]}
        if profile:
            sections["profile"] = profile
        return DataExport(
            user_id=user_id,
            exported_at=datetime.now(UTC).isoformat(),
            sections=sections,
        )

    def _profile_section(self, user_id: str) -> dict[str, Any] | None:
        """Serialise the subject's profile row for a data-access export.

        Returns ``None`` when the subject has no profile row so the export
        omits the section rather than emitting an empty shell. ``datetime``
        columns are rendered ISO-8601 so the result is JSON-serialisable by
        the API layer; every other column is a scalar or JSON value already.
        """
        row = self._db.query(ProfileORM).filter(ProfileORM.user_id == user_id).first()
        if row is None:
            return None
        section: dict[str, Any] = {}
        for field_name in _PROFILE_EXPORT_FIELDS:
            value = getattr(row, field_name)
            section[field_name] = value.isoformat() if isinstance(value, datetime) else value
        return section

    def delete_user_data(self, user_id: str) -> dict[str, Any]:
        """Delete the subject's consent and audit rows; return the counts deleted.

        The erasure is then audited without a subject id. The erased id stays only as that entry's
        resource id.
        """
        consents = self._db.query(ConsentORM).filter(ConsentORM.user_id == user_id).all()
        count_c = len(consents)
        for c in consents:
            self._db.delete(c)
        audits = self._db.query(AuditORM).filter(AuditORM.user_id == user_id).all()
        count_a = len(audits)
        for a in audits:
            self._db.delete(a)
        self._db.commit()
        self._log("data_deleted", None, "user", user_id)
        return {"consents": count_c, "audit_entries": count_a}

    def anonymize_record(self, record: dict[str, Any], level: AnonymizationLevel) -> dict[str, Any]:
        """Return a protected copy of ``record``, as ``PrivacySuite.anonymize_record`` does."""
        if level == AnonymizationLevel.IDENTIFIED:
            return dict(record)
        result = dict(record)
        for field_name in PII_FIELDS:
            if field_name in result:
                if level == AnonymizationLevel.PSEUDONYMIZED:
                    val = str(result[field_name])
                    result[field_name] = _hmac_pseudonymize(val, self._hmac_key)
                else:
                    result[field_name] = "[REDACTED]"
        return result

    def get_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[AuditRecord]:
        """Return the newest ``limit`` audit rows, oldest first, for one subject or for all."""
        q = self._db.query(AuditORM)
        if user_id:
            q = q.filter(AuditORM.user_id == user_id)
        rows = q.order_by(AuditORM.timestamp.desc()).limit(limit).all()
        return [
            AuditRecord(
                action=r.action,
                user_id=r.user_id,
                resource_type=r.resource_type,
                resource_id=r.resource_id,
                details=r.details_json,
                timestamp=r.timestamp.isoformat(),
                ip_address=r.ip_address,
            )
            for r in reversed(rows)
        ]

    def _log(
        self,
        action: str,
        user_id: str | None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Commit an audit entry with the supplied subject, resource and network address."""
        entry = AuditORM(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
        )
        self._db.add(entry)
        self._db.commit()
