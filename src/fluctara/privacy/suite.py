# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy Suite
"""GDPR/HIPAA privacy suite: consent, anonymization, data export/deletion, audit."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.config import require_privacy_hmac_key


class ConsentPurpose(StrEnum):
    """Purposes a subject grants or withdraws consent for in the privacy suite."""

    DATA_PROCESSING = "data_processing"
    BIOMETRIC_COLLECTION = "biometric_collection"
    RESEARCH_PARTICIPATION = "research_participation"
    MARKETING = "marketing"
    THIRD_PARTY_SHARING = "third_party_sharing"


class AnonymizationLevel(StrEnum):
    """How far :meth:`PrivacySuite.anonymize_record` strips the fields in :data:`PII_FIELDS`."""

    IDENTIFIED = "identified"
    PSEUDONYMIZED = "pseudonymized"
    ANONYMIZED = "anonymized"


#: Record fields that :meth:`PrivacySuite.anonymize_record` pseudonymises or redacts.
#:
#: Besides the direct identifiers, the list holds the device and biometric identifiers
#: the product's records carry, after HIPAA's safe-harbour list (45 CFR
#: 164.514(b)(2)(i)(M) device identifiers and serial numbers; (P) biometric
#: identifiers, including voice prints):
#:
#: - ``device_id`` (a client or sensor device, e.g. offline session-history sync),
#:   ``device_serial`` (a headband serial), ``serial_number`` and ``mac_address``
#:   (a Bluetooth sensor's hardware address);
#: - ``biometric_id`` and ``audio_samples``, the raw voice recording the voice
#:   analysis takes, from which a voice print can be made.
PII_FIELDS = frozenset(
    {
        "email",
        "display_name",
        "full_name",
        "birth_date",
        "birth_time",
        "birth_lat",
        "birth_lon",
        "ip_address",
        "device_id",
        "device_serial",
        "serial_number",
        "mac_address",
        "biometric_id",
        "audio_samples",
    }
)


@dataclass
class ConsentStatus:
    """The consent decision in force for one subject and one purpose.

    ``consent_hash`` holds the first 16 hex digits of the SHA-256 of the consent text that was
    shown, when one was given, so the wording can be proven later.
    """

    user_id: str
    purpose: str
    granted: bool
    timestamp: str
    consent_hash: str | None = None


@dataclass
class DataExport:
    """A subject's data-access export: the sections assembled at ``exported_at``."""

    user_id: str
    exported_at: str
    sections: dict[str, Any]
    format: str = "json"


@dataclass
class AuditRecord:
    """One privacy audit entry: the action, its subject, and the resource it touched."""

    action: str
    user_id: str | None
    resource_type: str | None
    resource_id: str | None
    details: str | None
    timestamp: str
    ip_address: str | None = None


#: Non-secret pseudonymisation key for development only. Production refuses to use it
#: (:func:`fluctara.config.require_privacy_hmac_key`).
_DEVELOPMENT_ONLY_HMAC_KEY = b"fluctara-privacy-default-key-change-in-production"


def _default_hmac_key() -> bytes:
    """Return the pseudonymisation key; production refuses a missing or short one."""
    return require_privacy_hmac_key("pseudonymisation", _DEVELOPMENT_ONLY_HMAC_KEY)


def _hmac_pseudonymize(value: str, key: bytes) -> str:
    """HMAC-SHA256 pseudonymization. Keyed hash prevents rainbow-table attacks."""
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:12]


