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
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.first_use import made_once
from fluctara.notifications.center import AlertOperator, NotificationCenter
from fluctara.notifications.channel_policy import (
    NotificationChannelPolicyViolation,
    scrub_legacy_template_channels,
    validate_legacy_notification_channels,
)
from fluctara.notifications.metadata_keys import nested_keys
from fluctara.notifications.orm_escalation import ORMNotificationEscalationStore
from fluctara.notifications.orm_preferences import (
    ORMNotificationPreferenceStore,
    apply_preferences,
)
from fluctara.notifications.orm_rules import ORMNotificationRuleStore
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.biometric_routes import is_biometric_name

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])

_inmem: NotificationCenter | None = None


@made_once
def _get_inmem() -> NotificationCenter:
    """Return the process-local template catalogue and notification centre."""
    global _inmem
    if _inmem is None:
        _inmem = NotificationCenter()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMNotificationStore:
    """Bind inbox operations to the current request's database session."""
    return ORMNotificationStore(db=db)


class SendRequest(BaseModel):
    """Select a template, retained context and optional delivery overrides."""

    template_id: str
    context: dict[str, Any] = {}
    channels: list[str] | None = None
    priority: str | None = None
    category: str = "system"


class RuleCondition(BaseModel):
    """Compare a named metric with a finite threshold using a supported operator."""

    metric: str = Field(min_length=1)
    operator: AlertOperator
    threshold: float = Field(allow_inf_nan=False, strict=True)


class RuleRequest(BaseModel):
    """Define a rule whose conditions must all match outside its cooldown."""

    name: str
    conditions: list[RuleCondition]
    template_id: str
    channels: list[str] | None = None
    priority: str = "high"
    cooldown_seconds: int = Field(300, ge=0, le=2_147_483_647)


class EvaluateRequest(BaseModel):
    """Supply finite metric values for the caller's active alert rules."""

    model_config = ConfigDict(allow_inf_nan=False)

    metrics: dict[str, float]


class PreferencesRequest(BaseModel):
    """Update only the supplied notification settings for this account."""

    enabled_channels: list[str] | None = None
    digest_frequency: str | None = None
    quiet_hours_start: int | None = None
    quiet_hours_end: int | None = None
    muted_categories: list[str] | None = None


class EscalationRequest(BaseModel):
    """Store a named sequence of escalation stages for the caller."""

    name: str
    stages: list[dict[str, Any]] = []


@router.get("/templates")
def list_templates() -> Any:
    """List templates with their supported legacy notification channels."""
    return {"templates": scrub_legacy_template_channels(_get_inmem().list_templates())}


@router.get("/templates/{template_id}")
def get_template(template_id: str) -> Any:
    """Return a template and its supported channels or 404."""
    t = _get_inmem().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return scrub_legacy_template_channels([t])[0]


