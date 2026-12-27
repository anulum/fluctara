# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research participant identifiers
"""Read participant identifiers and apply the selected privacy level to a record."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from fluctara.clinicalvalidation.research_export_fields import (
    ALL_MEASUREMENTS,
    keep_scalar,
    measurement_fields,
)
from fluctara.clinicalvalidation.research_export_model import DeidentificationLevel, _parse_datetime
from fluctara.config import require_privacy_hmac_key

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
                current = self._generalise_datetime(current)
            result[key] = current
        return result

    def _generalise_datetime(self, value: Any) -> Any:
        """Reduce a recognised date to the start of its month."""
        parsed = _parse_datetime(value)
        if parsed is None:
            return value
        return parsed.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()

    def _should_remove_field(self, normalised_key: str) -> bool:
        """Check the normalised field name for a direct identifier."""
        return any(identifier in normalised_key for identifier in _HIPAA_IDENTIFIERS)
