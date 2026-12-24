# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings notification subscriptions and delivery
"""Register Withings notification groups and authenticate form callbacks.

The per-binding query token proves possession of the callback URL. It does
not sign the body. Use the event only to schedule an authorised provider read.
See https://developer.withings.com/developer-guide/v3/data-api/notifications/.
"""

from __future__ import annotations

import hmac
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qsl

import httpx

_NOTIFY = "https://wbsapi.withings.net/notify"
_GROUPS = ("1", "4", "16", "44")
_TOKEN = r"[A-Za-z0-9._~-]{1,255}"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_CALLBACK = rf"https://(?:{_LABEL}\.)+[A-Za-z]{{2,63}}(?::(?:80|443))?/[^?#\\\s]*\?token={_TOKEN}"


class WithingsWebhookError(ValueError):
    """Report failures without disclosing callback tokens or provider data."""


@dataclass(frozen=True, repr=False)
class WithingsEvent:
    """Carry the appli code and either a civil day or two epoch-second bounds."""

    health_user_id: str
    data_type: str
    start: str
    end: str


def _field(value: object, pattern: str) -> str:
    """Reject missing and malformed values without rewriting identifiers."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise WithingsWebhookError("Invalid Withings field")
    return value


def _event(body: bytes) -> WithingsEvent:
    """Decode one notification with unique keys and ordered time bounds."""
    pairs = parse_qsl(body.decode("ascii"), strict_parsing=True, errors="strict", max_num_fields=32)
    form = dict(pairs)
    if len(form) != len(pairs):
        raise WithingsWebhookError("Duplicate Withings field")
    user = _field(form.get("userid"), r"[1-9][0-9]{0,18}")
    if int(user) >= 2**63:
        raise WithingsWebhookError("Invalid Withings user identifier")
    group = form.get("appli", "")
    if group not in _GROUPS:
        raise WithingsWebhookError("Unknown Withings category")
    if group == "16":
        day = date.fromisoformat(_field(form.get("date"), r"[0-9]{4}-[0-9]{2}-[0-9]{2}"))
        return WithingsEvent(user, group, day.isoformat(), day.isoformat())
    start = _field(form.get("startdate"), r"0|[1-9][0-9]{0,9}")
    end = _field(form.get("enddate"), r"0|[1-9][0-9]{0,9}")
    if int(start) > int(end):
        raise WithingsWebhookError("Reversed Withings interval")
    return WithingsEvent(user, group, start, end)


class WithingsWebhook:
    """Authenticate one callback using the binding's URL-safe secret."""

    def __init__(self, secret: str) -> None:
        """Store the expected query token for constant-time comparison."""
        self._secret = _field(secret, _TOKEN)

    def verify(self, token: str | None, body: bytes) -> WithingsEvent:
        """Check the token and form size before interpreting provider identifiers."""
        if not hmac.compare_digest(self._secret, _field(token, _TOKEN)):
            raise WithingsWebhookError("Invalid Withings token")
        return parse_event(body)


def parse_event(body: bytes) -> WithingsEvent:
    """Extract an untrusted account claim for lookup before token verification."""
    if len(body) > 16384:
        raise WithingsWebhookError("Oversized Withings notification")
    try:
        return _event(body)
    except ValueError:
        pass
    raise WithingsWebhookError("Invalid Withings notification")


def validate_callback(url: str) -> str:
    """Check the complete HTTPS callback including the binding-specific query token."""
    return _field(_field(url, r"[!-~]{1,255}"), _CALLBACK)


@dataclass(frozen=True, repr=False)
class _Subscriptions:
    """Reconcile only the requested groups of one exact callback URL."""

    client: httpx.Client
    access_token: str
    callback_url: str

    def _request(self, action: str, group: str = "") -> object:
        """POST to the fixed Notify endpoint and require a successful provider status."""
        headers = {"Authorization": f"Bearer {self.access_token}", "Accept-Encoding": "identity"}
        form = {"action": action}
        if group:
            form.update(callbackurl=self.callback_url, appli=group)
        if action == "subscribe":
            form["comment"] = "Fluctara"
        try:
            with self.client.stream(
                "POST", _NOTIFY, headers=headers, data=form, follow_redirects=False, timeout=15
            ) as response:
                response.raise_for_status()
                payload = bytearray()
                for chunk in response.iter_raw():
                    if len(payload) + len(chunk) > 65536:
                        raise WithingsWebhookError("Oversized Withings response")
                    payload.extend(chunk)
            result = json.loads(payload)
            if (
                isinstance(result, dict)
                and type(result.get("status")) is int
                and result["status"] == 0
            ):
                return result.get("body")
        except httpx.HTTPError, ValueError, RecursionError:
            pass
        raise WithingsWebhookError("Withings notification request failed")

    def pending(self, groups: tuple[str, ...], *, remove: bool) -> tuple[str, ...]:
        """List registrations once and select only changes to this binding."""
        _field(self.access_token, r"[!-~]{1,8192}")
        validate_callback(self.callback_url)
        if not groups or not set(groups).issubset(_GROUPS):
            raise WithingsWebhookError("Invalid Withings categories")
        body = self._request("list")
        if not isinstance(body, dict) or not isinstance(profiles := body.get("profiles"), list):
            raise WithingsWebhookError("Invalid Withings subscriptions")
        active: set[str] = set()
        for row in profiles:
            if not isinstance(row, dict) or not isinstance(row.get("callbackurl"), str):
                raise WithingsWebhookError("Invalid Withings subscription")
            if row["callbackurl"] == self.callback_url:
                active.add(_field(str(row.get("appli")), r"[0-9]+"))
        return tuple(group for group in dict.fromkeys(groups) if (group in active) == remove)

    def register(self, groups: tuple[str, ...]) -> None:
        """Undo only registrations made by this call if a later group fails."""
        added: list[str] = []
        try:
            for group in self.pending(groups, remove=False):
                self._request("subscribe", group)
                added.append(group)
        except WithingsWebhookError:
            self.revoke(reversed(added))
            raise

    def revoke(self, groups: Iterable[str]) -> None:
        """Try every removal even if one fails, then report incomplete cleanup."""
        failed = False
        for group in groups:
            try:
                self._request("revoke", group)
            except WithingsWebhookError:
                failed = True
        if failed:
            raise WithingsWebhookError("Incomplete Withings subscription cleanup")


def subscribe(
    client: httpx.Client, access_token: str, callback_url: str, groups: tuple[str, ...]
) -> None:
    """Register missing categories and preserve existing subscriptions on failure."""
    _Subscriptions(client, access_token, callback_url).register(groups)


def unsubscribe(
    client: httpx.Client, access_token: str, callback_url: str, groups: tuple[str, ...]
) -> None:
    """Remove only existing categories for this exact binding."""
    service = _Subscriptions(client, access_token, callback_url)
    service.revoke(service.pending(groups, remove=True))
