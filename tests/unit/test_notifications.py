# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notifications
"""Tests for the notification and alerting engine.

Covers built-in and custom templates, sending with template rendering plus the
preference channel filter and muted-category suppression, listing with the
status filter, read/dismiss/mark-all with their not-found and non-delivered
paths, unread counts and user stats, alert rule creation, listing, deletion
and evaluation including the other-user/inactive skip, the cooldown window and
the missing-metric guard, escalation policies, and preference updates across
every field. The engine is pure in-memory state with no Rust path.
"""

from __future__ import annotations

import pytest

from fluctara.notifications.center import NotificationCenter
from fluctara.notifications.channel_policy import NotificationChannelPolicyViolation
from tests.unit._optional import must


def test_list_builtin_templates() -> None:
    eng = NotificationCenter()
    templates = eng.list_templates()
    assert len(templates) >= 4
    ids = [t["template_id"] for t in templates]
    assert "session_complete" in ids


def test_get_template() -> None:
    eng = NotificationCenter()
    result = eng.get_template("session_complete")
    assert result is not None
    assert result["name"] == "Session Complete"
    assert eng.get_template("nonexistent") is None


def test_create_template() -> None:
    eng = NotificationCenter()
    tpl = eng.create_template("Custom", "Alert: {metric}", "{metric} reached {value}")
    assert tpl.template_id.startswith("tpl_")
    assert eng.get_template(tpl.template_id) is not None


def test_render_leaves_the_existing_inbox_and_template_unchanged() -> None:
    """Rendering many database messages leaves only the explicit in-memory delivery."""
    centre = NotificationCenter()
    saved = centre.send("listener", "device_disconnect", {"device_name": "Band"})
    for score in range(1024):
        rendered = centre.render("listener", "evs_milestone", {"score": score})
        assert rendered.body == f"Congratulations! Your EVS score hit {score}."
        assert rendered.metadata == {"score": score}
        assert rendered.channels == ["in_app", "push"]
        rendered.channels.clear()
    assert centre.unread_count("listener") == 1
    assert centre.get_notification(rendered.notification_id) is None
    assert centre.list_notifications("listener") == [centre.get_notification(saved.notification_id)]
    assert centre.erase_user("listener") == 1


def test_send_notification() -> None:
    eng = NotificationCenter()
    notif = eng.send("u1", "session_complete", {"protocol": "focus", "duration_min": "30"})
    assert notif.notification_id
    assert notif.status == "delivered"
    assert "30" in notif.body


def test_list_notifications() -> None:
    eng = NotificationCenter()
    eng.send("u1", "session_complete", {"protocol": "focus", "duration_min": "30"})
    eng.send("u1", "evs_milestone", {"score": "85"})
    eng.send("u2", "session_complete", {})
    u1_notifs = eng.list_notifications("u1")
    assert len(u1_notifs) == 2


def test_mark_read() -> None:
    eng = NotificationCenter()
    notif = eng.send("u1", "session_complete", {})
    assert eng.mark_read(notif.notification_id) is True
    result = eng.get_notification(notif.notification_id)
    assert must(result)["status"] == "read"


def test_dismiss() -> None:
    eng = NotificationCenter()
    notif = eng.send("u1", "session_complete", {})
    assert eng.dismiss(notif.notification_id) is True
    result = eng.get_notification(notif.notification_id)
    assert must(result)["status"] == "dismissed"


def test_mark_all_read() -> None:
    eng = NotificationCenter()
    eng.send("u1", "session_complete", {})
    eng.send("u1", "evs_milestone", {"score": "90"})
    count = eng.mark_all_read("u1")
    assert count == 2
    assert eng.unread_count("u1") == 0


def test_unread_count() -> None:
    eng = NotificationCenter()
    eng.send("u1", "session_complete", {})
    eng.send("u1", "session_complete", {})
    assert eng.unread_count("u1") == 2
    eng.mark_all_read("u1")
    assert eng.unread_count("u1") == 0


