# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Notification Channel Policy
"""Focused tests for legacy notification channel safety policy."""

from __future__ import annotations

import pytest

from fluctara.notifications.channel_policy import (
    NotificationChannelPolicyViolation,
    scrub_legacy_template_channels,
    validate_legacy_notification_channels,
)


def test_validate_channels_normalises_none_and_rejects_email() -> None:
    """Explicit channels are normalised and legacy email is fail-closed."""
    assert validate_legacy_notification_channels(None) is None
    assert validate_legacy_notification_channels([" In_App ", "PUSH"]) == ["in_app", "push"]

    with pytest.raises(NotificationChannelPolicyViolation, match="compliant mail outbox"):
        validate_legacy_notification_channels([" EMAIL "])


def test_scrub_templates_handles_string_iterable_and_malformed_defaults() -> None:
    """Template scrubbing removes email from varied legacy channel shapes."""
    scrubbed = scrub_legacy_template_channels(
        [
            {"template_id": "string", "default_channels": "email"},
            {"template_id": "list", "default_channels": ["in_app", "email", "push"]},
            {"template_id": "missing"},
            {"template_id": "object", "default_channels": object()},
        ]
    )

    assert scrubbed == [
        {"template_id": "string", "default_channels": []},
        {"template_id": "list", "default_channels": ["in_app", "push"]},
        {"template_id": "missing", "default_channels": []},
        {"template_id": "object", "default_channels": []},
    ]
