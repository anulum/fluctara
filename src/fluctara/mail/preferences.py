# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Preferences
"""Preference and consent orchestration for optional mail purposes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from fluctara.mail.sqlite_store import SQLiteMailStore

type OptionalMailPurpose = Literal["digest", "research", "marketing"]

OPTIONAL_CONSENT_FIELDS: Mapping[str, str] = {
    "digest_enabled": "digest",
    "research_enabled": "research",
    "marketing_enabled": "marketing",
}
OPTIONAL_PURPOSE_FIELDS: Mapping[OptionalMailPurpose, str] = {
    "digest": "digest_enabled",
    "research": "research_enabled",
    "marketing": "marketing_enabled",
}


@dataclass(frozen=True)
class MailPreferenceUpdate:
    """Optional mail preference update accepted from an authenticated user."""

    digest_enabled: bool | None = None
    research_enabled: bool | None = None
    marketing_enabled: bool | None = None
    preferred_locale: str | None = None

    def preference_updates(self) -> dict[str, object]:
        """Return only fields explicitly supplied by the caller."""
        updates: dict[str, object] = {}
        if self.digest_enabled is not None:
            updates["digest_enabled"] = self.digest_enabled
        if self.research_enabled is not None:
            updates["research_enabled"] = self.research_enabled
        if self.marketing_enabled is not None:
            updates["marketing_enabled"] = self.marketing_enabled
        if self.preferred_locale is not None:
            updates["preferred_locale"] = self.preferred_locale
        return updates

    def consent_decisions(self) -> dict[str, bool]:
        """Return optional purpose consent decisions from supplied fields."""
        decisions: dict[str, bool] = {}
        for field, purpose in OPTIONAL_CONSENT_FIELDS.items():
            value = getattr(self, field)
            if isinstance(value, bool):
                decisions[purpose] = value
        return decisions


class MailPreferenceService:
    """Coordinate persistent mail preferences with consent decisions."""

    def __init__(self, store: SQLiteMailStore) -> None:
        """Use the mail store for preferences and consent decisions."""
        self._store = store

    def get_preferences(self, *, user_id: str, email: str) -> dict[str, Any]:
        """Return current mail preferences and effective optional consents."""
        preferences = self._store.get_preferences(user_id)
        preferences["consents"] = self._effective_consents(user_id=user_id, email=email)
        return preferences

    def update_preferences(
        self,
        *,
        user_id: str,
        email: str,
        update: MailPreferenceUpdate,
    ) -> dict[str, Any]:
        """Persist preference changes and append optional consent audit rows."""
        updates = update.preference_updates()
        if updates:
            self._store.upsert_preferences(user_id, updates)
        for purpose, granted in update.consent_decisions().items():
            self._store.record_consent(
                user_id=user_id,
                email=email,
                purpose=purpose,
                granted=granted,
                source="authenticated_preferences",
            )
        return self.get_preferences(user_id=user_id, email=email)

    def unsubscribe(
        self,
        *,
        user_id: str,
        email: str,
        purpose: OptionalMailPurpose,
        source: str,
    ) -> dict[str, Any]:
        """Disable one optional mail purpose and persist withdrawal evidence."""
        self._store.upsert_preferences(user_id, {OPTIONAL_PURPOSE_FIELDS[purpose]: False})
        self._store.record_consent(
            user_id=user_id,
            email=email,
            purpose=purpose,
            granted=False,
            source=source,
        )
        self._store.add_suppression(
            email=email,
            scope=purpose,
            reason="unsubscribe",
            source=source,
        )
        return self.get_preferences(user_id=user_id, email=email)

    def _effective_consents(self, *, user_id: str, email: str) -> dict[str, bool]:
        return {
            purpose: self._store.has_consent(
                user_id=user_id,
                email=email,
                purpose=purpose,
            )
            for purpose in OPTIONAL_CONSENT_FIELDS.values()
        }