def test_user_stats() -> None:
    eng = NotificationCenter()
    n1 = eng.send("u1", "session_complete", {})
    eng.send("u1", "session_complete", {})
    eng.mark_read(n1.notification_id)
    stats = eng.user_stats("u1")
    assert stats["total"] == 2
    assert stats["read"] == 1
    assert stats["unread"] == 1


def test_create_alert_rule() -> None:
    eng = NotificationCenter()
    rule = eng.create_rule(
        "High Stress",
        "u1",
        [{"metric": "stress", "operator": "gt", "threshold": 80.0}],
        "system_alert",
    )
    assert rule.rule_id
    assert len(rule.conditions) == 1


def test_evaluate_rules_fires() -> None:
    eng = NotificationCenter()
    eng.create_rule(
        "Stress Alert",
        "u1",
        [{"metric": "stress", "operator": "gte", "threshold": 70.0}],
        "system_alert",
    )
    fired = eng.evaluate_rules("u1", {"stress": 85.0})
    assert len(fired) == 1


def test_evaluate_rules_no_fire() -> None:
    eng = NotificationCenter()
    eng.create_rule(
        "Stress Alert",
        "u1",
        [{"metric": "stress", "operator": "gt", "threshold": 80.0}],
        "system_alert",
    )
    fired = eng.evaluate_rules("u1", {"stress": 50.0})
    assert len(fired) == 0


def test_delete_rule() -> None:
    eng = NotificationCenter()
    conditions = [{"metric": "hr", "operator": "gt", "threshold": 100}]
    rule = eng.create_rule("Test", "u1", conditions, "system_alert")
    assert eng.delete_rule(rule.rule_id) is True
    assert eng.delete_rule("nonexistent") is False


def test_escalation_policy() -> None:
    eng = NotificationCenter()
    stages = [{"delay_min": 5, "action": "email"}, {"delay_min": 15, "action": "sms"}]
    policy = eng.create_escalation_policy("Default", stages)
    assert policy.policy_id
    policies = eng.list_escalation_policies()
    assert len(policies) == 1


def test_user_preferences() -> None:
    eng = NotificationCenter()
    prefs = eng.get_preferences("u1")
    assert prefs.user_id == "u1"
    assert "in_app" in prefs.enabled_channels
    updated = eng.update_preferences(
        "u1",
        enabled_channels=["in_app"],
        digest_frequency="daily",
    )
    assert updated.digest_frequency == "daily"
    assert updated.enabled_channels == ["in_app"]
    with pytest.raises(NotificationChannelPolicyViolation, match="compliant mail outbox"):
        eng.update_preferences("u1", enabled_channels=["email"])


def test_muted_category_suppresses_delivery() -> None:
    eng = NotificationCenter()
    eng.update_preferences("u1", muted_categories=["marketing"])
    notif = eng.send("u1", "session_complete", {}, category="marketing")
    assert notif.channels == []


def test_send_filters_channels_by_enabled_preferences() -> None:
    eng = NotificationCenter()
    eng.update_preferences("u1", enabled_channels=["in_app"])
    # session_complete defaults to ["in_app", "push"]; push is filtered out.
    notif = eng.send("u1", "session_complete", {})
    assert notif.channels == ["in_app"]


def test_list_notifications_status_filter() -> None:
    eng = NotificationCenter()
    first = eng.send("u1", "session_complete", {})
    eng.send("u1", "session_complete", {})
    eng.mark_read(first.notification_id)
    read = eng.list_notifications("u1", status="read")
    assert len(read) == 1
    assert read[0]["status"] == "read"


def test_mark_read_not_found() -> None:
    assert NotificationCenter().mark_read("nope") is False


def test_dismiss_not_found() -> None:
    assert NotificationCenter().dismiss("nope") is False


def test_mark_all_read_skips_non_delivered_and_other_users() -> None:
    eng = NotificationCenter()
    dismissed = eng.send("u1", "session_complete", {})
    eng.dismiss(dismissed.notification_id)
    eng.send("u2", "session_complete", {})
    assert eng.mark_all_read("u1") == 0


