# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP cloud protocol bench
"""Compare one WHOOP sleep duration against a reference in minutes.

Run --replay for a synthetic session over loopback. For a live comparison,
set FLUCTARA_BENCH_ORIGIN to the operator's HTTPS origin, FLUCTARA_BENCH_SESSION
to the account access token and FLUCTARA_BENCH_REFERENCE_MINUTES to the
reference time asleep in minutes. Supply --live --owner-authorized
--sleep-start ISO8601 with the exact offset-aware start within 48 hours.

Only the absolute difference is reported. A cloud comparison cannot qualify
a physical device or establish the accuracy of sleep stage classification.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import httpx

from fluctara.health_data.connectors.whoop_records import WhoopAdapter
from fluctara.health_data.consent import covers
from fluctara.health_data.observations import parse_moment

_ROOT = "/api/v1/health-data"
_START = datetime(2025, 1, 1, 22, tzinfo=UTC)


class _Replay(BaseHTTPRequestHandler):
    """Serve one scored WHOOP sleep on loopback."""

    def log_message(self, format: str, *args: object) -> None:
        """Keep request URLs out of the aggregate report."""

    def do_GET(self) -> None:
        """Return seven hours asleep during an eight-hour session."""
        record = {
            "user_id": 42,
            "id": "ecfc6a15-4661-442f-a9a4-f160dd7afae8",
            "start": _START.isoformat(),
            "end": (_START + timedelta(hours=8)).isoformat(),
            "score_state": "SCORED",
            "score": {
                "stage_summary": {
                    "total_light_sleep_time_milli": 12_600_000,
                    "total_slow_wave_sleep_time_milli": 5_400_000,
                    "total_rem_sleep_time_milli": 7_200_000,
                    "total_awake_time_milli": 3_600_000,
                }
            },
        }
        body = json.dumps({"records": [record]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _duration(value: object, maximum: int) -> float:
    """Require positive finite durations within one day in the supplied unit."""
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 0 < value <= maximum:
        raise ValueError("Invalid sleep duration")
    return float(value)


def _summary(mode: str, hours: object, reference: float) -> dict[str, object]:
    """Compare one duration without revealing its time or measurement."""
    minutes = _duration(hours, 24) * 60
    return {
        "mode": mode,
        "samples": 1,
        "absolute_difference_minutes": round(abs(minutes - reference), 2),
        "qualification": "none",
    }


def replay() -> dict[str, object]:
    """Compare a synthetic WHOOP v2 sleep to a 425-minute reference."""
    with HTTPServer(("127.0.0.1", 0), _Replay) as server:

        def local(request: httpx.Request) -> None:
            """Send only the synthetic replay to the ephemeral loopback port."""
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            with httpx.Client(
                base_url="https://api.prod.whoop.com/",
                event_hooks={"request": [local]},
                trust_env=False,
            ) as client:
                adapter = WhoopAdapter(
                    client, ("sleep_duration",), _START, _START + timedelta(days=1), identity="42"
                )
                page = adapter.fetch_page("synthetic", None)
        finally:
            server.shutdown()
            worker.join()
    (row,) = page.records
    return _summary("synthetic_replay", row.value, 425)


def _reading(rows: list[dict[str, Any]], grant: str, start: datetime) -> object:
    """Require one WHOOP sleep identity under the current duration consent."""
    if len(rows) >= 500:
        raise ValueError("Possibly truncated selection")
    (row,) = (item for item in rows if item["source"] == "whoop" and item["consent_id"] == grant)
    if (
        row["type"] != "sleep_duration"
        or row["unit"] != "hours"
        or row["provenance"] != "connected_app"
        or parse_moment(row["started_at"], "sleep") != start
        or not re.fullmatch(
            r"sleep/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", row["source_record_id"]
        )
    ):
        raise ValueError("Invalid WHOOP sleep")
    return row["value"]


def compare_live(
    client: httpx.Client, start: datetime, reference: float, *, owner_authorized: bool
) -> dict[str, object]:
    """Sync an authorized account and compare the requested sleep.

    Parameters
    ----------
    client : httpx.Client
        Caller-owned authenticated HTTPS client for Fluctara.
    start : datetime
        Exact session start with offset, within the past 48 hours.
    reference : float
        Independently measured minutes asleep during this session.
    owner_authorized : bool
        Explicit authorization to sync and compare this account.

    Returns
    -------
    dict[str, object]
        Absolute error in minutes without identifiers or raw readings.

    Raises
    ------
    ValueError
        If the request lacks permission or a single eligible sleep record.
    """
    if not owner_authorized or client.base_url.scheme != "https":
        raise ValueError("Authorized HTTPS session required")
    if start.utcoffset() is None or not (
        timedelta(0) <= datetime.now(UTC) - start <= timedelta(days=2)
    ):
        raise ValueError("Supply a recent offset-aware sleep start")
    reference = _duration(reference, 1440)
    start = start.astimezone(UTC)
    receipt = client.post(f"{_ROOT}/whoop/sync", follow_redirects=False).raise_for_status().json()
    if receipt["provider"] != "whoop" or receipt["has_more"] is not False:
        raise ValueError("WHOOP sync incomplete")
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
    (grant,) = (row for row in consents["consents"] if covers(row, "whoop", "sleep_duration"))
    if not grant["id"] or parse_moment(grant["granted_at"], "grant") > start:
        raise ValueError("Consent must precede sleep")
    hours = _reading(observations["observations"], grant["id"], start)
    return _summary("live_cloud", hours, reference)


def _live(authorized: bool, starting: str) -> dict[str, object]:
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
        return compare_live(
            client, datetime.fromisoformat(starting), reference, owner_authorized=True
        )


def main(argv: list[str] | None = None) -> int:
    """Print an aggregate comparison or a fixed message with no personal data."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, exit_on_error=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--replay", action="store_true")
    modes.add_argument("--live", action="store_true")
    parser.add_argument("--owner-authorized", action="store_true")
    parser.add_argument("--sleep-start", default="")
    try:
        args = parser.parse_args(argv)
        result = replay() if args.replay else _live(args.owner_authorized, args.sleep_start)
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
        print("WHOOP comparison unavailable. Check consent, sync and inputs.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
