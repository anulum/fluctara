# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification Center
"""Notification centre.

Templates, multi-channel delivery, alert rules, escalation, preferences.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.notifications.channel_policy import validate_legacy_notification_channels
from fluctara.notifications.metadata_keys import nested_keys


class DeliveryChannel(StrEnum):
    """Name the delivery channels represented in notification records.

    The legacy centre rejects an explicit email channel. Real email is
    handled by the application mail outbox.
    """

    IN_APP = "in_app"
    EMAIL = "email"
    PUSH = "push"
    WEBHOOK = "webhook"
    SMS = "sms"


class NotifPriority(StrEnum):
    """Label the urgency carried by a template, rule or notification."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class NotifStatus(StrEnum):
    """Identify the status labels stored on notification records."""

    PENDING = "pending"
    DELIVERED = "delivered"
    READ = "read"
    DISMISSED = "dismissed"
    FAILED = "failed"


class AlertOperator(StrEnum):
    """Name the comparisons supported when evaluating alert conditions."""

    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EQ = "eq"
    NEQ = "neq"


class DigestFrequency(StrEnum):
    """Identify the cadence labels stored in notification preferences."""

    REALTIME = "realtime"
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"


@dataclass
class NotificationTemplate:
    """Store format patterns and channel and priority defaults for a message.

    The centre formats the title and body independently with the supplied
    context, and retains the original pattern when a key is missing.
    """

    template_id: str
    name: str
    title_pattern: str
    body_pattern: str
    default_channels: list[str] = field(default_factory=list)
    default_priority: str = "normal"


@dataclass
class Notification:
    """Store a rendered inbox record and its lifecycle timestamps.

    The record carries the rendering context as metadata, the selected
    channels and UTC timestamps. The caller decides which inbox stores it.
    """

    notification_id: str
    user_id: str
    template_id: str
    title: str
    body: str
    channels: list[str]
    priority: str = "normal"
    status: str = "pending"
    category: str = "system"
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    read_at: str | None = None
    dismissed_at: str | None = None


@dataclass
class AlertCondition:
    """Compare the value of a named metric with a numeric threshold."""

    metric: str
    operator: str
    threshold: float


@dataclass
class AlertRule:
    """Store the account, conditions and message settings for an alert.

    All conditions must match on evaluation. The cooldown is expressed
    in seconds from the last firing recorded by the centre.
    """

    rule_id: str
    name: str
    user_id: str
    conditions: list[AlertCondition]
    template_id: str
    channels: list[str]
    priority: str = "high"
    active: bool = True
    cooldown_seconds: int = 300
    last_fired_at: str | None = None
    created_at: str = ""


@dataclass
class EscalationPolicy:
    """Store a named, ordered list of escalation stage mappings.

    The centre keeps the mappings as configuration and records when the
    policy was created.
    """

    policy_id: str
    name: str
    stages: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""


@dataclass
class UserNotifPreferences:
    """Store the account's channel and notification preferences.

    Enabled channels and muted categories filter the channel list when a
    message is recorded. Digest cadence and quiet hours are stored values.
    """

    user_id: str
    enabled_channels: list[str] = field(default_factory=lambda: ["in_app"])
    digest_frequency: str = "realtime"
    quiet_hours_start: int | None = None
    quiet_hours_end: int | None = None
    muted_categories: list[str] = field(default_factory=list)


_BUILTIN_TEMPLATES = [
    NotificationTemplate(
        "session_complete",
        "Session Complete",
        "Session finished",
        "Your {protocol} session completed. Duration: {duration_min} min.",
        ["in_app", "push"],
        "normal",
    ),
    NotificationTemplate(
        "evs_milestone",
        "EVS Milestone",
        "EVS milestone reached",
        "Congratulations! Your EVS score hit {score}.",
        ["in_app", "push"],
        "normal",
    ),
    NotificationTemplate(
        "device_disconnect",
        "Device Disconnected",
        "Device lost",
        "Device {device_name} disconnected during session.",
        ["in_app", "push"],
        "high",
    ),
    NotificationTemplate(
        "system_alert",
        "System Alert",
        "{alert_title}",
        "{alert_body}",
        ["in_app"],
        "urgent",
    ),
]