def test_list_rules_filters_by_user() -> None:
    eng = NotificationCenter()
    conditions = [{"metric": "hr", "operator": "gt", "threshold": 100}]
    eng.create_rule("R1", "u1", conditions, "system_alert")
    eng.create_rule("R2", "u2", conditions, "system_alert")
    u1_rules = eng.list_rules("u1")
    assert len(u1_rules) == 1
    assert u1_rules[0]["name"] == "R1"


def test_evaluate_rules_skips_other_user_and_inactive() -> None:
    eng = NotificationCenter()
    conditions = [{"metric": "x", "operator": "gt", "threshold": 0}]
    eng.create_rule("Other", "u2", conditions, "system_alert")
    inactive = eng.create_rule("Inactive", "u1", conditions, "system_alert")
    inactive.active = False
    assert eng.evaluate_rules("u1", {"x": 100}) == []


def test_evaluate_rules_respects_cooldown() -> None:
    eng = NotificationCenter()
    eng.create_rule(
        "Stress",
        "u1",
        [{"metric": "stress", "operator": "gte", "threshold": 70}],
        "system_alert",
        cooldown_seconds=300,
    )
    assert len(eng.evaluate_rules("u1", {"stress": 85})) == 1
    # Second evaluation within the cooldown window does not fire again.
    assert eng.evaluate_rules("u1", {"stress": 85}) == []


def test_evaluate_rules_refires_after_cooldown_elapses() -> None:
    eng = NotificationCenter()
    eng.create_rule(
        "Stress",
        "u1",
        [{"metric": "stress", "operator": "gte", "threshold": 70}],
        "system_alert",
        cooldown_seconds=0,
    )
    # With a zero cooldown the elapsed time always clears the window, so a
    # previously-fired rule fires again on the next evaluation.
    assert len(eng.evaluate_rules("u1", {"stress": 85})) == 1
    assert len(eng.evaluate_rules("u1", {"stress": 85})) == 1


def test_evaluate_rules_missing_metric_does_not_fire() -> None:
    eng = NotificationCenter()
    eng.create_rule(
        "HR",
        "u1",
        [{"metric": "hr", "operator": "gt", "threshold": 100}],
        "system_alert",
    )
    assert eng.evaluate_rules("u1", {"stress": 50}) == []


def test_update_preferences_quiet_hours() -> None:
    eng = NotificationCenter()
    prefs = eng.update_preferences("u1", quiet_hours_start=22, quiet_hours_end=7)
    assert prefs.quiet_hours_start == 22
    assert prefs.quiet_hours_end == 7


def test_erase_user_forgets_only_that_accounts_records() -> None:
    """Erasing one account drops its notifications, rules and preferences and nothing else."""
    center = NotificationCenter()
    center.send("alice", "system_alert", {"alert_title": "One"})
    center.send("alice", "system_alert", {"alert_title": "Two"})
    center.send("bob", "system_alert", {"alert_title": "Bob"})
    condition = [{"metric": "streak_days", "operator": "gt", "threshold": 1}]
    center.create_rule("Alice rule", "alice", condition, "evs_milestone")
    center.create_rule("Bob rule", "bob", condition, "evs_milestone")
    center.update_preferences("alice", digest_frequency="daily")
    center.update_preferences("bob", digest_frequency="weekly")
    center.create_escalation_policy("Shared", [{"after_seconds": 60, "channel": "in_app"}])

    assert center.erase_user("alice") == 4
    assert center.list_notifications("alice") == []
    assert center.list_rules("alice") == []
    assert [n["metadata"] for n in center.list_notifications("bob")] == [{"alert_title": "Bob"}]
    assert [rule["name"] for rule in center.list_rules("bob")] == ["Bob rule"]
    assert center.get_preferences("bob").digest_frequency == "weekly"
    assert len(center.list_escalation_policies()) == 1
    assert center.erase_user("alice") == 0
    assert center.erase_user("nobody") == 0
