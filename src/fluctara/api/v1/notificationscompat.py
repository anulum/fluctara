# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification & Alerting Standalone Compatibility
"""Standalone-compatible /api/v3/notifications/* routes.

Mirrors the contract surface of CCW Standalone `add_phase59_endpoints.py`
— templates, notifications send/list/read/dismiss/digest, alert rules
with conditions and evaluation, escalation policies, and per-user
preferences.

**Authorisation (lead first):**
- Authentication is enforced by the global ``AuthMiddleware`` (this
  prefix is not exempt), so an anonymous request is 401 before any
  handler runs. On top of that: per-user routes (send, inbox, prefs)
  are scoped to the caller's token, and alert RULES are owner-scoped
  (a foreign rule reads as an indistinguishable missing rule — the
  one genuine authorisation control here, since the middleware only
  authenticates). Templates, escalation policies and the status
  aggregate are tenant-global operator configuration (identity, not
  ownership); their per-handler ``get_current_user_id`` is
  defence-in-depth over the middleware and makes the requirement
  explicit in the publicly-served OpenAPI schema.

**Caveats (lead first):**
- Closed-form stub only — there is NO real delivery channel (email,
  push, SMS, webhook). Notifications are stored in-memory and
  immediately marked as DELIVERED. The "digest" returns the same
  stored notifications grouped by user.
- Alert rules use a simple operator comparison against a flat
  metric_values dict; there is NO real metric ingestion pipeline,
  NO time-window aggregation, NO real anomaly detection.
- Escalation policies are stored but never automatically executed —
  the standalone runs them via background workers that the compat
  shim does not implement.
- Cooldown is applied at evaluation time but uses wall-clock UTC
  rather than a synchronised scheduler.
- Tests cover the API contract and record expiry. Notification delivery
  remains outside this compatibility service.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.api.retention import AccountRecords, checked
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.notifications.compat_v3_store import V3NotificationCompatStore
from fluctara.notifications.metadata_keys import metadata_number_problem, nested_keys
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.biometric_routes import is_biometric_name

router = APIRouter(prefix="/api/v3/notifications", tags=["notifications"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase59_notification_alerting.py
# -----------------------------------------------------------------------------


class DeliveryChannel(StrEnum):
    """Supported notification delivery channel identifiers."""

    IN_APP = "in_app"
    EMAIL = "email"
    PUSH = "push"
    WEBHOOK = "webhook"
    SMS = "sms"


class NotifPriority(StrEnum):
    """Priority tiers for dispatched notifications and alert rules."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class NotifStatus(StrEnum):
    """Lifecycle states of a stored user notification."""

    PENDING = "pending"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    DISMISSED = "dismissed"


class AlertOperator(StrEnum):
    """Comparison operators supported by alert rule threshold conditions."""

    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EQ = "eq"
    NEQ = "neq"


class AlertRuleStatus(StrEnum):
    """Lifecycle states of an owner-scoped alert rule."""

    ACTIVE = "active"
    PAUSED = "paused"
    TRIGGERED = "triggered"


class DigestFrequency(StrEnum):
    """Notification digest delivery cadence options."""

    REALTIME = "realtime"
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
#: Most tenant-global templates and escalation policies the process keeps (since 2026-12-01).
MAX_TEMPLATES = 500
MAX_ESCALATIONS = 200
#: Longest template subject and body, in characters.
MAX_TEMPLATE_SUBJECT = 1_000
MAX_TEMPLATE_BODY = 20_000

_templates: dict[str, dict[str, Any]] = {}
_notifications: dict[str, dict[str, Any]] = {}
_rules = AccountRecords[str, dict[str, Any]](lambda _, rule: rule["owner_id"])
_escalations: dict[str, dict[str, Any]] = {}
_user_prefs: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _parse_channels(values: list[str]) -> list[str]:
    return [_parse_enum(c, DeliveryChannel, "channel").value for c in values]


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class SendNotifRequest(BaseModel):
    """Request payload for storing a direct notification in the caller's inbox."""

    title: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1)
    channel: str = "in_app"
    priority: str = "normal"
    template_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SendFromTemplateRequest(BaseModel):
    """Request payload for rendering and dispatching a stored notification template."""

    template_id: str
    variables: dict[str, str] = Field(default_factory=dict)
    channel_override: str | None = None