@router.post("/send")
def send_notification(
    req: SendRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Create a legacy non-email notification for the authenticated user.

    The ``context`` is kept as the notification's metadata, so a key named like a body reading,
    at any depth (see :func:`fluctara.privacy.biometric_routes.is_biometric_name`), needs the
    explicit ``PUR-BIOMETRIC`` choice; withdrawing the choice deletes such notifications.
    """
    if any(is_biometric_name(key) for key in nested_keys(req.context)):
        require_biometric_choice(user_id)
    channels = _validated_channels(req.channels)
    rendered = _get_inmem().send(
        user_id,
        req.template_id,
        req.context,
        channels,
        req.priority,
        req.category,
    )
    preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(user_id)
    if preferences is not None:
        rendered.channels = apply_preferences(
            channels=rendered.channels,
            category=rendered.category,
            preferences=preferences,
        )
    ensure_orm_user(db, user_id)
    return ORMNotificationStore(db).send(
        user_id,
        rendered.title,
        rendered.body,
        rendered.channels[0] if rendered.channels else "in_app",
        template_id=rendered.template_id,
        channels=rendered.channels,
        priority=rendered.priority,
        category=rendered.category,
        metadata=rendered.metadata,
    )


@router.get("")
def list_notifications(
    user_id: str = Depends(get_current_user_id),
    limit: ListLimit = 50,
    status: str | None = None,
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """List notifications newest first, optionally by ``status``, with ``limit`` from 1 to 200."""
    return {"notifications": engine.list_for_user(user_id, limit, status)}


@router.get("/unread_count")
def unread_count(
    user_id: str = Depends(get_current_user_id),
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """Count the caller's delivered notifications that have not been read."""
    return {"unread": engine.unread_count(user_id)}


@router.get("/stats")
def user_stats(
    user_id: str = Depends(get_current_user_id),
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """Count all notifications and report unread, read and dismissed totals."""
    return engine.user_stats(user_id)


@router.post("/{notification_id}/read")
def mark_read(
    notification_id: str,
    user_id: str = Depends(get_current_user_id),
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """Mark an owned notification read or return 404."""
    if not engine.mark_read(notification_id, user_id=user_id):
        raise HTTPException(404, "Notification not found")
    return {"read": True}


@router.post("/{notification_id}/dismiss")
def dismiss(
    notification_id: str,
    user_id: str = Depends(get_current_user_id),
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """Mark an owned notification dismissed while keeping it in the inbox."""
    if not engine.dismiss(notification_id, user_id=user_id):
        raise HTTPException(404, "Notification not found")
    return {"dismissed": True}


@router.post("/read_all")
def mark_all_read(
    user_id: str = Depends(get_current_user_id),
    engine: ORMNotificationStore = Depends(_engine),
) -> Any:
    """Mark the caller's unread deliveries read and return the number changed."""
    count = engine.mark_all_read(user_id)
    return {"marked_read": count}


@router.post("/rules")
def create_rule(
    req: RuleRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Save a rule for the caller. Explicit email delivery is rejected."""
    channels = _validated_channels(req.channels)
    ensure_orm_user(db, user_id)
    rule = ORMNotificationRuleStore(db).create_rule(
        name=req.name,
        user_id=user_id,
        conditions=[condition.model_dump(mode="json") for condition in req.conditions],
        template_id=req.template_id,
        channels=channels,
        priority=req.priority,
        cooldown_seconds=req.cooldown_seconds,
    )
    return asdict(rule)


@router.get("/rules")
def list_rules(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """List the caller's rules in creation order with their last firing times."""
    return {"rules": ORMNotificationRuleStore(db).list_rules(user_id)}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Delete one owned rule or return 404."""
    if not ORMNotificationRuleStore(db).delete_rule(rule_id, user_id=user_id):
        raise HTTPException(404, "Rule not found")
    return {"deleted": True}


@router.post("/rules/evaluate")
def evaluate_rules(
    req: EvaluateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Evaluate the caller's alert rules against ``metrics`` and keep the notifications they fire.

    A metric named like a body reading (``hrv_rmssd``, ``Heart_Rate`` …, see
    :func:`fluctara.privacy.biometric_routes.is_biometric_name`) needs the explicit
    ``PUR-BIOMETRIC`` choice, because a fired notification keeps the values it was evaluated
    with; other metrics need none.
    """
    if any(is_biometric_name(name) for name in req.metrics):
        require_biometric_choice(user_id)
    ensure_orm_user(db, user_id)
    rules = ORMNotificationRuleStore(db).evaluate_rules(user_id, req.metrics)
    preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(user_id)
    fired = []
    for rule in rules:
        rendered = _get_inmem().send(
            user_id,
            rule.template_id,
            req.metrics,
            rule.channels,
            rule.priority,
            "alert",
        )
        if preferences is not None:
            rendered.channels = apply_preferences(
                channels=rendered.channels,
                category=rendered.category,
                preferences=preferences,
            )
        fired.append(
            ORMNotificationStore(db).send(
                user_id,
                rendered.title,
                rendered.body,
                rendered.channels[0] if rendered.channels else "in_app",
                template_id=rendered.template_id,
                channels=rendered.channels,
                priority=rendered.priority,
                category=rendered.category,
                metadata=rendered.metadata,
            )
        )
    return {"fired": fired}


@router.post("/escalation")
def create_escalation(
    req: EscalationRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Create a legacy escalation policy for the authenticated user."""
    ensure_orm_user(db, user_id)
    policy = ORMNotificationEscalationStore(db).create_policy(
        user_id=user_id,
        name=req.name,
        stages=req.stages,
    )
    return asdict(policy)


@router.get("/escalation")
def list_escalation(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """List escalation policies for the authenticated user only."""
    return {"policies": ORMNotificationEscalationStore(db).list_policies(user_id)}


@router.get("/preferences")
def get_preferences(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Return the caller's saved preferences or the default settings."""
    return asdict(ORMNotificationPreferenceStore(db).get_preferences(user_id))


@router.put("/preferences")
def update_preferences(
    req: PreferencesRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Merge the supplied settings. Explicit email delivery is rejected."""
    channels = _validated_channels(req.enabled_channels)
    ensure_orm_user(db, user_id)
    prefs = ORMNotificationPreferenceStore(db).update_preferences(
        user_id,
        enabled_channels=channels,
        digest_frequency=req.digest_frequency,
        quiet_hours_start=req.quiet_hours_start,
        quiet_hours_end=req.quiet_hours_end,
        muted_categories=req.muted_categories,
    )
    return asdict(prefs)


def forget_biometric_notifications(user_id: str, db: Session) -> int:
    """Delete ``user_id``'s notifications fired from metrics named like body readings.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`; it clears both the
    database and the in-process notification centre. Returns how many were deleted.
    """
    deleted = ORMNotificationStore(db).delete_with_metadata_keys(user_id, is_biometric_name)
    if _inmem is not None:
        deleted += _inmem.forget_with_metadata_keys(user_id, is_biometric_name)
    return deleted


def erase_user_data(user_id: str) -> int:
    """Forget ``user_id``'s notifications, rules and preferences held by the in-memory centre.

    Account erasure calls this through
    :data:`fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS`, after
    :func:`forget_biometric_notifications` has removed the biometric ones. The database rows
    belong to the SQLAlchemy rights adapter. Returns how many records went.
    """
    if _inmem is None:
        return 0
    return _inmem.erase_user(user_id)


def _validated_channels(channels: list[str] | None) -> list[str] | None:
    """Normalise channel names and report unsupported legacy email as HTTP 400."""
    try:
        return validate_legacy_notification_channels(channels)
    except NotificationChannelPolicyViolation as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "legacy_notification_email_disabled",
                "message": str(exc),
            },
        ) from exc
