# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura cloud protocol bench
"""Compare one complete UTC hour with a reference mean heart rate.

Run with --replay to exercise the adapter on synthetic Oura v2 JSON over
loopback. To sync an existing connection, set FLUCTARA_BENCH_ORIGIN to the
operator's HTTPS origin, FLUCTARA_BENCH_SESSION to the account access token
and FLUCTARA_BENCH_REFERENCE_BPM to the reference mean for that UTC hour.
Run with --live --owner-authorized --hour-ending ISO8601 within 24 hours.

Each distinct Oura sample in the hour has equal weight, regardless of the
interval between samples. The report makes no claim of continuous coverage
or qualification of a physical device.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from statistics import fmean
from threading import Thread
from typing import Any

import httpx

from fluctara.health_data.connectors.oura_records import OuraAdapter
from fluctara.health_data.consent import covers
from fluctara.health_data.observations import parse_moment

_ROOT = "/api/v1/health-data"
_HOUR = timedelta(hours=1)
_REPLAY_END = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)


class _Replay(BaseHTTPRequestHandler):
    """Serve discrete Oura heart rates on loopback."""

    def log_message(self, format: str, *args: object) -> None:
        """Keep request URLs out of the aggregate report."""

    def do_GET(self) -> None:
        """Return three samples at different offsets within the reference hour."""
        points = [
            {
                "timestamp": (_REPLAY_END - timedelta(minutes=minutes)).isoformat(),
                "source": "awake",
                "bpm": bpm,
            }
            for minutes, bpm in ((60, 72), (35, 70), (5, 68))
        ]
        body = json.dumps({"data": points}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _bpm(value: object) -> float:
    """Accept a numeric sample within the tracker range in beats per minute."""
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 20 <= value <= 250:
        raise ValueError("Invalid heart rate")
    return float(value)


def _summary(mode: str, values: list[float], reference: int) -> dict[str, object]:
    """Report the sample mean and absolute deviation without individual readings."""
    mean = fmean(values)
    return {
        "mode": mode,
        "samples": len(values),
        "mean_bpm": round(mean, 2),
        "absolute_difference_bpm": round(abs(mean - reference), 2),
        "qualification": "none",
    }


def replay() -> dict[str, object]:
    """Exercise Oura v2 parsing with fixed synthetic readings and a reference of 71."""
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
                base_url="https://api.ouraring.com/",
                event_hooks={"request": [local]},
                trust_env=False,
            ) as client:
                adapter = OuraAdapter(client, ("heart_rate",), _REPLAY_END - _HOUR, _REPLAY_END)
                page = adapter.fetch_page("synthetic", None)
        finally:
            server.shutdown()
            worker.join()
    return _summary("synthetic_replay", [_bpm(row.value) for row in page.records], 71)


def _readings(rows: list[dict[str, Any]], grant: str, end: datetime) -> list[float]:
    """Require distinct Oura samples within the selected hour and active grant."""
    if len(rows) >= 500:
        raise ValueError("Possibly truncated hour")
    readings: list[float] = []
    seen: set[str] = set()
    for row in rows:
        if row["source"] != "oura" or row["consent_id"] != grant:
            continue
        timestamp = parse_moment(row["started_at"], "sample")
        identity = row["source_record_id"]
        instant = timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
        prefix = r"heartrate/(awake|workout|rest|sleep|live|session)/"
        if (
            row["type"] != "heart_rate"
            or row["unit"] != "bpm"
            or row["provenance"] != "connected_app"
            or not end - _HOUR <= timestamp < end
            or not re.fullmatch(prefix + re.escape(instant), identity)
            or identity in seen
        ):
            raise ValueError("Invalid Oura series")
        seen.add(identity)
        readings.append(_bpm(row["value"]))
    if not readings:
        raise ValueError("No fresh Oura samples")
    return readings


def compare_live(
    client: httpx.Client, end: datetime, reference: int, *, owner_authorized: bool
) -> dict[str, object]:
    """Sync the authorized account and compare only its requested hour.

    The caller owns the authenticated HTTPS client. Redirects are disabled on
    every request. An incomplete sync or ambiguous active grant fails closed.
    """
    if not owner_authorized or client.base_url.scheme != "https":
        raise ValueError("Authorized HTTPS session required")
    if end.utcoffset() is None or not timedelta(0) <= datetime.now(UTC) - end <= 24 * _HOUR:
        raise ValueError("Supply a recent offset-aware hour end")
    _bpm(reference)
    end = end.astimezone(UTC)
    if end.minute or end.second or end.microsecond:
        raise ValueError("Supply a whole UTC hour boundary")
    receipt = client.post(f"{_ROOT}/oura/sync", follow_redirects=False).raise_for_status().json()
    if receipt["provider"] != "oura" or receipt["has_more"] is not False:
        raise ValueError("Oura sync incomplete")
    params = {
        "type": "heart_rate",
        "since": (end - _HOUR).isoformat(),
        "until": (end - timedelta(microseconds=1)).isoformat(),
        "limit": "500",
    }
    observations = (
        client.get(f"{_ROOT}/observations", params=params, follow_redirects=False)
        .raise_for_status()
        .json()
    )
    consents = client.get(f"{_ROOT}/consents", follow_redirects=False).raise_for_status().json()
    (grant,) = (row for row in consents["consents"] if covers(row, "oura", "heart_rate"))
    if not grant["id"] or parse_moment(grant["granted_at"], "grant") > end - _HOUR:
        raise ValueError("Consent must cover the entire hour")
    values = _readings(observations["observations"], grant["id"], end)
    return _summary("live_cloud", values, reference)


def _live(authorized: bool, ending: str) -> dict[str, object]:
    """Load the authorised server and reference settings for one comparison."""
    if not authorized or not ending:
        raise ValueError("Explicit authorization and time required")
    origin = os.environ["FLUCTARA_BENCH_ORIGIN"]
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/?", origin):
        raise ValueError("An HTTPS origin is required")
    token = os.environ["FLUCTARA_BENCH_SESSION"]
    if not re.fullmatch("[!-~]+", token):
        raise ValueError("Missing session")
    reference = int(os.environ["FLUCTARA_BENCH_REFERENCE_BPM"])
    with httpx.Client(
        base_url=origin, headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=60
    ) as client:
        return compare_live(
            client, datetime.fromisoformat(ending), reference, owner_authorized=True
        )


def main(argv: list[str] | None = None) -> int:
    """Print an aggregate comparison or a fixed message with no personal data."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, exit_on_error=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--replay", action="store_true")
    modes.add_argument("--live", action="store_true")
    parser.add_argument("--owner-authorized", action="store_true")
    parser.add_argument("--hour-ending", default="")
    try:
        args = parser.parse_args(argv)
        result = replay() if args.replay else _live(args.owner_authorized, args.hour_ending)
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
        print("Oura comparison unavailable. Check consent, sync and inputs.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
