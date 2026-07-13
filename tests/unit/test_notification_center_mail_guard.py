# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notification Center Mail Guard
"""Direct production-engine tests for legacy notification email channel blocking."""

from __future__ import annotations

import pytest

from fluctara.notifications.center import NotificationCenter
from fluctara.notifications.channel_policy import NotificationChannelPolicyViolation


def test_builtin_milestone_template_no_longer_defaults_to_email() -> None:
    """The built-in milestone template cannot claim email delivery by default."""
    notification = NotificationCenter().send(
        "user-1",
        "evs_milestone",
        {"score": 91},
    )

    assert notification.channels == ["in_app", "push"]


@pytest.mark.parametrize(
    "operation",
    [
        "send",
        "create_rule",
        "update_preferences",
    ],
)
def test_direct_engine_email_channel_requests_fail_closed(operation: str) -> None:
    """Direct engine callers cannot bypass the route-level email channel guard."""
    engine = NotificationCenter()

    with pytest.raises(NotificationChannelPolicyViolation, match="compliant mail outbox"):
        if operation == "send":
            engine.send("user-1", "system_alert", {}, ["email"])
        elif operation == "create_rule":
            engine.create_rule(
                "Email rule",
                "user-1",
                [{"metric": "score", "operator": "gt", "threshold": 10}],
                "system_alert",
                ["email"],
            )
        else:
            engine.update_preferences("user-1", ["email"])
