# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar cloud protocol bench
"""Compare one Polar sleep duration against a reference in minutes.

Run --replay for a synthetic session over loopback. For a live comparison,
set FLUCTARA_BENCH_ORIGIN to the operator's HTTPS origin, FLUCTARA_BENCH_SESSION
to the account access token and FLUCTARA_BENCH_REFERENCE_MINUTES to the
reference time asleep in minutes. Supply --live --owner-authorized
--sleep-start ISO8601 with the exact offset-aware start within 48 hours.

Only the absolute difference is reported. A cloud comparison cannot qualify
a physical device or establish the accuracy of sleep stage classification.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx

from fluctara.devices.bench import _sleep_comparison as bench
from fluctara.health_data.connectors.polar_records import PolarAdapter

_START = datetime(2025, 1, 1, 22, tzinfo=UTC)


def _valid_id(value: str) -> bool:
    """Require the canonical result date used by the AccessLink sleep adapter."""
    if not value.startswith("sleep/"):
        return False
    day = value.removeprefix("sleep/")
    try:
        return date.fromisoformat(day).isoformat() == day
    except ValueError:
        return False


_SOURCE = bench.SleepSource("polar", "Polar", _valid_id)


def replay() -> dict[str, object]:
    """Subtract one hour awake from an eight-hour night and compare with 425 minutes."""
    night = {
        "date": "2025-01-02",
        "polar_user": "https://www.polaraccesslink.com/v3/users/42",
        "sleep_start_time": _START.isoformat(),
        "sleep_end_time": (_START + timedelta(hours=8)).isoformat(),
        "total_interruption_duration": 3600,
    }
    with bench.synthetic_client("https://www.polaraccesslink.com/", {"nights": [night]}) as client:
        adapter = PolarAdapter(
            client, ("sleep_duration",), _START, _START + timedelta(days=1), "42"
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
