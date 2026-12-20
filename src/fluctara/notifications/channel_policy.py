# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification Channel Policy
"""Channel safety policy for legacy in-app notification routes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

DISABLED_LEGACY_EMAIL_CHANNEL = "email"


class NotificationChannelPolicyViolation(ValueError):
    """Raised when a legacy notification request asks for fake email delivery."""


def validate_legacy_notification_channels(channels: Iterable[str] | None) -> list[str] | None:
    """Validate explicit legacy notification channels.

    Parameters
    ----------
    channels : Iterable[str] | None
        Optional channel names supplied by the API caller.

    Returns
    -------
    list[str] | None
        A normalised list when channels were provided, otherwise ``None``.

    Raises
    ------
    NotificationChannelPolicyViolation
        If the request contains the disabled legacy ``email`` channel.
    """
    if channels is None:
        return None
    normalised = [_normalise_channel(channel) for channel in channels]
    if DISABLED_LEGACY_EMAIL_CHANNEL in normalised:
        raise NotificationChannelPolicyViolation(
            "legacy notification email channel is disabled; use the compliant mail outbox"
        )
    return normalised


def scrub_legacy_template_channels(templates: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return template dictionaries without legacy email default channels."""
    scrubbed: list[dict[str, Any]] = []
    for template in templates:
        row = dict(template)
        row["default_channels"] = [
            channel
            for channel in _string_list(row.get("default_channels", []))
            if _normalise_channel(channel) != DISABLED_LEGACY_EMAIL_CHANNEL
        ]
        scrubbed.append(row)
    return scrubbed


def _normalise_channel(channel: object) -> str:
    return str(channel).strip().lower()


def _string_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable):
        return [str(item) for item in value]
    return []
