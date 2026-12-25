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

import re
from datetime import UTC, datetime, timedelta

import httpx

from fluctara.devices.bench import _sleep_comparison as bench
from fluctara.health_data.connectors.whoop_records import WhoopAdapter

_START = datetime(2025, 1, 1, 22, tzinfo=UTC)


def _valid_id(value: str) -> bool:
    """Match a WHOOP v2 sleep identifier as stored by the adapter."""
    return re.fullmatch(r"sleep/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value) is not None


_SOURCE = bench.SleepSource("whoop", "WHOOP", _valid_id)


def replay() -> dict[str, object]:
    """Compare a synthetic WHOOP v2 sleep to a 425-minute reference."""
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
    with bench.synthetic_client("https://api.prod.whoop.com/", {"records": [record]}) as client:
        adapter = WhoopAdapter(
            client, ("sleep_duration",), _START, _START + timedelta(days=1), identity="42"
        )
        (row,) = adapter.fetch_page("synthetic", None).records
    return bench.summary("synthetic_replay", row.value, 425)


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

    Notes
    -----
    The comparison requires permission and exactly one eligible sleep record.
    """
    return bench.compare(_SOURCE, client, start, reference, owner_authorized=owner_authorized)


def main(argv: list[str] | None = None) -> int:
    """Print an aggregate comparison or a fixed message with no personal data."""
    return bench.run(_SOURCE, replay, __doc__, argv)


if __name__ == "__main__":
    raise SystemExit(main())
