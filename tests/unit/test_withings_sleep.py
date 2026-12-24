# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings sleep summaries
"""Exercise consent projections through Withings Getsummary over loopback."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from fluctara.health_data.connectors.core import ConnectorRefused, ImportRecord
from fluctara.health_data.connectors.withings_records import WithingsAdapter
from tests.unit.test_withings_records import Wire
from tests.unit.test_withings_records import wire as wire

_START = datetime(2025, 1, 1, tzinfo=UTC)
_END = _START + timedelta(days=1)
_EPOCH = int(_START.timestamp())
_T0 = "2025-01-01T00:00:00Z"
_SLEEP = {
    "id": 101,
    "completed": True,
    "startdate": _EPOCH,
    "enddate": _EPOCH + 28800,
    "data": {"rr_average": 14, "sleep_score": 82, "total_sleep_time": 25200},
}


def test_completed_sleep_and_grant(wire: Wire) -> None:
    """Import named summaries from completed sessions that start after consent."""
    client, responses, requests = wire
    scope = ("respiratory_rate", "sleep_score", "sleep_duration", "sleep_session")
    adapter = WithingsAdapter(client, scope, _START, _END)
    series = [
        _SLEEP,
        dict(_SLEEP, completed=False),
        dict(_SLEEP, startdate=_EPOCH - 1),
        dict(_SLEEP, startdate=_EPOCH + 85000, enddate=_EPOCH + 90000),
    ]
    responses.append({"status": 0, "body": {"series": series, "more": False}})
    page = adapter.fetch_page("grant", None)
    assert page.records == (
        ImportRecord("respiratory_rate", "sleep/101", _T0, 14),
        ImportRecord("sleep_duration", "sleep/101", _T0, 7),
        ImportRecord("sleep_score", "sleep/101", _T0, 82),
        ImportRecord("sleep_session", "sleep/101", _T0, 28800, "2025-01-01T08:00:00Z"),
    )
    assert not page.has_more and page.skipped == 12
    assert requests[0][:2] == (
        "/v2/sleep",
        {
            "action": ["getsummary"],
            "startdateymd": ["2024-12-31"],
            "enddateymd": ["2025-01-04"],
            "data_fields": ["rr_average,total_sleep_time,sleep_score,total_timeinbed"],
        },
    )


def test_unavailable_or_outlying_metrics(wire: Wire) -> None:
    """Never substitute elapsed time or report physically implausible observations."""
    client, responses, requests = wire
    adapter = WithingsAdapter(client, ("sleep_duration", "respiratory_rate"), _START, _END)
    series = [
        dict(_SLEEP, data={"total_timeinbed": 28800}),
        dict(_SLEEP, data={"total_sleep_time": -1, "rr_average": 61}),
    ]
    responses.append({"status": 0, "body": {"series": series}})
    page = adapter.fetch_page("grant", None)
    assert not page.records and page.skipped == 4
    assert requests[0][1]["data_fields"] == ["rr_average,total_sleep_time"]


def test_invalid_nights(wire: Wire) -> None:
    """Reject invalid identities, timestamps and contradictions in sleep measures."""
    client, responses, _ = wire
    adapter = WithingsAdapter(client, ("sleep_duration",), _START, _END)
    for item in (
        dict(_SLEEP, id=True),
        dict(_SLEEP, startdate=str(_EPOCH)),
        dict(_SLEEP, enddate=_EPOCH),
        dict(_SLEEP, data={"total_sleep_time": True}),
        dict(_SLEEP, data={"total_sleep_time": 28801}),
    ):
        responses.append({"status": 0, "body": {"series": [item]}})
        with pytest.raises(ConnectorRefused):
            adapter.fetch_page("grant", None)
