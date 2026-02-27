# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.notifications.engine import NotificationEngine


def test_list_builtin_templates():
    eng = NotificationEngine()
    templates = eng.list_templates()
    assert len(templates) >= 4
    ids = [t["template_id"] for t in templates]
    assert "session_complete" in ids


def test_get_template():
    eng = NotificationEngine()
    result = eng.get_template("session_complete")
    assert result is not None
    assert result["name"] == "Session Complete"
    assert eng.get_template("nonexistent") is None


def test_create_template():
    eng = NotificationEngine()
    tpl = eng.create_template("Custom", "Alert: {metric}", "{metric} reached {value}")
    assert tpl.template_id.startswith("tpl_")
    assert eng.get_template(tpl.template_id) is not None


def test_send_notification():
    eng = NotificationEngine()
    notif = eng.send("u1", "session_complete", {"protocol": "focus", "duration_min": "30"})
    assert notif.notification_id
    assert notif.status == "delivered"
    assert "30" in notif.body


def test_list_notifications():
    eng = NotificationEngine()
    eng.send("u1", "session_complete", {"protocol": "focus", "duration_min": "30"})
    eng.send("u1", "evs_milestone", {"score": "85"})
    eng.send("u2", "session_complete", {})
    u1_notifs = eng.list_notifications("u1")
    assert len(u1_notifs) == 2


def test_mark_read():
    eng = NotificationEngine()
    notif = eng.send("u1", "session_complete", {})
    assert eng.mark_read(notif.notification_id) is True
    result = eng.get_notification(notif.notification_id)
    assert result["status"] == "read"


def test_dismiss():
    eng = NotificationEngine()
    notif = eng.send("u1", "session_complete", {})
    assert eng.dismiss(notif.notification_id) is True
    result = eng.get_notification(notif.notification_id)
    assert result["status"] == "dismissed"


def test_mark_all_read():
    eng = NotificationEngine()
    eng.send("u1", "session_complete", {})
    eng.send("u1", "evs_milestone", {"score": "90"})
    count = eng.mark_all_read("u1")
    assert count == 2
    assert eng.unread_count("u1") == 0


def test_unread_count():
    eng = NotificationEngine()
    eng.send("u1", "session_complete", {})
    eng.send("u1", "session_complete", {})
    assert eng.unread_count("u1") == 2
    eng.mark_all_read("u1")
    assert eng.unread_count("u1") == 0


def test_user_stats():
    eng = NotificationEngine()
    n1 = eng.send("u1", "session_complete", {})
    eng.send("u1", "session_complete", {})
    eng.mark_read(n1.notification_id)
    stats = eng.user_stats("u1")
    assert stats["total"] == 2
    assert stats["read"] == 1
    assert stats["unread"] == 1


def test_create_alert_rule():
    eng = NotificationEngine()
    rule = eng.create_rule(
        "High Stress",
        "u1",
        [{"metric": "stress", "operator": "gt", "threshold": 80.0}],
        "system_alert",
    )
    assert rule.rule_id
    assert len(rule.conditions) == 1


def test_evaluate_rules_fires():
    eng = NotificationEngine()
    eng.create_rule(
        "Stress Alert",
        "u1",
        [{"metric": "stress", "operator": "gte", "threshold": 70.0}],
        "system_alert",
    )
    fired = eng.evaluate_rules("u1", {"stress": 85.0})
    assert len(fired) == 1


def test_evaluate_rules_no_fire():
    eng = NotificationEngine()
    eng.create_rule(
        "Stress Alert",
        "u1",
        [{"metric": "stress", "operator": "gt", "threshold": 80.0}],
        "system_alert",
    )
    fired = eng.evaluate_rules("u1", {"stress": 50.0})
    assert len(fired) == 0


def test_delete_rule():
    eng = NotificationEngine()
    conditions = [{"metric": "hr", "operator": "gt", "threshold": 100}]
    rule = eng.create_rule("Test", "u1", conditions, "system_alert")
    assert eng.delete_rule(rule.rule_id) is True
    assert eng.delete_rule("nonexistent") is False


def test_escalation_policy():
    eng = NotificationEngine()
    stages = [{"delay_min": 5, "action": "email"}, {"delay_min": 15, "action": "sms"}]
    policy = eng.create_escalation_policy("Default", stages)
    assert policy.policy_id
    policies = eng.list_escalation_policies()
    assert len(policies) == 1


def test_user_preferences():
    eng = NotificationEngine()
    prefs = eng.get_preferences("u1")
    assert prefs.user_id == "u1"
    assert "in_app" in prefs.enabled_channels
    updated = eng.update_preferences(
        "u1",
        enabled_channels=["in_app", "email"],
        digest_frequency="daily",
    )
    assert updated.digest_frequency == "daily"
    assert "email" in updated.enabled_channels


def test_muted_category_suppresses_delivery():
    eng = NotificationEngine()
    eng.update_preferences("u1", muted_categories=["marketing"])
    notif = eng.send("u1", "session_complete", {}, category="marketing")
    assert notif.channels == []
