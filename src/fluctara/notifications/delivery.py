# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable notification delivery
"""Write direct notifications and triggered alerts to the account's database inbox."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fluctara.notifications.orm_preferences import ORMNotificationPreferenceStore, apply_preferences
from fluctara.notifications.orm_rules import ORMNotificationRuleStore
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.platform.orm_identity import ensure_orm_user

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.notifications.center import Notification, NotificationCenter, UserNotifPreferences


def _save(
    inbox: ORMNotificationStore,
    notification: Notification,
    preferences: UserNotifPreferences | None,
) -> dict[str, Any]:
    """Apply the account's channel choices and return the stored record with its database ID."""
    channels = notification.channels
    if preferences is not None:
        channels = apply_preferences(
            channels=channels, category=notification.category, preferences=preferences
        )
    return inbox.send(
        notification.user_id,
        notification.title,
        notification.body,
        template_id=notification.template_id,
        channels=channels,
        priority=notification.priority,
        category=notification.category,
        metadata=notification.metadata,
    )


def store_notification(db: Session, notification: Notification) -> dict[str, Any]:
    """Save a directly rendered notification in its owner's durable inbox."""
    ensure_orm_user(db, notification.user_id)
    preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(
        notification.user_id
    )
    return _save(ORMNotificationStore(db), notification, preferences)


def store_triggered_alerts(
    db: Session, centre: NotificationCenter, user_id: str, metrics: dict[str, float]
) -> list[dict[str, Any]]:
    """Evaluate the account's durable rules and store each match once, in firing order."""
    ensure_orm_user(db, user_id)
    rules = ORMNotificationRuleStore(db).evaluate_rules(user_id, metrics)
    if not rules:
        return []

    preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(user_id)
    inbox = ORMNotificationStore(db)
    stored = []
    for rule in rules:
        rendered = centre.render(
            user_id, rule.template_id, metrics, rule.channels, rule.priority, "alert"
        )
        stored.append(_save(inbox, rendered, preferences))
    return stored
