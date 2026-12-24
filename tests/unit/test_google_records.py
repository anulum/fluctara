# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health v4 protocol tests
"""Exercise Google Health pages through a real HTTP connection on loopback."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.health_data.connectors.core import (
    ConnectorRefused,
    ImportRecord,
    ProviderAdapter,
    SyncPage,
)
from fluctara.health_data.connectors.google_records import (
    GOOGLE_TYPES,
    GoogleHealthAdapter,
    google_scopes,
)

_START = datetime(2025, 1, 1, tzinfo=UTC)
_END = _START + timedelta(days=1)
_T0 = "2025-01-01T00:00:00Z"
_T1 = "2025-01-02T00:00:00Z"
_SAMPLE = {"sampleTime": {"physicalTime": _T0}}
_INTERVAL = {"startTime": _T0, "endTime": "2025-01-01T08:00:00Z"}
_HR = {"startTime": _T0, "endTime": "2025-01-01T01:00:00Z", "heartRate": {"beatsPerMinuteAvg": 71}}
_WEIGHT = {"weight": {**_SAMPLE, "weightGrams": 76500}}
_SCOPE = "https://www.googleapis.com/auth/googlehealth."

type Wire = tuple[httpx.Client, list[object], list[tuple[str, dict[str, list[str]], str]]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve queued JSON responses and capture the decoded wire requests."""
    responses: list[object] = []
    requests: list[tuple[str, dict[str, list[str]], str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            query = {key: [str(value)] for key, value in body.items() if key != "range"}
            query.update({key: [value] for key, value in body["range"].items()})
            requests.append((self.path, query, self.headers.get("Authorization", "")))
            self.respond()

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            requests.append((url.path, parse_qs(url.query), self.headers.get("Authorization", "")))
            self.respond()

        def respond(self) -> None:
            response = responses.pop(0)
            payload = json.dumps(response).encode()
            self.send_response(403 if response is None else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            with httpx.Client(base_url=url, trust_env=False) as client:
                yield client, responses, requests
        finally:
            server.shutdown()
            thread.join()


def test_google_read_permissions_and_window(wire: Wire) -> None:
    """Use the smallest permission set and reject invalid grants before HTTP."""
    client, _, requests = wire
    assert google_scopes(tuple(GOOGLE_TYPES)) == (
        _SCOPE + "activity_and_fitness.readonly",
        _SCOPE + "health_metrics_and_measurements.readonly",
        _SCOPE + "sleep.readonly",
    )
    assert google_scopes(("sleep_session", "sleep_duration")) == (_SCOPE + "sleep.readonly",)
    for scope in ((), ("heart_rate", "resting_hr")):
        with pytest.raises(ConnectorRefused):
            google_scopes(scope)
    for start, end in ((_END, _START), (_START, _END.replace(tzinfo=None))):
        with pytest.raises(ConnectorRefused):
            GoogleHealthAdapter(client, ("steps",), start, end)
    assert not requests


def test_google_physical_time_and_units(wire: Wire) -> None:
    """Import exact tracker units and stable identities across every supported type."""
    client, responses, requests = wire
    scope = tuple(GOOGLE_TYPES)
    adapter: ProviderAdapter = GoogleHealthAdapter(client, scope, _START, _END)
    assert adapter.provider == "google_health"
    sleep = {
        "name": "users/123/dataTypes/sleep/dataPoints/night",
        "sleep": {"interval": _INTERVAL, "summary": {"minutesAsleep": "420"}},
    }
    steps = {"steps": {"interval": {"startTime": _T0, "endTime": _T1}, "count": "1234"}}
    rmssd = {"rootMeanSquareOfSuccessiveDifferencesMilliseconds": 54.5}
    breaths = {"fullSleepStats": {"breathsPerMinute": 14.5}}
    responses.extend(
        [
            {"dataPoints": [{"weight": {**_SAMPLE, "weightGrams": 76500}}]},
            {"rollupDataPoints": [_HR]},
            {
                "dataPoints": [
                    {"heartRateVariability": {**_SAMPLE, **rmssd}},
                    {"heartRateVariability": {**_SAMPLE, "standardDeviationMilliseconds": 40}},
                ]
            },
            {"dataPoints": [{"respiratoryRateSleepSummary": {**_SAMPLE, **breaths}}]},
            {"dataPoints": [sleep]},
            {"dataPoints": [steps]},
        ]
    )
    page = SyncPage((), None, True)
    records: list[ImportRecord] = []
    while page.has_more:
        page = adapter.fetch_page("grant", page.next_cursor)
        records.extend(page.records)
    assert [(r.type_id, r.value) for r in records] == [
        ("body_mass", 76.5),
        ("heart_rate", 71),
        ("hrv_rmssd", 54.5),
        ("respiratory_rate", 14.5),
        ("sleep_duration", 7),
        ("sleep_session", 28800),
        ("steps", 1234),
    ]
    assert records[5].started_at == _INTERVAL["startTime"]
    assert records[5].ended_at == _INTERVAL["endTime"]
    assert records[5].source_record_id == sleep["name"]
    assert records[-1].started_at == _T0 and records[-1].ended_at is None
    assert len(requests) == 6
    for (path, query, auth), (kind, field) in zip(
        requests,
        [
            ("weight", "weight.sample_time.physical_time"),
            ("heart-rate", ""),
            ("heart-rate-variability", "heart_rate_variability.sample_time.physical_time"),
            (
                "respiratory-rate-sleep-summary",
                "respiratory_rate_sleep_summary.sample_time.physical_time",
            ),
            ("sleep", "sleep.interval.end_time"),
            ("steps", "steps.interval.start_time"),
        ],
        strict=True,
    ):
        assert auth == "Bearer grant"
        if kind == "heart-rate":
            assert path == "/v4/users/me/dataTypes/heart-rate/dataPoints:rollUp"
            assert query == {
                "startTime": [_T0],
                "endTime": [_T1],
                "pageSize": ["500"],
                "windowSize": ["3600s"],
            }
            continue
        assert path == f"/v4/users/me/dataTypes/{kind}/dataPoints"
        assert query == {
            "pageSize": ["25" if kind == "sleep" else "500"],
            "filter": [f'{field} >= "{_T0}" AND {field} < "{_T1}"'],
        }


def test_google_resume_across_runs(wire: Wire) -> None:
    """Hold query boundaries through pagination and resume at the previous end."""
    client, responses, requests = wire
    adapter = GoogleHealthAdapter(client, ("heart_rate",), _START, _END)
    first = {"rollupDataPoints": [_HR], "nextPageToken": "opaque|+/="}
    responses.extend([first, first, first, {}, {}])
    page = adapter.fetch_page("first", None)
    assert page.has_more and page.next_cursor
    assert adapter.fetch_page("again", None) == page
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("retry", page.next_cursor)
    newer = GoogleHealthAdapter(client, ("heart_rate",), _START, _END + timedelta(days=1))
    previous = newer.fetch_page("second", page.next_cursor)
    assert not previous.has_more
    assert requests[-1][1] == {**requests[0][1], "pageToken": ["opaque|+/="]}
    last = newer.fetch_page("third", previous.next_cursor)
    assert not last.has_more and last.next_cursor
    assert requests[-1][1]["startTime"] == [_T1]
    assert newer.fetch_page("done", last.next_cursor) == last
    for bad in ("invalid", last.next_cursor, page.next_cursor.replace("heart_rate", "steps")):
        with pytest.raises(ConnectorRefused):
            adapter.fetch_page("bad", bad)
    assert len(requests) == 5


def test_google_missing_duration(wire: Wire) -> None:
    """Never infer time asleep from a session with no summary."""
    client, responses, _ = wire
    responses.append({"dataPoints": [{"sleep": {"interval": _INTERVAL}}]})
    adapter = GoogleHealthAdapter(client, ("sleep_duration",), _START, _END)
    assert adapter.fetch_page("token", None).records == ()


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {"error": "forbidden"},
        {"rollupDataPoints": {}},
        {"rollupDataPoints": [_HR] * 501},
        {"nextPageToken": 3},
        {"nextPageToken": "x" * 513},
    ],
)
def test_google_bad_response(wire: Wire, payload: object) -> None:
    """Reject failed requests and unusable pages without returning progress."""
    client, responses, _ = wire
    responses.append(payload)
    adapter = GoogleHealthAdapter(client, ("heart_rate",), _START, _END)
    with pytest.raises(ConnectorRefused, match="^Google Health page refused$"):
        adapter.fetch_page("token", None)


@pytest.mark.parametrize(
    ("key", "point"),
    [
        ("steps", _HR),
        ("heart_rate", {**_HR, "heartRate": None}),
        ("heart_rate", {**_HR, "heartRate": {"beatsPerMinuteAvg": True}}),
        ("heart_rate", {**_HR, "endTime": _T1}),
        ("heart_rate", {**_HR, "startTime": "2025-01-01"}),
        ("body_mass", {**_WEIGHT, "name": "users/me/dataTypes/sleep/dataPoints/abc"}),
        ("body_mass", {**_WEIGHT, "dataSource": False}),
        ("body_mass", {"weight": None}),
        ("body_mass", {"weight": {"sampleTime": {"physicalTime": _T1}, "weightGrams": 70000}}),
        ("body_mass", {"weight": {**_SAMPLE, "weightGrams": True}}),
        ("steps", {"steps": {"interval": {"startTime": _T1, "endTime": _T0}, "count": "1"}}),
        ("sleep_duration", {"sleep": {"interval": _INTERVAL, "summary": []}}),
        ("sleep_duration", {"sleep": {"interval": _INTERVAL, "summary": {"minutesAsleep": True}}}),
    ],
)
def test_google_invalid_record(wire: Wire, key: str, point: object) -> None:
    """Fail closed on an invalid row before exposing any page records."""
    client, responses, _ = wire
    field = "rollupDataPoints" if key == "heart_rate" else "dataPoints"
    responses.append({field: [point]})
    adapter = GoogleHealthAdapter(client, (key,), _START, _END)
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("token", None)


def test_google_chunk_and_replay(wire: Wire) -> None:
    """Use closed hours only, finish other types per chunk and replay without shifting IDs."""
    client, responses, requests = wire
    start = _START + timedelta(minutes=10)
    end = _START + timedelta(days=15, minutes=15)
    adapter = GoogleHealthAdapter(client, ("heart_rate", "steps"), start, end)
    assert not adapter.in_progress(None)
    assert adapter.replay_cursor(_START, None) is None
    row = {**_HR, "startTime": "2025-01-15T13:00:00Z", "endTime": "2025-01-15T14:00:00Z"}
    reply = {"rollupDataPoints": [row]}
    responses.extend([{}, {}, reply, {}, reply, {}])
    first = adapter.fetch_page("first", None)
    assert requests[0][1]["startTime"] == ["2025-01-01T01:00:00Z"]
    assert requests[0][1]["endTime"] == ["2025-01-15T00:00:00Z"]
    assert adapter.in_progress(first.next_cursor)
    with pytest.raises(ConnectorRefused):
        adapter.replay_cursor(start, first.next_cursor)
    second = adapter.fetch_page("steps", first.next_cursor)
    assert requests[1][0].endswith("/steps/dataPoints")
    assert second.has_more and adapter.in_progress(second.next_cursor)
    third = adapter.fetch_page("third", second.next_cursor)
    assert requests[2][1]["startTime"] == requests[0][1]["endTime"]
    assert requests[2][1]["endTime"] == ["2025-01-16T00:00:00Z"]
    done = adapter.fetch_page("finish", third.next_cursor)
    assert not done.has_more and not adapter.in_progress(done.next_cursor)
    assert adapter.replay_cursor(end, done.next_cursor) == done.next_cursor
    cursor = adapter.replay_cursor(end - timedelta(hours=11), done.next_cursor)
    replay = adapter.fetch_page("replay", cursor)
    assert requests[4][1]["startTime"] == ["2025-01-15T13:00:00Z"]
    assert replay.records == third.records and len(replay.records) == 1
    replay = adapter.fetch_page("replay", adapter.replay_cursor(_START, done.next_cursor))
    assert requests[5] == (requests[0][0], requests[0][1], "Bearer replay")


def test_google_unfinished_hour(wire: Wire) -> None:
    """An incremental read must recover an hour that was incomplete at last sync."""
    client, responses, requests = wire
    partial = GoogleHealthAdapter(client, ("heart_rate",), _START, _START + timedelta(minutes=10))
    first = partial.fetch_page("first", None)
    assert first.records == () and not requests
    adapter = GoogleHealthAdapter(client, ("heart_rate",), _START, _END)
    responses.append({"rollupDataPoints": [_HR]})
    assert not adapter.in_progress(first.next_cursor)
    page = adapter.fetch_page("next", first.next_cursor)
    assert page.records[0].started_at == _T0
    assert requests[0][1]["startTime"] == [_T0]


def test_google_tracker_bounds_and_extra_fields(wire: Wire) -> None:
    """Keep valid neighbours, ignore empty buckets and count only outliers."""
    client, responses, _ = wire
    adapter = GoogleHealthAdapter(
        client, ("heart_rate", "hrv_rmssd", "sleep_duration"), _START, _END
    )
    responses.append(
        {
            "extra": True,
            "rollupDataPoints": [
                {**_HR, "heartRate": {"beatsPerMinuteAvg": 19}},
                {**_HR, "heartRate": {"beatsPerMinuteAvg": 251}},
                {"startTime": _T0, "endTime": _HR["endTime"]},
                {**_HR, "future": "metadata"},
            ],
        }
    )
    heart = adapter.fetch_page("first", None)
    assert heart.skipped == 2 and [r.value for r in heart.records] == [71]
    field = "rootMeanSquareOfSuccessiveDifferencesMilliseconds"
    responses.append(
        {
            "added": {},
            "dataPoints": [
                {"future": 0, "heartRateVariability": {**_SAMPLE, field: value, "newField": True}}
                for value in (-1, 201, 501)
            ],
        }
    )
    hrv = adapter.fetch_page("next", heart.next_cursor)
    assert hrv.skipped == 2 and [r.value for r in hrv.records] == [201]
    responses.append(
        {"dataPoints": [{"sleep": {"interval": _INTERVAL, "summary": {"minutesAsleep": "481"}}}]}
    )
    sleep = adapter.fetch_page("last", hrv.next_cursor)
    assert sleep.skipped == 1 and not sleep.records and not sleep.has_more


def test_google_paginated_weight(wire: Wire) -> None:
    """Keep list filters across page tokens and count oversized body mass as an outlier."""
    client, responses, requests = wire
    adapter = GoogleHealthAdapter(client, ("body_mass",), _START, _END)
    responses.extend(
        [
            {"dataPoints": [{"weight": {**_SAMPLE, "weightGrams": 500000}}], "nextPageToken": "ok"},
            {"dataPoints": [_WEIGHT]},
        ]
    )
    first = adapter.fetch_page("first", None)
    assert first.skipped == 1 and first.has_more and not first.records
    last = adapter.fetch_page("second", first.next_cursor)
    assert requests[1][1] == {**requests[0][1], "pageToken": ["ok"]}
    assert last.records[0].value == 76.5 and not last.has_more


def test_sleep_crossing_grant_and_incremental_boundaries(wire: Wire) -> None:
    """A late sleep end can span syncs but must not disclose time before consent."""
    client, responses, _ = wire
    noon = _START + timedelta(hours=12)
    first = GoogleHealthAdapter(client, ("sleep_session",), _START, noon)
    responses.append(
        {
            "dataPoints": [
                {
                    "sleep": {
                        "interval": {
                            "startTime": "2024-12-31T22:00:00Z",
                            "endTime": "2025-01-01T06:00:00Z",
                        }
                    }
                }
            ]
        }
    )
    excluded = first.fetch_page("first", None)
    assert excluded.skipped == 1 and not excluded.records
    later = GoogleHealthAdapter(client, ("sleep_session",), _START, _END)
    responses.append(
        {
            "dataPoints": [
                {
                    "sleep": {
                        "interval": {
                            "startTime": "2025-01-01T10:00:00Z",
                            "endTime": "2025-01-01T13:00:00Z",
                        }
                    }
                }
            ]
        }
    )
    included = later.fetch_page("later", excluded.next_cursor)
    assert included.skipped == 0 and included.records[0].value == 10800
