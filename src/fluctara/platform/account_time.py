# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account local time
"""The account's local time: its IANA time-zone preference.

The time zone is the ``time_zone`` key of the account preferences (the profile's
``preferences``), set through ``PATCH /api/v1/auth/preferences``. The app sets it to the
browser's zone at first use and offers a control to change it. Services that choose by
time of day read it through :func:`account_time_zone`. An account without a valid
zone is treated as UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import cache
from types import MappingProxyType
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

TIME_ZONE_PREFERENCE = "time_zone"
"""Key of the IANA time-zone name in the account preferences."""

DEFAULT_TIME_ZONE = "UTC"
"""Zone used for an account that has not set a valid one."""

_MAX_NAME_LENGTH = 64

_NOT_PORTABLE = frozenset({"localtime", "Factory"})
"""Database entries that are not a place: the host's own zone and the "unset" placeholder."""

_IANA_LEGACY_ALIASES: MappingProxyType[str, str] = MappingProxyType(
    {
        "Africa/Asmera": "Africa/Nairobi",
        "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
        "America/Catamarca": "America/Argentina/Catamarca",
        "America/Cordoba": "America/Argentina/Cordoba",
        "America/Godthab": "America/Nuuk",
        "America/Indianapolis": "America/Indiana/Indianapolis",
        "America/Jujuy": "America/Argentina/Jujuy",
        "America/Louisville": "America/Kentucky/Louisville",
        "America/Mendoza": "America/Argentina/Mendoza",
        "Asia/Calcutta": "Asia/Kolkata",
        "Asia/Katmandu": "Asia/Kathmandu",
        "Asia/Rangoon": "Asia/Yangon",
        "Asia/Saigon": "Asia/Ho_Chi_Minh",
        "Atlantic/Faeroe": "Atlantic/Faroe",
        "Europe/Kiev": "Europe/Kyiv",
        "Pacific/Enderbury": "Pacific/Kanton",
        "Pacific/Ponape": "Pacific/Pohnpei",
        "Pacific/Truk": "Pacific/Chuuk",
    }
)
"""Official IANA backward links still returned by browsers on hosts without ``tzdata-legacy``."""


@cache
def _portable_zone_names() -> frozenset[str]:
    """List IANA zone names excluding those in :data:`_NOT_PORTABLE`."""
    return frozenset(available_timezones()) - _NOT_PORTABLE


def valid_time_zone(name: object) -> ZoneInfo | None:
    """Return the IANA zone named ``name``, or ``None`` when it is not one.

    Only a non-empty string of at most 64 characters that the IANA database lists as a zone
    (or an official IANA backward link still emitted by browsers when the host omits
    ``tzdata-legacy``) qualifies. File paths, unknown names, ``posixrules``, the
    host-dependent ``localtime`` and the ``Factory`` placeholder are refused.
    """
    if not isinstance(name, str) or not 0 < len(name) <= _MAX_NAME_LENGTH:
        return None
    portable = _portable_zone_names()
    target = name if name in portable else _IANA_LEGACY_ALIASES.get(name)
    if target is None or target not in portable:
        return None
    try:
        return ZoneInfo(target)
    except ZoneInfoNotFoundError, ValueError:
        return None


def require_time_zone(name: object) -> str:
    """Return ``name`` when it names an IANA zone.

    Parameters
    ----------
    name : object
        Name used to identify the requested resource.

    Returns
    -------
    str
        Validated time zone name.

    Raises
    ------
    ValueError
        If it does not.
    """
    if valid_time_zone(name) is None:
        raise ValueError(f"{name!r} is not an IANA time-zone name, such as 'Europe/Zurich'")
    return str(name)


def account_time_zone(user_id: str | None) -> ZoneInfo:
    """Return the account's time zone or UTC for unknown accounts or invalid or absent zones."""
    if user_id:
        from fluctara.platform.user_store_provider import get_user_store

        user = get_user_store().get_user(user_id)
        preferences = getattr(user, "preferences", None) or {}
        zone = valid_time_zone(preferences.get(TIME_ZONE_PREFERENCE))
        if zone is not None:
            return zone
    return ZoneInfo(DEFAULT_TIME_ZONE)


def account_local_time(user_id: str | None, instant: datetime) -> datetime:
    """Convert an instant to the account clock, interpreting offset-free legacy stamps as UTC."""
    return _local_time(instant, account_time_zone(user_id))


def session_period(instant: datetime, zone: ZoneInfo) -> Literal["morning", "afternoon", "evening"]:
    """Classify a session in the same local intervals for learning, insights and prediction."""
    hour = _local_time(instant, zone).hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


def _local_time(instant: datetime, zone: ZoneInfo) -> datetime:
    """Interpret legacy naive timestamps as UTC before applying the IANA offset."""
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(zone)
