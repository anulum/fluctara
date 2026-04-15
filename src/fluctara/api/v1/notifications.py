# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notifications
"""REST endpoints for notification & alerting (templates, delivery, rules, preferences)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.notifications.engine import NotificationEngine
from fluctara.notifications.orm_engine import ORMNotificationEngine

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])

_inmem: NotificationEngine | None = None


def _get_inmem() -> NotificationEngine:
    global _inmem
    if _inmem is None:
        _inmem = NotificationEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMNotificationEngine:
    return ORMNotificationEngine(db=db)


class SendRequest(BaseModel):
    user_id: str
    template_id: str
    context: dict[str, Any] = {}
    channels: list[str] | None = None
    priority: str | None = None
    category: str = "system"


class RuleRequest(BaseModel):
    name: str
    user_id: str
    conditions: list[dict[str, Any]]
    template_id: str
    channels: list[str] | None = None
    priority: str = "high"
    cooldown_seconds: int = 300


class EvaluateRequest(BaseModel):
    user_id: str
    metrics: dict[str, float]


class PreferencesRequest(BaseModel):
    enabled_channels: list[str] | None = None
    digest_frequency: str | None = None
    quiet_hours_start: int | None = None
    quiet_hours_end: int | None = None
    muted_categories: list[str] | None = None


class EscalationRequest(BaseModel):
    name: str
    stages: list[dict[str, Any]] = []


@router.get("/templates")
def list_templates() -> Any:
    return {"templates": _get_inmem().list_templates()}


@router.get("/templates/{template_id}")
def get_template(template_id: str) -> Any:
    t = _get_inmem().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.post("/send")
def send_notification(req: SendRequest) -> Any:
    n = _get_inmem().send(
        req.user_id, req.template_id, req.context, req.channels, req.priority, req.category
    )
    return asdict(n)


@router.get("")
def list_notifications(
    user_id: str = Depends(get_current_user_id), limit: int = 50, status: str | None = None
) -> Any:
    return {"notifications": _get_inmem().list_notifications(user_id, limit, status)}


@router.get("/unread_count")
def unread_count(user_id: str = Depends(get_current_user_id)) -> Any:
    return {"unread": _get_inmem().unread_count(user_id)}


@router.get("/{user_id}/unread_count")
def unread_count_for_user(user_id: str) -> Any:
    """Compatibility alias for explicit-user frontend paths."""
    return {"unread": _get_inmem().unread_count(user_id)}


@router.get("/stats")
def user_stats(user_id: str = Depends(get_current_user_id)) -> Any:
    return _get_inmem().user_stats(user_id)


@router.post("/{notification_id}/read")
def mark_read(notification_id: str) -> Any:
    if not _get_inmem().mark_read(notification_id):
        raise HTTPException(404, "Notification not found")
    return {"read": True}


@router.post("/{notification_id}/dismiss")
def dismiss(notification_id: str) -> Any:
    if not _get_inmem().dismiss(notification_id):
        raise HTTPException(404, "Notification not found")
    return {"dismissed": True}


@router.post("/read_all")
def mark_all_read(user_id: str = Depends(get_current_user_id)) -> Any:
    count = _get_inmem().mark_all_read(user_id)
    return {"marked_read": count}


@router.post("/{user_id}/read_all")
def mark_all_read_for_user(user_id: str) -> Any:
    """Compatibility alias for explicit-user frontend paths."""
    count = _get_inmem().mark_all_read(user_id)
    return {"marked_read": count}


@router.post("/rules")
def create_rule(req: RuleRequest) -> Any:
    rule = _get_inmem().create_rule(
        req.name,
        req.user_id,
        req.conditions,
        req.template_id,
        req.channels,
        req.priority,
        req.cooldown_seconds,
    )
    return asdict(rule)


@router.get("/rules")
def list_rules(user_id: str = Depends(get_current_user_id)) -> Any:
    return {"rules": _get_inmem().list_rules(user_id)}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str) -> Any:
    if not _get_inmem().delete_rule(rule_id):
        raise HTTPException(404, "Rule not found")
    return {"deleted": True}


@router.post("/rules/evaluate")
def evaluate_rules(req: EvaluateRequest) -> Any:
    fired = _get_inmem().evaluate_rules(req.user_id, req.metrics)
    return {"fired": [asdict(n) for n in fired]}


@router.post("/escalation")
def create_escalation(req: EscalationRequest) -> Any:
    p = _get_inmem().create_escalation_policy(req.name, req.stages)
    return asdict(p)


@router.get("/escalation")
def list_escalation() -> Any:
    return {"policies": _get_inmem().list_escalation_policies()}


@router.get("/preferences")
def get_preferences(user_id: str = Depends(get_current_user_id)) -> Any:
    return asdict(_get_inmem().get_preferences(user_id))


@router.put("/preferences")
def update_preferences(req: PreferencesRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    prefs = _get_inmem().update_preferences(
        user_id,
        req.enabled_channels,
        req.digest_frequency,
        req.quiet_hours_start,
        req.quiet_hours_end,
        req.muted_categories,
    )
    return asdict(prefs)
