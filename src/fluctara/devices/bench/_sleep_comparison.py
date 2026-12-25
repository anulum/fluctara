# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep comparison protocol
"""Compare one consented cloud sleep reading without printing personal data."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import httpx

from fluctara.health_data.consent import covers
from fluctara.health_data.observations import parse_moment

_ROOT = "/api/v1/health-data"


@dataclass(frozen=True)
class SleepSource:
    """Bind each comparison to one tracker provider and its record ID format."""

    provider: str
    label: str
    valid_id: Callable[[str], bool]


@contextmanager
def synthetic_client(origin: str, payload: dict[str, object]) -> Iterator[httpx.Client]:
    """Route the provider adapter to a local server serving one synthetic collection."""
    body = json.dumps(payload).encode()

    class Replay(BaseHTTPRequestHandler):
        """Return synthetic data only on the private loopback port."""

        def log_message(self, format: str, *args: object) -> None:
            """Keep request URLs out of the aggregate report."""

        def do_GET(self) -> None:
            """Return the provider-specific sleep collection."""
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Replay) as server:

        def local(request: httpx.Request) -> None:
            """Send only the synthetic replay to the ephemeral loopback port."""
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            with httpx.Client(
                base_url=origin,
                event_hooks={"request": [local]},
                trust_env=False,
            ) as client:
                yield client
        finally:
            server.shutdown()
            worker.join()


def _duration(value: object, maximum: int) -> float:
    """Require positive finite durations within one day in the supplied unit."""
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 0 < value <= maximum:
        raise ValueError("Invalid sleep duration")
    return float(value)


def summary(mode: str, hours: object, reference: float) -> dict[str, object]:
    """Compare one duration without revealing its time or measurement."""
    minutes = _duration(hours, 24) * 60
    return {
        "mode": mode,
        "samples": 1,
        "absolute_difference_minutes": round(abs(minutes - reference), 2),
        "qualification": "none",
    }


def _reading(
    source: SleepSource, rows: list[dict[str, Any]], grant: str, start: datetime
) -> object:
    """Require one matching sleep identity under the current duration consent."""
    if len(rows) >= 500:
        raise ValueError("Possibly truncated selection")
    (row,) = (
        item for item in rows if item["source"] == source.provider and item["consent_id"] == grant
    )
    if (
        row["type"] != "sleep_duration"
        or row["unit"] != "hours"
        or row["provenance"] != "connected_app"
        or parse_moment(row["started_at"], "sleep") != start
        or not source.valid_id(row["source_record_id"])
    ):
        raise ValueError(f"Invalid {source.label} sleep")
    return row["value"]


def compare(
    source: SleepSource,
    client: httpx.Client,
    start: datetime,
    reference: float,
    *,
    owner_authorized: bool,
) -> dict[str, object]:
    """Validate the request before sync and the connected observation before comparison."""
    if not owner_authorized or client.base_url.scheme != "https":
        raise ValueError("Authorized HTTPS session required")
    if start.utcoffset() is None or not (
        timedelta(0) <= datetime.now(UTC) - start <= timedelta(days=2)
    ):
        raise ValueError("Supply a recent offset-aware sleep start")
    reference = _duration(reference, 1440)
    start = start.astimezone(UTC)
    receipt = (
        client.post(f"{_ROOT}/{source.provider}/sync", follow_redirects=False)
        .raise_for_status()
        .json()
    )
    if receipt["provider"] != source.provider or receipt["has_more"] is not False:
        raise ValueError(f"{source.label} sync incomplete")
    params = {
        "type": "sleep_duration",
        "since": start.isoformat(),
        "until": start.isoformat(),
        "limit": "500",
    }
    observations = (
        client.get(f"{_ROOT}/observations", params=params, follow_redirects=False)
        .raise_for_status()
        .json()
    )
    consents = client.get(f"{_ROOT}/consents", follow_redirects=False).raise_for_status().json()
    (grant,) = (
        row for row in consents["consents"] if covers(row, source.provider, "sleep_duration")
    )
    if not grant["id"] or parse_moment(grant["granted_at"], "grant") > start:
        raise ValueError("Consent must precede sleep")
    hours = _reading(source, observations["observations"], grant["id"], start)
    return summary("live_cloud", hours, reference)


def _live(source: SleepSource, authorized: bool, starting: str) -> dict[str, object]:
    """Read authorization and reference inputs without printing them."""
    if not authorized or not starting:
        raise ValueError("Explicit authorization and time required")
    origin = os.environ["FLUCTARA_BENCH_ORIGIN"]
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/?", origin):
        raise ValueError("An HTTPS origin is required")
    token = os.environ["FLUCTARA_BENCH_SESSION"]
    if not re.fullmatch("[!-~]+", token):
        raise ValueError("Missing session")
    reference = float(os.environ["FLUCTARA_BENCH_REFERENCE_MINUTES"])
    with httpx.Client(
        base_url=origin, headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=60
    ) as client:
        return compare(
            source, client, datetime.fromisoformat(starting), reference, owner_authorized=True
        )


def run(
    source: SleepSource,
    replay: Callable[[], dict[str, object]],
    description: str | None,
    argv: list[str] | None,
) -> int:
    """Print an aggregate comparison or a fixed message with no personal data."""
    parser = argparse.ArgumentParser(
        description=description, allow_abbrev=False, exit_on_error=False
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--replay", action="store_true")
    modes.add_argument("--live", action="store_true")
    parser.add_argument("--owner-authorized", action="store_true")
    parser.add_argument("--sleep-start", default="")
    try:
        args = parser.parse_args(argv)
        result = replay() if args.replay else _live(source, args.owner_authorized, args.sleep_start)
    except (
        argparse.ArgumentError,
        AttributeError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        OverflowError,
        httpx.HTTPError,
        httpx.InvalidURL,
    ):
        print(
            f"{source.label} comparison unavailable. Check consent, sync and inputs.",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result))
    return 0