class CreateTemplateRequest(BaseModel):
    """Request payload for registering a reusable notification template (bounded since 2026-12)."""

    name: str = Field(..., min_length=1, max_length=200)
    subject: str = Field(..., min_length=1, max_length=MAX_TEMPLATE_SUBJECT)
    body: str = Field(..., min_length=1, max_length=MAX_TEMPLATE_BODY)
    channels: list[Annotated[str, Field(max_length=40)]] = Field(
        default_factory=lambda: ["in_app"], max_length=10
    )
    priority: str = Field("normal", max_length=40)
    variables: list[Annotated[str, Field(max_length=100)]] = Field(
        default_factory=list, max_length=50
    )


class AlertCondition(BaseModel):
    """Typed single-metric threshold condition for alert evaluation."""

    model_config = ConfigDict(allow_inf_nan=False)
    metric: str
    operator: str
    threshold: float


class CreateAlertRuleRequest(BaseModel):
    """Request payload for creating an owner-scoped threshold alert rule."""

    name: str = Field(..., min_length=1, max_length=200)
    conditions: list[dict[str, Any]] = Field(..., min_length=1)
    template_id: str | None = None
    channels: list[str] = Field(default_factory=lambda: ["in_app"])
    priority: str = "high"
    cooldown_minutes: int = Field(60, ge=0, le=10_000)


class EvaluateAlertRequest(BaseModel):
    """Finite metric snapshot submitted to evaluate an owned alert rule."""

    model_config = ConfigDict(allow_inf_nan=False)
    metric_values: dict[str, float]

    @field_validator("metric_values", mode="before")
    @classmethod
    def _reject_boolean_metrics(cls, value: Any) -> Any:
        if isinstance(value, dict):
            for metric_name, metric_val in value.items():
                if isinstance(metric_val, bool):
                    raise ValueError(f"Metric {metric_name!r} must be a finite number")
        return value


class CreateEscalationRequest(BaseModel):
    """Request payload for creating a notification escalation policy (bounded since 2026-12-01)."""

    name: str = Field(..., min_length=1, max_length=200)
    steps: list[dict[str, Any]] = Field(..., min_length=1, max_length=20)


