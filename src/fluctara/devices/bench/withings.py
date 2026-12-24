# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings cloud protocol bench
"""Compare a single Withings body mass reading with a reference in kilograms.

Run --replay for a synthetic Getmeas request over loopback. For a live
comparison set FLUCTARA_BENCH_ORIGIN to the operator's HTTPS origin,
FLUCTARA_BENCH_SESSION to the account access token and
FLUCTARA_BENCH_REFERENCE_KG to the reference mass. Supply --live
--owner-authorized --measured-at ISO8601 with the exact offset-aware time
of a measurement within the past 48 hours.

Only the absolute difference is reported. The comparison does not qualify
a physical device.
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

from fluctara.health_data.connectors.withings_records import WithingsAdapter
from fluctara.health_data.consent import covers
from fluctara.health_data.observations import parse_moment

_ROOT = "/api/v1/health-data"
_START = datetime(2025, 1, 1, 22, tzinfo=UTC)


class _Replay(BaseHTTPRequestHandler):
    """Serve one synthetic Withings weight on loopback."""

    def log_message(self, format: str, *args: object) -> None:
        """Keep request URLs out of the aggregate report."""

    def do_POST(self) -> None:
        """Return a device measurement in thousandths of a kilogram."""
        self.rfile.read(int(self.headers["Content-Length"]))
        group = {
            "grpid": 123,
            "date": int(_START.timestamp()),
            "category": 1,
            "attrib": 0,
            "measures": [{"type": 1, "unit": -3, "value": 72100}],
        }
        body = json.dumps({"status": 0, "body": {"measuregrps": [group]}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _mass(value: object) -> float:
    """Accept only numeric masses in the tracker range in kilograms."""
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 1 <= value <= 500:
        raise ValueError("Invalid body mass")
    return float(value)


def _summary(mode: str, measured: object, reference: float) -> dict[str, object]:
    """Compare a single reading without revealing its time or value."""
    return {
        "mode": mode,
        "samples": 1,
        "absolute_difference_kg": round(abs(_mass(measured) - reference), 3),
        "qualification": "none",
    }


def replay() -> dict[str, object]:
    """Compare synthetic Withings data to a 72.2 kg reference."""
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
                base_url="https://wbsapi.withings.net/",
                event_hooks={"request": [local]},
                trust_env=False,
            ) as client:
                adapter = WithingsAdapter(
                    client, ("body_mass",), _START, _START + timedelta(days=1)
                )
                page = adapter.fetch_page("synthetic", None)
        finally:
            server.shutdown()
            worker.join()
    (row,) = page.records
    return _summary("synthetic_replay", row.value, 72.2)


def _reading(rows: list[dict[str, Any]], grant: str, start: datetime) -> object:
    """Require one Withings weight group under the current body mass consent."""
    if len(rows) >= 500:
        raise ValueError("Possibly truncated selection")
    (row,) = (item for item in rows if item["source"] == "withings" and item["consent_id"] == grant)
    if (
        row["type"] != "body_mass"
        or row["unit"] != "kg"
        or row["provenance"] != "connected_app"
        or parse_moment(row["started_at"], "measurement") != start
        or not re.fullmatch(r"measure/[1-9][0-9]{0,18}/1", row["source_record_id"])
    ):
        raise ValueError("Invalid Withings measurement")
    return row["value"]


def compare_live(
    client: httpx.Client, start: datetime, reference: float, *, owner_authorized: bool
) -> dict[str, object]:
    """Sync an authorised account and compare the requested measurement.

    Parameters
    ----------
    client : httpx.Client
        Caller-owned authenticated HTTPS client for Fluctara.
    start : datetime
        Exact measurement time with offset, within the past 48 hours.
    reference : float
        Independently measured reference in kilograms.
    owner_authorized : bool
        Explicit authorisation to sync and compare this account.

    Returns
    -------
    dict[str, object]
        Absolute error in kilograms without identifiers or raw readings.

    Raises
    ------
    ValueError
        If the request lacks permission or a single eligible measurement record.
    """
    if not owner_authorized or client.base_url.scheme != "https":
        raise ValueError("Authorised HTTPS session required")
    if start.utcoffset() is None or not (
        timedelta(0) <= datetime.now(UTC) - start <= timedelta(days=2)
    ):
        raise ValueError("Supply a recent offset-aware measurement time")
    reference = _mass(reference)
    start = start.astimezone(UTC)
    receipt = (
        client.post(f"{_ROOT}/withings/sync", follow_redirects=False).raise_for_status().json()
    )
    if receipt["provider"] != "withings" or receipt["has_more"] is not False:
        raise ValueError("Withings sync incomplete")
    params = {
        "type": "body_mass",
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
    (grant,) = (row for row in consents["consents"] if covers(row, "withings", "body_mass"))
    if not grant["id"] or parse_moment(grant["granted_at"], "grant") > start:
        raise ValueError("Consent must precede measurement")
    mass = _reading(observations["observations"], grant["id"], start)
    return _summary("live_cloud", mass, reference)


def _live(authorized: bool, starting: str) -> dict[str, object]:
    """Read authorisation and reference inputs without printing them."""
    if not authorized or not starting:
        raise ValueError("Explicit authorisation and time required")
    origin = os.environ["FLUCTARA_BENCH_ORIGIN"]
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/?", origin):
        raise ValueError("An HTTPS origin is required")
    token = os.environ["FLUCTARA_BENCH_SESSION"]
    if not re.fullmatch("[!-~]+", token):
        raise ValueError("Missing session")
    reference = float(os.environ["FLUCTARA_BENCH_REFERENCE_KG"])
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
    parser.add_argument("--measured-at", default="")
    try:
        args = parser.parse_args(argv)
        result = replay() if args.replay else _live(args.owner_authorized, args.measured_at)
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
        print("Withings comparison unavailable. Check consent, sync and inputs.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
