# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Escalation
"""Durable legacy notification escalation policy storage."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import NotificationEscalationPolicy
from fluctara.notifications.engine import EscalationPolicy


class ORMNotificationEscalationStore:
    """Persist and list legacy notification escalation policies."""

    def __init__(self, db: Session) -> None:
        """Create an escalation store bound to a request-scoped SQLAlchemy session."""
        self._db = db

    def create_policy(
        self,
        *,
        user_id: str,
        name: str,
        stages: list[dict[str, Any]],
    ) -> EscalationPolicy:
        """Persist one escalation policy and return the legacy API representation."""
        row = NotificationEscalationPolicy(
            id=uuid.uuid4().hex[:12],
            user_id=user_id,
            name=name,
            stages_json=_json_dump(_stages_to_dicts(stages)),
            created_at=datetime.now(UTC),
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return _row_to_policy(row)

    def list_policies(self, user_id: str) -> list[dict[str, Any]]:
        """List one user's escalation policies in creation order."""
        rows = (
            self._db.query(NotificationEscalationPolicy)
            .filter(NotificationEscalationPolicy.user_id == user_id)
            .order_by(NotificationEscalationPolicy.created_at.asc())
            .all()
        )
        return [_policy_to_dict(_row_to_policy(row)) for row in rows]


def _stages_to_dicts(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(stage) for stage in stages]


def _row_to_policy(row: NotificationEscalationPolicy) -> EscalationPolicy:
    return EscalationPolicy(
        policy_id=row.id,
        name=row.name,
        stages=_json_load_dicts(row.stages_json),
        created_at=row.created_at.isoformat(),
    )


def _policy_to_dict(policy: EscalationPolicy) -> dict[str, Any]:
    return {
        "policy_id": policy.policy_id,
        "name": policy.name,
        "stages": policy.stages,
        "created_at": policy.created_at,
    }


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
