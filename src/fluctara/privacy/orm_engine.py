# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed privacy engine — persists consent + audit to SQLAlchemy models."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry as AuditORM
from fluctara.db.models import ConsentRecord as ConsentORM
from fluctara.privacy.engine import (
    PII_FIELDS,
    AnonymizationLevel,
    AuditRecord,
    ConsentStatus,
    DataExport,
    _default_hmac_key,
    _hmac_pseudonymize,
)


class ORMPrivacyEngine:
    """Drop-in for PrivacyEngine with SQLAlchemy persistence."""

    def __init__(self, db: Session, hmac_key: bytes | None = None):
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
        consent_hash = None
        if consent_text:
            consent_hash = hashlib.sha256(consent_text.encode()).hexdigest()[:16]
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
        record = (
            self._db.query(ConsentORM)
            .filter(ConsentORM.user_id == user_id, ConsentORM.purpose == purpose)
            .order_by(ConsentORM.created_at.desc())
            .first()
        )
        return record.granted if record else False

    def withdraw_consent(self, user_id: str, purpose: str) -> bool:
        record = (
            self._db.query(ConsentORM)
            .filter(ConsentORM.user_id == user_id, ConsentORM.purpose == purpose)
            .order_by(ConsentORM.created_at.desc())
            .first()
        )
        if record is None:
            return False
        new = ConsentORM(user_id=user_id, purpose=purpose, granted=False)
        self._db.add(new)
        self._db.commit()
        self._log("consent_withdrawn", user_id, "consent", purpose)
        return True

    def get_consents(self, user_id: str) -> list[ConsentStatus]:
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
        self._log("data_exported", user_id, "user", user_id)
        sections: dict[str, Any] = {"consents": [asdict(c) for c in self.get_consents(user_id)]}
        if profile:
            sections["profile"] = profile
        return DataExport(
            user_id=user_id,
            exported_at=datetime.now(UTC).isoformat(),
            sections=sections,
        )

    def delete_user_data(self, user_id: str) -> dict[str, Any]:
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
        entry = AuditORM(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
        )
        self._db.add(entry)
        self._db.commit()
