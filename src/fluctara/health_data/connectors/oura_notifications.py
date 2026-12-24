# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura webhook verification and subscription management
"""Receive Oura notifications and manage subscriptions via python -m.

Protocol source https://cloud.ouraring.com/v2/docs (Webhook Subscription Routes).
A signed timestamp bounds delivery age. Deduplicate on the event fields in the
consent-bound inbox because a retry can have a new delivery timestamp.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from time import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx

_DATA = ("sleep", "daily_activity")
_EVENTS = ("create", "update", "delete")
_PATH = "/v2/webhook/subscription"
_ID = r"[A-Za-z0-9._~-]{1,256}"


class OuraWebhookError(ValueError):
    """Report failures without disclosing credentials or provider payloads."""


@dataclass(frozen=True, repr=False)
class OuraEvent:
    """Identify an Oura change independently of its delivery attempt."""

    health_user_id: str
    data_type: str
    event_type: str
    object_id: str
    event_time: str


def _field(value: object, pattern: str = r"[!-~]{1,1024}") -> str:
    """Require a bounded string and preserve its exact spelling."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise OuraWebhookError("Invalid Oura field")
    return value


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate keys before interpreting signed identifiers."""
    data = dict(pairs)
    if len(data) != len(pairs):
        raise OuraWebhookError("Duplicate Oura field")
    return data


def _instant(value: object) -> str:
    """Return the UTC representation of an offset-aware provider timestamp."""
    stamp = datetime.fromisoformat(_field(value))
    if stamp.tzinfo is None:
        raise OuraWebhookError("Missing Oura time zone")
    return stamp.astimezone(UTC).isoformat()


class OuraWebhook:
    """Authenticate endpoint challenges and signed event deliveries."""

    def __init__(self, client_secret: str, verification_token: str) -> None:
        """Keep the app signing secret separate from the challenge token."""
        self._key = _field(client_secret).encode()
        self._token = _field(verification_token).encode()

    def challenge(self, verification_token: str | None, challenge: str | None) -> str:
        """Return the value for Oura's JSON challenge response after authentication."""
        if not hmac.compare_digest(_field(verification_token).encode(), self._token):
            raise OuraWebhookError("Invalid Oura verification token")
        return _field(challenge)

    def verify(self, timestamp: str | None, signature: str | None, body: bytes) -> OuraEvent:
        """Authenticate raw bytes within five minutes of the signed delivery time."""
        stamp = _field(timestamp, r"[0-9]{10}(?:[0-9]{3})?")
        delivered = int(stamp) / (1000 if len(stamp) == 13 else 1)
        if len(body) > 16384 or abs(time() - delivered) > 300:
            raise OuraWebhookError("Invalid Oura delivery")
        supplied = bytes.fromhex(_field(signature, r"[a-fA-F0-9]{64}"))
        expected = hmac.digest(self._key, stamp.encode() + body, "sha256")
        if not hmac.compare_digest(expected, supplied):
            raise OuraWebhookError("Invalid Oura signature")
        try:
            data = json.loads(body.decode(), object_pairs_hook=_unique)
            if (
                isinstance(data, dict)
                and data.get("data_type") in _DATA
                and data.get("event_type") in _EVENTS
            ):
                return OuraEvent(
                    _field(data.get("user_id"), _ID),
                    data["data_type"],
                    data["event_type"],
                    _field(data.get("object_id"), _ID),
                    _instant(data.get("event_time")),
                )
        except ValueError, OverflowError, RecursionError:
            pass
        raise OuraWebhookError("Invalid Oura event")


@dataclass(frozen=True)
class _Subscription:
    """Expose only subscription metadata needed for renewal and cancellation."""

    id: str
    data_type: str
    event_type: str
    expiration_time: str


def _metadata(item: object) -> _Subscription:
    """Omit callbacks and any unexpected fields from command output."""
    if not isinstance(item, dict):
        raise OuraWebhookError("Invalid subscription response")
    return _Subscription(
        str(UUID(_field(item.get("id")))),
        _field(item.get("data_type"), _ID),
        _field(item.get("event_type"), _ID),
        _instant(item.get("expiration_time")),
    )


def _request(args: argparse.Namespace, env: Mapping[str, str], origin: str) -> list[_Subscription]:
    """Send one app-authenticated request without following redirects."""
    headers = {
        "User-Agent": "Fluctara/Oura",
        "x-client-id": _field(env.get("FLUCTARA_OURA_CLIENT_ID")),
        "x-client-secret": _field(env.get("FLUCTARA_OURA_CLIENT_SECRET")),
    }
    method, path, status = "GET", _PATH, 200
    payload = None
    if args.action == "create":
        uri = _field(args.callback_url, r"https://[^?#\\\s]{1,2048}")
        parsed = urlsplit(uri)
        if not parsed.hostname or parsed.username is not None or parsed.port == 0:
            raise OuraWebhookError("Invalid Oura callback")
        method, status = "POST", 201
        payload = {
            "callback_url": uri,
            "verification_token": _field(env.get("FLUCTARA_OURA_VERIFICATION_TOKEN")),
            "data_type": args.data_type,
            "event_type": args.event_type,
        }
    elif args.action == "renew":
        method, path = "PUT", f"{_PATH}/renew/{args.id}"
    elif args.action == "delete":
        method, path, status = "DELETE", f"{_PATH}/{args.id}", 204
    with httpx.Client(base_url=origin, headers=headers, trust_env=False, timeout=15) as client:
        response = client.request(method, path, json=payload)
    if response.status_code != status:
        raise OuraWebhookError("Oura subscription request failed")
    if status == 204:
        return []
    data = response.json()
    if args.action != "list":
        return [_metadata(data)]
    if not isinstance(data, list):
        raise OuraWebhookError("Invalid subscription list")
    return [_metadata(item) for item in data]


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str],
    origin: str = "https://api.ouraring.com",
) -> None:
    """Manage one subscription per data type and operation using environment credentials."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    create = actions.add_parser("create")
    create.add_argument("callback_url")
    create.add_argument("data_type", choices=_DATA)
    create.add_argument("event_type", choices=_EVENTS)
    for action in ("renew", "delete"):
        actions.add_parser(action).add_argument("id", type=UUID)
    args = parser.parse_args(argv)
    try:
        rows = _request(args, env, origin)
    except ValueError, OverflowError, RecursionError, httpx.HTTPError:
        parser.error("Oura subscription command failed. Check credentials, arguments and service.")
    print(json.dumps([asdict(row) for row in rows]))


if __name__ == "__main__":
    main(env=os.environ)