class SetPrefsRequest(BaseModel):
    """Request payload for updating the caller's notification delivery preferences."""

    digest_frequency: str | None = None
    enabled_channels: list[str] | None = None
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    muted_categories: list[str] | None = None


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def status(
    _operator: str = Depends(require_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Report template, notification, rule and escalation totals; operators only.

    The counts span every account on the platform. Availability is answered for everyone
    by the public ``/health`` route.
    """
    with _LOCK:
        total_templates = len(_templates)
        total_rules = len(_rules)
        total_escalations = len(_escalations)
    total_notifications = V3NotificationCompatStore(db).total_count()
    return {
        "status": "healthy",
        "engine": "Notification & Alerting",
        "version": "1.0.0",
        "total_templates": total_templates,
        "total_notifications": total_notifications,
        "total_rules": total_rules,
        "total_escalations": total_escalations,
        "channels": [c.value for c in DeliveryChannel],
    }


# -----------------------------------------------------------------------------
# Templates
# -----------------------------------------------------------------------------


@router.post("/templates")
def create_template(
    request: CreateTemplateRequest,
    _operator: str = Depends(require_operator),
) -> dict[str, Any]:
    """Store a tenant-global notification template; operators only, at most 500.

    Until 2026-12-01 any signed-in account could add templates that every account reads.
    """
    channels = _parse_channels(request.channels)
    priority = _parse_enum(request.priority, NotifPriority, "priority").value
    template_id = f"tpl_{uuid.uuid4().hex[:12]}"
    record = {
        "id": template_id,
        "name": request.name,
        "subject": request.subject,
        "body": request.body,
        "channels": channels,
        "priority": priority,
        "variables": list(request.variables),
        "created_at": _now_iso(),
    }
    with _LOCK:
        if len(_templates) >= MAX_TEMPLATES:
            raise HTTPException(409, f"At most {MAX_TEMPLATES} templates are kept")
        _templates[template_id] = record
    return dict(record)


@router.get("/templates")
def list_templates(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List all stored notification templates."""
    with _LOCK:
        return {"templates": [dict(t) for t in _templates.values()]}


@router.get("/templates/{template_id}")
def get_template(
    template_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one notification template or 404."""
    with _LOCK:
        tpl = _templates.get(template_id)
    if tpl is None:
        raise HTTPException(404, "Template not found")
    return dict(tpl)


# -----------------------------------------------------------------------------
# Notifications
# -----------------------------------------------------------------------------


def _store_notification(
    user_id: str,
    title: str,
    body: str,
    channel: str,
    priority: str,
    template_id: str | None,
    metadata: dict[str, Any],
    db: Session,
) -> dict[str, Any]:
    ensure_orm_user(db, user_id)
    return V3NotificationCompatStore(db).create(
        user_id=user_id,
        title=title,
        body=body,
        channel=channel,
        priority=priority,
        template_id=template_id,
        metadata=metadata,
    )


@router.post("/send")
def send_notification(
    request: SendNotifRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Keep a notification for the caller with its free-form ``metadata``.

    Metadata with a key named like a body reading, at any depth (see
    :func:`fluctara.privacy.biometric_routes.is_biometric_name`), needs the explicit
    ``PUR-BIOMETRIC`` choice; withdrawing the choice deletes such notifications.
    """
    if any(is_biometric_name(key) for key in nested_keys(request.metadata)):
        require_biometric_choice(user_id)
    if problem := metadata_number_problem(request.metadata):
        raise HTTPException(status_code=422, detail=problem)
    channel = _parse_enum(request.channel, DeliveryChannel, "channel").value
    priority = _parse_enum(request.priority, NotifPriority, "priority").value
    record = _store_notification(
        user_id,
        request.title,
        request.body,
        channel,
        priority,
        request.template_id,
        request.metadata,
        db,
    )
    return dict(record)


def _render_template_body(body: str, variables: dict[str, str]) -> str:
    rendered = body
    for k, v in variables.items():
        rendered = rendered.replace("{{" + k + "}}", v)
    return rendered


@router.post("/send-template")
def send_from_template(
    request: SendFromTemplateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Render one of the caller's templates and keep the notification with its ``variables``.

    A variable named like a body reading needs the explicit ``PUR-BIOMETRIC`` choice; withdrawing
    the choice deletes such notifications.
    """
    if any(is_biometric_name(name) for name in request.variables):
        require_biometric_choice(user_id)
    with _LOCK:
        tpl = _templates.get(request.template_id)
    if tpl is None:
        raise HTTPException(404, "Template not found")
    override_channel = (
        _parse_enum(request.channel_override, DeliveryChannel, "channel_override").value
        if request.channel_override
        else None
    )
    target_channels = [override_channel] if override_channel is not None else tpl["channels"]
    rendered = _render_template_body(tpl["body"], request.variables)
    notifs = [
        _store_notification(
            user_id,
            tpl["subject"],
            rendered,
            ch,
            tpl["priority"],
            request.template_id,
            {"variables": request.variables},
            db,
        )
        for ch in target_channels
    ]
    return {"notifications": notifs}


@router.get("/user/{path_user_id}")
def get_user_notifications(
    path_user_id: str,
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List the caller's own notifications, optionally filtered by lifecycle status."""
    # Notifications are private; serve the token user's own inbox.
    del path_user_id
    st = _parse_enum(status, NotifStatus, "status").value if status else None
    return {
        "notifications": V3NotificationCompatStore(db).list_for_user(
            user_id,
            status=st,
            limit=limit,
        )
    }


@router.get("/user/{path_user_id}/unread-count")
def unread_count(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the count of unread notifications in the caller's inbox."""
    del path_user_id
    return {"unread": V3NotificationCompatStore(db).unread_count(user_id)}


@router.post("/{notif_id}/read")
def mark_read(
    notif_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark one caller-owned notification as read, or 400 when missing or ineligible."""
    if not V3NotificationCompatStore(db).mark_read(notif_id, user_id=user_id):
        raise HTTPException(400, "Cannot mark as read")
    return {"ok": True}


@router.post("/user/{path_user_id}/read-all")
def mark_all_read(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark every unread non-dismissed notification in the caller's inbox as read."""
    del path_user_id
    return {"marked": V3NotificationCompatStore(db).mark_all_read(user_id)}


@router.post("/{notif_id}/dismiss")
def dismiss(
    notif_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dismiss one caller-owned notification, or 404 when missing or foreign."""
    if not V3NotificationCompatStore(db).dismiss(notif_id, user_id=user_id):
        raise HTTPException(404, "Notification not found")
    return {"ok": True}


@router.get("/user/{path_user_id}/stats")
def user_stats(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return notification status breakdown statistics for the caller's inbox."""
    del path_user_id
    return V3NotificationCompatStore(db).stats(user_id)


@router.get("/user/{path_user_id}/digest")
def get_digest(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return up to 500 non-dismissed notifications for the caller's digest view."""
    del path_user_id
    items = V3NotificationCompatStore(db).list_for_user(
        user_id,
        limit=500,
        include_dismissed=False,
    )
    return {"notifications": items}


# -----------------------------------------------------------------------------
# Alert rules
# -----------------------------------------------------------------------------


def _validate_conditions(
    raw_conditions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for c in raw_conditions:
        metric = c.get("metric")
        operator = c.get("operator")
        threshold = c.get("threshold")
        if not isinstance(metric, str) or not metric:
            raise HTTPException(400, "Condition missing metric")
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold)
        ):
            raise HTTPException(400, "Condition threshold must be a finite number")
        op = _parse_enum(str(operator), AlertOperator, "operator").value
        parsed.append({"metric": metric, "operator": op, "threshold": float(threshold)})
    return parsed


@router.post("/rules")
def create_alert_rule(
    request: CreateAlertRuleRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create an owner-scoped threshold alert rule after validating its conditions."""
    conditions = _validate_conditions(request.conditions)
    channels = _parse_channels(request.channels)
    priority = _parse_enum(request.priority, NotifPriority, "priority").value
    rule_id = f"rul_{uuid.uuid4().hex[:12]}"
    record = {
        "id": rule_id,
        "name": request.name,
        "owner_id": user_id,
        "conditions": conditions,
        "template_id": request.template_id,
        "channels": channels,
        "priority": priority,
        "cooldown_minutes": request.cooldown_minutes,
        "status": AlertRuleStatus.ACTIVE.value,
        "created_at": _now_iso(),
        "last_triggered_at": None,
    }
    # Reserve room for the first delivery time so an accepted rule can still fire.
    checked({**record, "last_triggered_at": record["created_at"]})
    with _LOCK:
        _rules[rule_id] = record
    return dict(record)


@router.get("/rules")
def list_alert_rules(
    owner_id: str | None = Query(None),
    status: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List alert rules owned by the caller, optionally filtered by status."""
    # A caller lists only its own alert rules; the `owner_id` query is accepted
    # for contract parity but a user may never enumerate another owner's rules.
    del owner_id
    st = _parse_enum(status, AlertRuleStatus, "status").value if status else None
    with _LOCK:
        items = [
            dict(_rules[rid])
            for rid in _rules.keys_for(user_id)
            if st is None or _rules[rid]["status"] == st
        ]
    return {"rules": items}


@router.get("/rules/{rule_id}")
def get_alert_rule(
    rule_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one caller-owned alert rule, or 404 when missing or foreign."""
    with _LOCK:
        rule = _rules.get(rule_id)
    # A non-owned rule is indistinguishable from a missing one (its conditions
    # and owner id must not leak to another caller).
    if rule is None or rule["owner_id"] != user_id:
        raise HTTPException(404, "Rule not found")
    return dict(rule)


@router.post("/rules/{rule_id}/pause")
def pause_rule(
    rule_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Pause an active caller-owned alert rule, or 400 when missing, foreign or paused."""
    with _LOCK:
        rule = _rules.get(rule_id)
        # Fold a non-owned rule into the conflated 400 so it reads identically to
        # a missing/already-paused rule — a caller cannot pause another's alerting.
        if (
            rule is None
            or rule["owner_id"] != user_id
            or rule["status"] == AlertRuleStatus.PAUSED.value
        ):
            raise HTTPException(400, "Cannot pause rule")
        rule["status"] = AlertRuleStatus.PAUSED.value
    return {"ok": True}


@router.post("/rules/{rule_id}/resume")
def resume_rule(
    rule_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Resume a paused caller-owned alert rule, or 400 when missing, foreign or active."""
    with _LOCK:
        rule = _rules.get(rule_id)
        if (
            rule is None
            or rule["owner_id"] != user_id
            or rule["status"] == AlertRuleStatus.ACTIVE.value
        ):
            raise HTTPException(400, "Cannot resume rule")
        rule["status"] = AlertRuleStatus.ACTIVE.value
    return {"ok": True}


def _operator_check(value: float, operator: str, threshold: float) -> bool:
    if operator == AlertOperator.GT.value:
        return value > threshold
    if operator == AlertOperator.GTE.value:
        return value >= threshold
    if operator == AlertOperator.LT.value:
        return value < threshold
    if operator == AlertOperator.LTE.value:
        return value <= threshold
    if operator == AlertOperator.EQ.value:
        return value == threshold
    return value != threshold


def _conditions_met(conditions: list[dict[str, Any]], metric_values: dict[str, float]) -> bool:
    for c in conditions:
        if c["metric"] not in metric_values:
            return False
        if not _operator_check(metric_values[c["metric"]], c["operator"], c["threshold"]):
            return False
    return True


@router.post("/rules/{rule_id}/evaluate")
def evaluate_alert(
    rule_id: str,
    request: EvaluateAlertRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate one of the caller's alert rules and keep the notifications it fires.

    A fired notification renders the metric values into its text and keeps them in its metadata,
    so a metric named like a body reading needs the explicit ``PUR-BIOMETRIC`` choice and such
    notifications are deleted when the choice is withdrawn.
    """
    if any(is_biometric_name(name) for name in request.metric_values):
        require_biometric_choice(user_id)
    with _LOCK:
        rule = _rules.get(rule_id)
        # Only the rule owner may evaluate it — otherwise a caller could read a
        # victim's conditions (via a probe) and inject alert notifications into
        # the owner's inbox. A non-owned rule reads as missing.
        if rule is None or rule["owner_id"] != user_id:
            raise HTTPException(404, "Rule not found")
        if rule["status"] != AlertRuleStatus.ACTIVE.value:
            return {"triggered": False, "notifications": []}
        # cooldown check
        last = rule["last_triggered_at"]
        if last is not None:
            elapsed = _now() - datetime.fromisoformat(last)
            if elapsed < timedelta(minutes=rule["cooldown_minutes"]):
                return {"triggered": False, "notifications": []}
        if not _conditions_met(rule["conditions"], request.metric_values):
            return {"triggered": False, "notifications": []}
        rule["last_triggered_at"] = _now_iso()
    notifs = [
        _store_notification(
            rule["owner_id"],
            f"Alert: {rule['name']}",
            f"Triggered by metrics: {request.metric_values}",
            ch,
            rule["priority"],
            rule["template_id"],
            {"rule_id": rule_id, "metric_values": request.metric_values},
            db,
        )
        for ch in rule["channels"]
    ]
    return {"triggered": True, "notifications": notifs}


# -----------------------------------------------------------------------------
# Escalation policies
# -----------------------------------------------------------------------------


@router.post("/escalation")
def create_escalation(
    request: CreateEscalationRequest,
    _operator: str = Depends(require_operator),
) -> dict[str, Any]:
    """Store a tenant-global escalation policy; operators only, at most 200.

    Until 2026-12-01 any signed-in account could add policies that every account reads.
    """
    pol_id = f"esc_{uuid.uuid4().hex[:12]}"
    record = {
        "id": pol_id,
        "name": request.name,
        "steps": list(request.steps),
        "created_at": _now_iso(),
    }
    with _LOCK:
        if len(_escalations) >= MAX_ESCALATIONS:
            raise HTTPException(409, f"At most {MAX_ESCALATIONS} escalation policies are kept")
        _escalations[pol_id] = record
    return dict(record)


@router.get("/escalation")
def list_escalation(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List all stored escalation policies."""
    with _LOCK:
        return {"policies": [dict(p) for p in _escalations.values()]}


# -----------------------------------------------------------------------------
# User preferences
# -----------------------------------------------------------------------------


@router.post("/preferences")
def set_prefs(
    request: SetPrefsRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the authenticated caller's digest cadence, channels, and quiet hours."""
    digest = (
        _parse_enum(request.digest_frequency, DigestFrequency, "digest_frequency").value
        if request.digest_frequency
        else "realtime"
    )
    enabled = (
        _parse_channels(request.enabled_channels)
        if request.enabled_channels is not None
        else [DeliveryChannel.IN_APP.value]
    )
    record = {
        "user_id": user_id,
        "digest_frequency": digest,
        "enabled_channels": enabled,
        "quiet_hours_start": request.quiet_hours_start,
        "quiet_hours_end": request.quiet_hours_end,
        "muted_categories": list(request.muted_categories or []),
        "updated_at": _now_iso(),
    }
    with _LOCK:
        _user_prefs[user_id] = checked(record)
    return dict(record)


@router.get("/preferences/{path_user_id}")
def get_prefs(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's notification preferences, or defaults when never configured."""
    del path_user_id
    with _LOCK:
        prefs = _user_prefs.get(user_id)
    if prefs is None:
        # Default preferences for never-set user
        return {
            "user_id": user_id,
            "digest_frequency": DigestFrequency.REALTIME.value,
            "enabled_channels": [DeliveryChannel.IN_APP.value],
            "quiet_hours_start": None,
            "quiet_hours_end": None,
            "muted_categories": [],
            "updated_at": None,
        }
    return dict(prefs)


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory notification preferences and alert rules.

    Durable v3 notification rows live in ``V3NotificationCompatStore`` and are
    erased by ``CMP-GENERIC``; templates and escalation policies are tenant-global.
    """
    removed = 0
    with _LOCK:
        if _user_prefs.pop(user_id, None) is not None:
            removed += 1
        owned_rules = _rules.keys_for(user_id)
        for rid in owned_rules:
            del _rules[rid]
            removed += 1
    return removed