OPERATOR_FNS = {
    "gt": lambda v, t: v > t,
    "gte": lambda v, t: v >= t,
    "lt": lambda v, t: v < t,
    "lte": lambda v, t: v <= t,
    "eq": lambda v, t: v == t,
    "neq": lambda v, t: v != t,
}


def _render(pattern: str, ctx: dict[str, Any]) -> str:
    """Fill a template pattern, leaving it intact if a context key is missing."""
    try:
        return pattern.format(**ctx)
    except KeyError:
        return pattern


class NotificationCenter:
    """In-memory notification centre: templates, dispatch, inbox, alert rules, prefs."""

    def __init__(self) -> None:
        """Seed the built-in templates and start with empty inbox state."""
        self._templates: dict[str, NotificationTemplate] = {
            t.template_id: t for t in _BUILTIN_TEMPLATES
        }
        self._notifications: dict[str, Notification] = {}
        self._rules: dict[str, AlertRule] = {}
        self._policies: dict[str, EscalationPolicy] = {}
        self._prefs: dict[str, UserNotifPreferences] = {}

    def list_templates(self) -> list[dict[str, Any]]:
        """Return serialised templates in registration order."""
        return [asdict(t) for t in self._templates.values()]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Return the serialised template, or None for an unknown ID."""
        t = self._templates.get(template_id)
        return asdict(t) if t else None

    def create_template(
        self,
        name: str,
        title_pattern: str,
        body_pattern: str,
        default_channels: list[str] | None = None,
        default_priority: str = "normal",
    ) -> NotificationTemplate:
        """Register a template and return it with its generated ID.

        An omitted or empty default channel list falls back to in-app. The
        title and body patterns are stored for rendering on send.
        """
        tid = f"tpl_{uuid.uuid4().hex[:10]}"
        t = NotificationTemplate(
            tid, name, title_pattern, body_pattern, default_channels or ["in_app"], default_priority
        )
        self._templates[tid] = t
        return t

    def send(
        self,
        user_id: str,
        template_id: str,
        context: dict[str, Any] | None = None,
        channels: list[str] | None = None,
        priority: str | None = None,
        category: str = "system",
    ) -> Notification:
        """Render a notification and retain it in this centre's local inbox.

        Callers with a database inbox use ``render`` instead. Local rules
        use ``send`` so that a new alert affects this centre's unread count.
        """
        notification = self.render(user_id, template_id, context, channels, priority, category)
        self._notifications[notification.notification_id] = notification
        return notification

    def render(
        self,
        user_id: str,
        template_id: str,
        context: dict[str, Any] | None = None,
        channels: list[str] | None = None,
        priority: str | None = None,
        category: str = "system",
    ) -> Notification:
        """Build a delivered record without changing the local inbox.

        Unknown templates use the context title and body, defaulting to
        "Notification" and an empty body. Explicit email channels are
        rejected. When channels are omitted or empty, use the template
        defaults or in-app for an unknown template. Apply local preferences
        and retain an empty list for a muted category. The caller can
        adjust the result's channels without editing the template.
        """
        ctx = context or {}
        tpl = self._templates.get(template_id)
        title = _render(tpl.title_pattern, ctx) if tpl else ctx.get("title", "Notification")
        body = _render(tpl.body_pattern, ctx) if tpl else ctx.get("body", "")
        ch = validate_legacy_notification_channels(channels) or (
            tpl.default_channels.copy() if tpl else ["in_app"]
        )
        pri = priority or (tpl.default_priority if tpl else "normal")

        prefs = self._prefs.get(user_id)
        if prefs:
            if category in prefs.muted_categories:
                ch = []
            else:
                ch = [c for c in ch if c in prefs.enabled_channels]

        return Notification(
            notification_id=uuid.uuid4().hex[:16],
            user_id=user_id,
            template_id=template_id or "",
            title=title,
            body=body,
            channels=ch,
            priority=pri,
            status="delivered",
            category=category,
            metadata=ctx,
            created_at=datetime.now(UTC).isoformat(),
        )

    def get_notification(self, notification_id: str) -> dict[str, Any] | None:
        """Return a serialised record by notification ID, or None if absent.

        Callers that expose this lookup to users enforce account ownership.
        """
        n = self._notifications.get(notification_id)
        return asdict(n) if n else None

    def forget_with_metadata_keys(self, user_id: str, matches: Callable[[str], bool]) -> int:
        """Drop ``user_id``'s notifications with a metadata key ``matches`` accepts (any depth)."""
        # Snapshot the local inbox before removing entries.
        doomed = [
            nid
            for nid, notification in list(self._notifications.items())
            if notification.user_id == user_id
            and any(matches(key) for key in nested_keys(notification.metadata))
        ]
        for nid in doomed:
            del self._notifications[nid]
        return len(doomed)

    def erase_user(self, user_id: str) -> int:
        """Forget every notification, alert rule and preference ``user_id`` holds here.

        Escalation policies belong to no account and stay. Returns how many records went.
        """
        notifications = [
            nid for nid, n in list(self._notifications.items()) if n.user_id == user_id
        ]
        rules = [rid for rid, rule in self._rules.items() if rule.user_id == user_id]
        for nid in notifications:
            del self._notifications[nid]
        for rid in rules:
            del self._rules[rid]
        preferences = 1 if self._prefs.pop(user_id, None) is not None else 0
        return len(notifications) + len(rules) + preferences

    def list_notifications(
        self, user_id: str, limit: int = 50, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Return one account's serialised inbox in descending creation order.

        A nonempty status filters by exact match. Apply the limit as a
        Python slice stop after filtering and sorting.
        """
        out = [n for n in self._notifications.values() if n.user_id == user_id]
        if status:
            out = [n for n in out if n.status == status]
        out.sort(key=lambda n: n.created_at, reverse=True)
        return [asdict(n) for n in out[:limit]]

    def mark_read(self, notification_id: str) -> bool:
        """Mark an existing record read with a fresh UTC timestamp.

        Return whether the ID was present. Callers enforce account ownership.
        """
        n = self._notifications.get(notification_id)
        if not n:
            return False
        n.status = "read"
        n.read_at = datetime.now(UTC).isoformat()
        return True

    def dismiss(self, notification_id: str) -> bool:
        """Dismiss an existing record with a fresh UTC timestamp.

        Return whether the ID was present. Callers enforce account ownership.
        """
        n = self._notifications.get(notification_id)
        if not n:
            return False
        n.status = "dismissed"
        n.dismissed_at = datetime.now(UTC).isoformat()
        return True

    def mark_all_read(self, user_id: str) -> int:
        """Mark the account's delivered records read and return the number changed.

        Every record changed by this call receives the same UTC timestamp.
        """
        now = datetime.now(UTC).isoformat()
        count = 0
        for n in self._notifications.values():
            if n.user_id == user_id and n.status == "delivered":
                n.status = "read"
                n.read_at = now
                count += 1
        return count

    def unread_count(self, user_id: str) -> int:
        """Count the supplied account's records in delivered status."""
        return sum(
            1
            for n in self._notifications.values()
            if n.user_id == user_id and n.status == "delivered"
        )

    def user_stats(self, user_id: str) -> dict[str, Any]:
        """Count the account's total, unread, read and dismissed records.

        Unread means a record in delivered status. Each count is an integer.
        """
        user_notifs = [n for n in self._notifications.values() if n.user_id == user_id]
        return {
            "total": len(user_notifs),
            "unread": sum(1 for n in user_notifs if n.status == "delivered"),
            "read": sum(1 for n in user_notifs if n.status == "read"),
            "dismissed": sum(1 for n in user_notifs if n.status == "dismissed"),
        }

    # --- Alert rules ---

    def create_rule(
        self,
        name: str,
        user_id: str,
        conditions: list[dict[str, Any]],
        template_id: str,
        channels: list[str] | None = None,
        priority: str = "high",
        cooldown_seconds: int = 300,
    ) -> AlertRule:
        """Register an account alert using condition mappings and a template ID.

        The mappings supply the metric, operator and threshold. The channels
        default to in-app and push when omitted or empty. Explicit legacy email
        raises a channel policy violation.
        """
        rid = uuid.uuid4().hex[:12]
        conds = [AlertCondition(**c) for c in conditions]
        rule = AlertRule(
            rule_id=rid,
            name=name,
            user_id=user_id,
            conditions=conds,
            template_id=template_id,
            channels=validate_legacy_notification_channels(channels) or ["in_app", "push"],
            priority=priority,
            cooldown_seconds=cooldown_seconds,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._rules[rid] = rule
        return rule

    def list_rules(self, user_id: str) -> list[dict[str, Any]]:
        """Return serialised rules for one account in registration order."""
        return [asdict(r) for r in self._rules.values() if r.user_id == user_id]

    def delete_rule(self, rule_id: str) -> bool:
        """Remove a rule by ID and return whether it existed."""
        return self._rules.pop(rule_id, None) is not None

    def evaluate_rules(self, user_id: str, metrics: dict[str, float]) -> list[Notification]:
        """Fire active account rules whose conditions and cooldown permit it.

        A missing metric or unknown operator makes its condition false. Each
        match creates a notification with category alert, stores the metrics
        as its context and updates that rule's last firing timestamp.
        """
        now = datetime.now(UTC)
        fired: list[Notification] = []
        for rule in self._rules.values():
            if rule.user_id != user_id or not rule.active:
                continue
            if rule.last_fired_at:
                elapsed = (now - datetime.fromisoformat(rule.last_fired_at)).total_seconds()
                if elapsed < rule.cooldown_seconds:
                    continue
            if all(self._check_condition(c, metrics) for c in rule.conditions):
                notif = self.send(
                    user_id, rule.template_id, metrics, rule.channels, rule.priority, "alert"
                )
                rule.last_fired_at = now.isoformat()
                fired.append(notif)
        return fired

    @staticmethod
    def _check_condition(cond: AlertCondition, metrics: dict[str, float]) -> bool:
        """Match a local alert only when both its metric and operator are available."""
        val = metrics.get(cond.metric)
        if val is None:
            return False
        fn = OPERATOR_FNS.get(cond.operator)
        return fn(val, cond.threshold) if fn else False

    # --- Escalation ---

    def create_escalation_policy(self, name: str, stages: list[dict[str, Any]]) -> EscalationPolicy:
        """Store the supplied stages with a generated policy ID and UTC timestamp."""
        pid = uuid.uuid4().hex[:12]
        policy = EscalationPolicy(pid, name, stages, datetime.now(UTC).isoformat())
        self._policies[pid] = policy
        return policy

    def list_escalation_policies(self) -> list[dict[str, Any]]:
        """Return the serialised policies in creation order."""
        return [asdict(p) for p in self._policies.values()]

    # --- User preferences ---

    def get_preferences(self, user_id: str) -> UserNotifPreferences:
        """Return the live preference record, creating defaults when first read.

        The default enables only in-app records and stores a realtime digest
        cadence with empty quiet-hour and category settings.
        """
        if user_id not in self._prefs:
            self._prefs[user_id] = UserNotifPreferences(user_id=user_id)
        return self._prefs[user_id]

    def update_preferences(
        self,
        user_id: str,
        enabled_channels: list[str] | None = None,
        digest_frequency: str | None = None,
        quiet_hours_start: int | None = None,
        quiet_hours_end: int | None = None,
        muted_categories: list[str] | None = None,
    ) -> UserNotifPreferences:
        """Apply supplied values to the account's preference record and return it.

        Each None argument preserves its current value. An empty channel or
        muted category list explicitly clears that list. Explicit legacy email
        raises a channel policy violation before the preferences are updated.
        """
        prefs = self.get_preferences(user_id)
        if enabled_channels is not None:
            prefs.enabled_channels = validate_legacy_notification_channels(enabled_channels) or []
        if digest_frequency is not None:
            prefs.digest_frequency = digest_frequency
        if quiet_hours_start is not None:
            prefs.quiet_hours_start = quiet_hours_start
        if quiet_hours_end is not None:
            prefs.quiet_hours_end = quiet_hours_end
        if muted_categories is not None:
            prefs.muted_categories = muted_categories
        return prefs
