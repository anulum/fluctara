# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Preferences
"""Durable legacy notification preference storage."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import NotificationPreference
from fluctara.notifications.channel_policy import validate_legacy_notification_channels
from fluctara.notifications.engine import UserNotifPreferences


class ORMNotificationPreferenceStore:
    """Persist and retrieve legacy notification preferences by user."""

    def __init__(self, db: Session) -> None:
        """Create a store bound to a request-scoped SQLAlchemy session."""
        self._db = db

    def get_preferences(self, user_id: str) -> UserNotifPreferences:
        """Return stored preferences or the reviewed legacy defaults."""
        preferences = self.get_configured_preferences(user_id)
        return preferences if preferences is not None else UserNotifPreferences(user_id=user_id)

    def get_configured_preferences(self, user_id: str) -> UserNotifPreferences | None:
        """Return stored preferences, or ``None`` when the user never configured them."""
        row = self._db.get(NotificationPreference, user_id)
        if row is None:
            return None
        return _row_to_preferences(row)

    def update_preferences(
        self,
        user_id: str,
        *,
        enabled_channels: list[str] | None = None,
        digest_frequency: str | None = None,
        quiet_hours_start: int | None = None,
        quiet_hours_end: int | None = None,
        muted_categories: list[str] | None = None,
    ) -> UserNotifPreferences:
        """Merge partial preference updates and persist the resulting state."""
        row = self._db.get(NotificationPreference, user_id)
        if row is None:
            row = NotificationPreference(user_id=user_id)
            self._db.add(row)

        if enabled_channels is not None:
            row.enabled_channels_json = _json_dump(
                validate_legacy_notification_channels(enabled_channels) or []
            )
        if digest_frequency is not None:
            row.digest_frequency = digest_frequency
        if quiet_hours_start is not None:
            row.quiet_hours_start = quiet_hours_start
        if quiet_hours_end is not None:
            row.quiet_hours_end = quiet_hours_end
        if muted_categories is not None:
            row.muted_categories_json = _json_dump(muted_categories)

        self._db.commit()
        self._db.refresh(row)
        return _row_to_preferences(row)


def apply_preferences(
    *,
    channels: list[str],
    category: str,
    preferences: UserNotifPreferences,
) -> list[str]:
    """Apply stored legacy notification preferences to rendered channels."""
    if category in preferences.muted_categories:
        return []
    return [channel for channel in channels if channel in preferences.enabled_channels]


def _row_to_preferences(row: NotificationPreference) -> UserNotifPreferences:
    return UserNotifPreferences(
        user_id=row.user_id,
        enabled_channels=_json_load(row.enabled_channels_json, ["in_app"]),
        digest_frequency=row.digest_frequency or "realtime",
        quiet_hours_start=row.quiet_hours_start,
        quiet_hours_end=row.quiet_hours_end,
        muted_categories=_json_load(row.muted_categories_json, []),
    )


def _json_dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _json_load(value: str | None, fallback: list[str]) -> list[str]:
    if not value:
        return fallback
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return fallback
    if not isinstance(loaded, list) or not all(isinstance(item, str) for item in loaded):
        return fallback
    return loaded
