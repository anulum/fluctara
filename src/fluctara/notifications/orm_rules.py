# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Rules
"""Durable legacy notification alert rule storage and evaluation."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import NotificationRule
from fluctara.notifications.channel_policy import validate_legacy_notification_channels
from fluctara.notifications.engine import OPERATOR_FNS, AlertCondition, AlertRule

_DEFAULT_RULE_CHANNELS = ["in_app", "push"]


class ORMNotificationRuleStore:
    """Persist, list, delete, and evaluate legacy notification alert rules."""

    def __init__(self, db: Session) -> None:
        """Create a rule store bound to a request-scoped SQLAlchemy session."""
        self._db = db

    def create_rule(
        self,
        *,
        user_id: str,
        name: str,
        conditions: list[dict[str, Any]],
        template_id: str,
        channels: list[str] | None = None,
        priority: str = "high",
        cooldown_seconds: int = 300,
    ) -> AlertRule:
        """Persist one alert rule and return the legacy API representation."""
        normalized_channels = validate_legacy_notification_channels(channels)
        row = NotificationRule(
            id=uuid.uuid4().hex[:12],
            user_id=user_id,
            name=name,
            conditions_json=_json_dump(_conditions_to_dicts(conditions)),
            template_id=template_id,
            channels_json=_json_dump(normalized_channels or _DEFAULT_RULE_CHANNELS),
            priority=priority,
            active=True,
            cooldown_seconds=cooldown_seconds,
            created_at=datetime.now(UTC),
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return _row_to_rule(row)

    def list_rules(self, user_id: str) -> list[dict[str, Any]]:
        """List one user's alert rules in creation order."""
        rows = (
            self._db.query(NotificationRule)
            .filter(NotificationRule.user_id == user_id)
            .order_by(NotificationRule.created_at.asc())
            .all()
        )
        return [_rule_to_dict(_row_to_rule(row)) for row in rows]

    def delete_rule(self, rule_id: str, *, user_id: str) -> bool:
        """Delete an alert rule only when it belongs to ``user_id``."""
        row = self._get_owned(rule_id, user_id)
        if row is None:
            return False
        self._db.delete(row)
        self._db.commit()
        return True

    def evaluate_rules(self, user_id: str, metrics: dict[str, float]) -> list[AlertRule]:
        """Evaluate active rules for one user and persist cooldown timestamps."""
        now = datetime.now(UTC)
        rows = (
            self._db.query(NotificationRule)
            .filter(NotificationRule.user_id == user_id, NotificationRule.active == True)  # noqa: E712
            .order_by(NotificationRule.created_at.asc())
            .all()
        )
        fired: list[AlertRule] = []
        for row in rows:
            rule = _row_to_rule(row)
            if not _cooldown_elapsed(rule, now):
                continue
            if not rule.conditions:
                continue
            if all(_check_condition(condition, metrics) for condition in rule.conditions):
                row.last_fired_at = now
                fired.append(_row_to_rule(row))
        if fired:
            self._db.commit()
        return fired

    def _get_owned(self, rule_id: str, user_id: str) -> NotificationRule | None:
        row = self._db.get(NotificationRule, rule_id)
        if row is None or row.user_id != user_id:
            return None
        return row


def _conditions_to_dicts(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "metric": str(condition["metric"]),
            "operator": str(condition["operator"]),
            "threshold": float(condition["threshold"]),
        }
        for condition in conditions
    ]


def _row_to_rule(row: NotificationRule) -> AlertRule:
    return AlertRule(
        rule_id=row.id,
        name=row.name,
        user_id=row.user_id,
        conditions=[
            AlertCondition(**condition) for condition in _json_load_dicts(row.conditions_json)
        ],
        template_id=row.template_id,
        channels=_json_load_strings(row.channels_json) or list(_DEFAULT_RULE_CHANNELS),
        priority=row.priority or "high",
        active=row.active,
        cooldown_seconds=row.cooldown_seconds,
        last_fired_at=_iso(row.last_fired_at),
        created_at=row.created_at.isoformat(),
    )


def _rule_to_dict(rule: AlertRule) -> dict[str, Any]:
    return {
        "rule_id": rule.rule_id,
        "name": rule.name,
        "user_id": rule.user_id,
        "conditions": [
            {
                "metric": condition.metric,
                "operator": condition.operator,
                "threshold": condition.threshold,
            }
            for condition in rule.conditions
        ],
        "template_id": rule.template_id,
        "channels": rule.channels,
        "priority": rule.priority,
        "active": rule.active,
        "cooldown_seconds": rule.cooldown_seconds,
        "last_fired_at": rule.last_fired_at,
        "created_at": rule.created_at,
    }


def _cooldown_elapsed(rule: AlertRule, now: datetime) -> bool:
    if rule.last_fired_at is None:
        return True
    last_fired_at = datetime.fromisoformat(rule.last_fired_at)
    if last_fired_at.tzinfo is None:
        last_fired_at = last_fired_at.replace(tzinfo=UTC)
    elapsed = (now - last_fired_at).total_seconds()
    return elapsed >= rule.cooldown_seconds


def _check_condition(condition: AlertCondition, metrics: dict[str, float]) -> bool:
    value = metrics.get(condition.metric)
    if value is None:
        return False
    operator = OPERATOR_FNS.get(condition.operator)
    return operator(value, condition.threshold) if operator else False


def _json_dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _json_load_dicts(value: str | None) -> list[dict[str, Any]]:
    if not value:
        return []
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return [item for item in loaded if isinstance(item, dict)]


def _json_load_strings(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        loaded = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(loaded, list):
        return []
    return [item for item in loaded if isinstance(item, str)]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