class PrivacySuite:
    """In-memory privacy suite. Production should wire to SQLAlchemy models."""

    def __init__(self, hmac_key: bytes | None = None) -> None:
        """Start with no consents and an empty audit log.

        ``hmac_key`` keys the pseudonymisation. Without one the configured key is used, which
        production requires to be set (:func:`fluctara.config.require_privacy_hmac_key`).
        """
        self._consents: dict[str, dict[str, ConsentStatus]] = {}
        self._audit_log: list[AuditRecord] = []
        self._hmac_key = hmac_key or _default_hmac_key()

    def record_consent(
        self,
        user_id: str,
        purpose: str,
        granted: bool,
        consent_text: str | None = None,
        ip_address: str | None = None,
    ) -> ConsentStatus:
        """Record a consent decision, audit it, and return the new status.

        The decision replaces the subject's earlier one for the same purpose. With ``consent_text``
        the status carries the hash described in :class:`ConsentStatus`.
        """
        consent_hash = None
        if consent_text:
            consent_hash = hashlib.sha256(consent_text.encode()).hexdigest()[:16]
        status = ConsentStatus(
            user_id=user_id,
            purpose=purpose,
            granted=granted,
            timestamp=datetime.now(UTC).isoformat(),
            consent_hash=consent_hash,
        )
        self._consents.setdefault(user_id, {})[purpose] = status
        self._log("consent_recorded", user_id, "consent", purpose, ip_address=ip_address)
        return status

    def check_consent(self, user_id: str, purpose: str) -> bool:
        """Return whether the decision in force grants ``purpose``; no decision means no consent."""
        user_consents = self._consents.get(user_id, {})
        status = user_consents.get(purpose)
        return status.granted if status else False

    def withdraw_consent(self, user_id: str, purpose: str) -> bool:
        """Withdraw consent for ``purpose`` and audit it.

        Return ``False``, and record nothing, when the subject never decided on ``purpose``.
        """
        user_consents = self._consents.get(user_id, {})
        if purpose in user_consents:
            user_consents[purpose] = ConsentStatus(
                user_id=user_id,
                purpose=purpose,
                granted=False,
                timestamp=datetime.now(UTC).isoformat(),
            )
            self._log("consent_withdrawn", user_id, "consent", purpose)
            return True
        return False

    def get_consents(self, user_id: str) -> list[ConsentStatus]:
        """Return the subject's decision in force for each purpose."""
        return list(self._consents.get(user_id, {}).values())

    def export_user_data(self, user_id: str, profile: dict[str, Any] | None = None) -> DataExport:
        """Assemble and audit the subject's data-access export.

        The export holds the subject's consents and, when given, ``profile``.
        """
        sections: dict[str, Any] = {
            "consents": [asdict(c) for c in self.get_consents(user_id)],
        }
        if profile:
            sections["profile"] = profile
        self._log("data_exported", user_id, "user", user_id)
        return DataExport(
            user_id=user_id,
            exported_at=datetime.now(UTC).isoformat(),
            sections=sections,
        )

    def delete_user_data(self, user_id: str) -> dict[str, int]:
        """Erase the subject's consents and audit entries; return the counts erased.

        The erasure is then audited without a subject id. The erased id stays only as that entry's
        resource id.
        """
        deleted = {"consents": 0, "audit_entries": 0}
        if user_id in self._consents:
            deleted["consents"] = len(self._consents.pop(user_id))
        before = len(self._audit_log)
        self._audit_log = [a for a in self._audit_log if a.user_id != user_id]
        deleted["audit_entries"] = before - len(self._audit_log)
        self._log("data_deleted", None, "user", user_id)
        return deleted

    def anonymize_record(self, record: dict[str, Any], level: AnonymizationLevel) -> dict[str, Any]:
        """Return a copy of ``record`` with the fields in :data:`PII_FIELDS` protected.

        ``IDENTIFIED`` returns an unchanged copy. ``PSEUDONYMIZED`` replaces each field with the
        first 12 hex digits of its keyed HMAC-SHA256, so equal values still match one another.
        ``ANONYMIZED`` replaces each with ``[REDACTED]``.
        """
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
        """Return the newest ``limit`` audit entries, oldest first, for one subject or for all."""
        entries = self._audit_log
        if user_id:
            entries = [a for a in entries if a.user_id == user_id]
        return entries[-limit:]

    def _log(
        self,
        action: str,
        user_id: str | None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Append an audit record to this instance’s in-memory history."""
        self._audit_log.append(
            AuditRecord(
                action=action,
                user_id=user_id,
                resource_type=resource_type,
                resource_id=resource_id,
                details=None,
                timestamp=datetime.now(UTC).isoformat(),
                ip_address=ip_address,
            )
        )
