# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink webhook delivery and registration
"""Verify AccessLink notifications and manage the client's single webhook.

Polar sends a PING before disclosing the signing key in the creation response.
Only an initial PING may be acknowledged without verifying its signature. It
cannot queue data. After creation install the key in the receiver immediately.
Keep the new private key file outside the repository and never log its contents.
Polar cannot return the key again. Use a separate key from the OAuth secret.

See https://www.polar.com/accesslink-api/#accesslink-webhooks.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

_EVENTS = ("SLEEP", "EXERCISE")
_PATH = "/v3/webhooks"
_ID = r"[A-Za-z0-9_-]{1,128}"


class PolarWebhookError(ValueError):
    """Reject a request without revealing signing keys or personally identifying data."""


@dataclass(frozen=True, repr=False)
class PolarEvent:
    """Keep the sleep date or exercise identifier and the UTC delivery time."""

    health_user_id: str
    event_type: str
    date: str | None
    timestamp: str
    entity_id: str | None


def _field(value: object, pattern: str = r"[!-~]{1,1024}") -> str:
    """Require a bounded string without normalising credential bytes."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise PolarWebhookError("Invalid Polar field")
    return value


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys before using any identity or credential."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise PolarWebhookError("Duplicate Polar field")
    return fields


def _header(headers: Mapping[str, str], name: str) -> str:
    """Require a single case-insensitive occurrence of the requested header."""
    values = [value for key, value in headers.items() if key.lower() == name]
    if len(values) != 1:
        raise PolarWebhookError("Missing or ambiguous Polar header")
    return values[0]


def _event(body: bytes, kind: str) -> PolarEvent | None:
    """Decode signed events without using or retaining a provider-supplied URL."""
    data = json.loads(body.decode(), object_pairs_hook=_unique)
    if not isinstance(data, dict) or data.get("event") != kind:
        raise PolarWebhookError("Polar event mismatch")
    sent = datetime.fromisoformat(_field(data.get("timestamp")))
    if sent.tzinfo is None:
        raise PolarWebhookError("Missing Polar time zone")
    if kind == "PING" and set(data) == {"event", "timestamp"}:
        return None
    user = data.get("user_id")
    if kind not in _EVENTS or type(user) is not int or not 0 < user < 2**63:
        raise PolarWebhookError("Invalid Polar event")
    timestamp = sent.astimezone(UTC).isoformat()
    if kind == "EXERCISE":
        return PolarEvent(str(user), kind, None, timestamp, _field(data.get("entity_id"), _ID))
    day = date.fromisoformat(_field(data.get("date"), r"[0-9]{4}-[0-9]{2}-[0-9]{2}"))
    return PolarEvent(str(user), kind, day.isoformat(), timestamp, None)


def verify_polar_event(body: bytes, headers: Mapping[str, str], secret: str) -> PolarEvent | None:
    """Verify exact bytes before delivery. An empty key permits only a setup PING.

    Deduplicate event fields in the consent-bound inbox. Polar signs the body
    and supplies no separate delivery nonce.
    """
    if len(body) > 16384:
        raise PolarWebhookError("Oversized Polar notification")
    kind = _header(headers, "polar-webhook-event")
    supplied = _field(_header(headers, "polar-webhook-signature"), r"[0-9A-Fa-f]{64}")
    if secret != "" or kind != "PING":
        digest = hmac.digest(_field(secret).encode(), body, "sha256")
        if not hmac.compare_digest(digest, bytes.fromhex(supplied)):
            raise PolarWebhookError("Invalid Polar signature")
    try:
        return _event(body, kind)
    except ValueError, RecursionError, OverflowError:
        pass
    raise PolarWebhookError("Invalid Polar notification")


def _request(
    client: httpx.Client, method: str, suffix: str, status: int, payload: object = None
) -> object:
    """Require the documented status and bound the response from the fixed API."""
    with client.stream(method, _PATH + suffix, json=payload, follow_redirects=False) as reply:
        if reply.status_code != status:
            raise PolarWebhookError("Polar webhook command refused")
        if method != "GET" and status != 201:
            return None
        body = bytearray()
        for chunk in reply.iter_raw():
            if len(body) + len(chunk) > 65536:
                raise PolarWebhookError("Oversized Polar response")
            body.extend(chunk)
    data = json.loads(body, object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise PolarWebhookError("Invalid Polar response")
    return data.get("data")


def _create(client: httpx.Client, args: argparse.Namespace) -> str:
    """Reserve a private file before requesting the single-use signing key."""
    callback = _field(args.callback_url, r"https://[^?#\\\s]{1,2048}")
    parsed = urlsplit(callback)
    if not parsed.hostname or parsed.username is not None or parsed.port == 0:
        raise PolarWebhookError("Invalid Polar callback URL")
    events = list(dict.fromkeys(args.events or _EVENTS))
    if not set(events).issubset(_EVENTS):
        raise PolarWebhookError("Unsupported Polar event")
    path = Path(args.key_file)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as output:
        try:
            data = _request(client, "POST", "", 201, {"events": events, "url": callback})
            if not isinstance(data, dict):
                raise PolarWebhookError("Invalid Polar registration")
            key = _field(data.get("signature_secret_key"))
        except ValueError, RecursionError, httpx.HTTPError:
            path.unlink()
            raise
        output.write(key)
        output.flush()
        os.fsync(output.fileno())
    return _field(data.get("id"), _ID)


def _summary(item: object) -> dict[str, object]:
    """Return public registration metadata without URLs or credentials."""
    if not isinstance(item, dict) or type(item.get("active")) is not bool:
        raise PolarWebhookError("Invalid Polar webhook details")
    events = item.get("events")
    if not isinstance(events, list):
        raise PolarWebhookError("Invalid Polar subscriptions")
    return {
        "id": _field(item.get("id"), _ID),
        "active": item["active"],
        "events": [_field(event, r"[A-Z_]{1,64}") for event in events],
    }


def _command(client: httpx.Client, args: argparse.Namespace) -> object:
    """Dispatch one operation without retrying registration or deletion."""
    if args.action == "create":
        return {"id": _create(client, args)}
    if args.action == "list":
        data = _request(client, "GET", "", 200)
        if not isinstance(data, list):
            raise PolarWebhookError("Invalid Polar registration list")
        return [_summary(row) for row in data]
    if args.action == "delete":
        _request(client, "DELETE", "/" + _field(args.id, _ID), 204)
    else:
        _request(client, "POST", "/" + args.action, 200)
    return {"action": args.action}


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str],
    origin: str = "https://www.polaraccesslink.com",
) -> None:
    """Manage the application webhook using the operator's Polar OAuth credentials."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create")
    create.add_argument("callback_url")
    create.add_argument("key_file", help="New private file for the signing key")
    create.add_argument("events", nargs="*", help="Default to all of " + ", ".join(_EVENTS))
    actions.add_parser("list")
    actions.add_parser("activate")
    actions.add_parser("deactivate")
    actions.add_parser("delete").add_argument("id")
    args = parser.parse_args(argv)
    try:
        auth = (
            _field(env.get("FLUCTARA_POLAR_CLIENT_ID"), r"[!-9;-~]{1,1024}"),
            _field(env.get("FLUCTARA_POLAR_CLIENT_SECRET")),
        )
        with httpx.Client(
            base_url=origin,
            auth=auth,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            trust_env=False,
            timeout=15,
        ) as client:
            result = _command(client, args)
    except ValueError, OSError, RecursionError, httpx.HTTPError:
        parser.error("Polar webhook command failed. Check settings, registration and key file.")
    print(json.dumps(result))


if __name__ == "__main__":
    main(env=os.environ)
