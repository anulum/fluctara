# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for notification & alerting (templates, delivery, rules, preferences)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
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
    context: dict = {}
    channels: list[str] | None = None
    priority: str | None = None
    category: str = "system"


class RuleRequest(BaseModel):
    name: str
    user_id: str
    conditions: list[dict]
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
    stages: list[dict] = []


@router.get("/templates")
def list_templates():
    return {"templates": _get_inmem().list_templates()}


@router.get("/templates/{template_id}")
def get_template(template_id: str):
    t = _get_inmem().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.post("/send")
def send_notification(req: SendRequest):
    n = _get_inmem().send(
        req.user_id, req.template_id, req.context, req.channels, req.priority, req.category
    )
    return asdict(n)


@router.get("/{user_id}")
def list_notifications(user_id: str, limit: int = 50, status: str | None = None):
    return {"notifications": _get_inmem().list_notifications(user_id, limit, status)}


@router.get("/{user_id}/unread_count")
def unread_count(user_id: str):
    return {"unread": _get_inmem().unread_count(user_id)}


@router.get("/{user_id}/stats")
def user_stats(user_id: str):
    return _get_inmem().user_stats(user_id)


@router.post("/{notification_id}/read")
def mark_read(notification_id: str):
    if not _get_inmem().mark_read(notification_id):
        raise HTTPException(404, "Notification not found")
    return {"read": True}


@router.post("/{notification_id}/dismiss")
def dismiss(notification_id: str):
    if not _get_inmem().dismiss(notification_id):
        raise HTTPException(404, "Notification not found")
    return {"dismissed": True}


@router.post("/{user_id}/read_all")
def mark_all_read(user_id: str):
    count = _get_inmem().mark_all_read(user_id)
    return {"marked_read": count}


@router.post("/rules")
def create_rule(req: RuleRequest):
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


@router.get("/rules/{user_id}")
def list_rules(user_id: str):
    return {"rules": _get_inmem().list_rules(user_id)}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str):
    if not _get_inmem().delete_rule(rule_id):
        raise HTTPException(404, "Rule not found")
    return {"deleted": True}


@router.post("/rules/evaluate")
def evaluate_rules(req: EvaluateRequest):
    fired = _get_inmem().evaluate_rules(req.user_id, req.metrics)
    return {"fired": [asdict(n) for n in fired]}


@router.post("/escalation")
def create_escalation(req: EscalationRequest):
    p = _get_inmem().create_escalation_policy(req.name, req.stages)
    return asdict(p)


@router.get("/escalation")
def list_escalation():
    return {"policies": _get_inmem().list_escalation_policies()}


@router.get("/preferences/{user_id}")
def get_preferences(user_id: str):
    return asdict(_get_inmem().get_preferences(user_id))


@router.put("/preferences/{user_id}")
def update_preferences(user_id: str, req: PreferencesRequest):
    prefs = _get_inmem().update_preferences(
        user_id,
        req.enabled_channels,
        req.digest_frequency,
        req.quiet_hours_start,
        req.quiet_hours_end,
        req.muted_categories,
    )
    return asdict(prefs)
