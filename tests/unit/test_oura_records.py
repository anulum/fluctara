# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura v2 protocol tests
"""Exercise Oura collection reads over loopback HTTP."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.health_data.connectors.core import ConnectorRefused, ImportRecord, SyncPage
from fluctara.health_data.connectors.oura_records import OURA_TYPES, OuraAdapter, oura_scopes

_START = datetime(2025, 1, 1, tzinfo=UTC)
_END = _START + timedelta(days=1)
_T0 = "2025-01-01T00:00:00Z"
_T1 = "2025-01-02T00:00:00Z"
_HR = {"timestamp": _T0, "source": "awake", "bpm": 60}
_SLEEP = {
    "id": "a1",
    "type": "long_sleep",
    "bedtime_start": "2025-01-01T01:00:00+01:00",
    "bedtime_end": "2025-01-01T09:00:00+01:00",
    "total_sleep_duration": 25200,
    "average_breath": 14.5,
}
_STEPS = {"id": "b1", "day": "2025-01-01", "timestamp": _T0, "steps": 501}
_BASE = "https://api.ouraring.com/"
_PATH = "/v2/usercollection/"
type Wire = tuple[httpx.Client, list[object], list[tuple[str, dict[str, list[str]], str, str]]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve queued Oura responses and capture authenticated collection requests."""
    responses: list[object] = []
    requests: list[tuple[str, dict[str, list[str]], str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            requests.append(
                (
                    url.path,
                    parse_qs(url.query),
                    self.headers.get("Authorization", ""),
                    self.headers.get("User-Agent", ""),
                )
            )
            body = responses.pop(0)
            payload = json.dumps(body).encode()
            self.send_response(302 if body is None else 200)
            self.send_header("Location", "/unexpected")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def route(request: httpx.Request) -> None:
            assert str(request.url).startswith(_BASE)
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url=_BASE,
                event_hooks={"request": [route]},
                trust_env=False,
                follow_redirects=True,
            ) as client:
                yield client, responses, requests
        finally:
            server.shutdown()
            thread.join()


def test_permissions_and_destination(wire: Wire) -> None:
    """Request minimal permissions and refuse invalid grants before any request."""
    client, _, requests = wire
    assert oura_scopes(("heart_rate",)) == ("heartrate", "personal")
    assert oura_scopes(("steps", "sleep_session")) == ("daily", "personal")
    assert oura_scopes(tuple(OURA_TYPES)) == ("daily", "heartrate", "personal")
    for scope in ((), ("steps", "hrv_rmssd")):
        with pytest.raises(ConnectorRefused):
            oura_scopes(scope)
    for end in (_START, _END.replace(tzinfo=None)):
        with pytest.raises(ConnectorRefused):
            OuraAdapter(client, ("steps",), _START, end)
    adapter = OuraAdapter(client, ("steps",), _START, _END)
    client.base_url = _BASE + "other/"
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("private", None)
    assert not requests


def test_collection_units_and_boundaries(wire: Wire) -> None:
    """Only import in-grant measurements and completed sleep periods."""
    client, responses, requests = wire
    adapter = OuraAdapter(client, tuple(OURA_TYPES), _START, _END)
    assert adapter.provider == "oura"
    responses.extend(
        [
            {"data": [_HR, dict(_HR, timestamp=_T1), dict(_HR, bpm=19), dict(_HR, bpm=251)]},
            {
                "data": [
                    _SLEEP,
                    dict(_SLEEP, type="deleted"),
                    dict(_SLEEP, type="rest"),
                    dict(_SLEEP, bedtime_start="2024-12-31T23:59:59Z"),
                    dict(_SLEEP, bedtime_end=_T1),
                    dict(_SLEEP, id="a2", average_breath=None, total_sleep_duration=None),
                ]
            },
            {"data": [_STEPS, dict(_STEPS, timestamp=_T1)], "next_token": None},
        ]
    )
    heart = adapter.fetch_page("grant", None)
    assert heart.records == (ImportRecord("heart_rate", f"heartrate/awake/{_T0}", _T0, 60),)
    assert heart.has_more and heart.skipped == 3
    assert requests[0] == (
        _PATH + "heartrate",
        {"start_datetime": [_T0], "end_datetime": [_T1], "fields": ["bpm,source,timestamp"]},
        "Bearer grant",
        "Fluctara/1",
    )
    sleep = adapter.fetch_page("grant", heart.next_cursor)
    assert sleep.records == (
        ImportRecord("respiratory_rate", "sleep/a1", _T0, 14.5),
        ImportRecord("sleep_duration", "sleep/a1", _T0, 7),
        ImportRecord("sleep_session", "sleep/a1", _T0, 28800, "2025-01-01T08:00:00Z"),
        ImportRecord("sleep_session", "sleep/a2", _T0, 28800, "2025-01-01T08:00:00Z"),
    )
    assert sleep.has_more and sleep.skipped == 14
    assert requests[1][0] == _PATH + "sleep"
    assert requests[1][1]["start_date"] == ["2024-12-31"]
    assert requests[1][1]["end_date"] == ["2025-01-04"]
    steps = adapter.fetch_page("grant", sleep.next_cursor)
    assert steps.records == (ImportRecord("steps", "daily_activity/b1", _T0, 501),)
    assert not steps.has_more and steps.skipped == 1
    assert requests[2][0] == _PATH + "daily_activity"
    assert requests[2][1]["fields"] == ["day,id,steps,timestamp"]
    assert adapter.fetch_page("grant", steps.next_cursor) == SyncPage((), steps.next_cursor, False)
    assert len(requests) == 3


def test_replay_and_paginated_resume(wire: Wire) -> None:
    """Freeze filters across resumes and retain sample identity across corrections."""
    client, responses, requests = wire
    adapter = OuraAdapter(client, ("heart_rate",), _START, _END)
    assert not adapter.in_progress(None)
    assert adapter.replay_cursor(_START, None) is None
    responses.extend(
        [
            {"data": [_HR], "next_token": "a+b|c"},
            {"data": [], "next_token": "a+b|c"},
            {"data": []},
            {"data": [dict(_HR, bpm=67, timestamp="2025-01-01T01:00:00+01:00")]},
            {"data": []},
            {"data": []},
        ]
    )
    first = adapter.fetch_page("key", None)
    assert adapter.in_progress(first.next_cursor)
    with pytest.raises(ConnectorRefused):
        adapter.replay_cursor(_START, first.next_cursor)
    later = OuraAdapter(client, ("heart_rate",), _START, _END + timedelta(days=1))
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", first.next_cursor)
    done = later.fetch_page("key", first.next_cursor)
    assert requests[2][1] == {**requests[0][1], "next_token": ["a+b|c"]}
    assert not later.in_progress(done.next_cursor)
    assert adapter.replay_cursor(_END, done.next_cursor) == done.next_cursor
    with pytest.raises(ConnectorRefused):
        later.replay_cursor(_START.replace(tzinfo=None), done.next_cursor)
    replay = later.replay_cursor(_START - timedelta(days=1), done.next_cursor)
    corrected = later.fetch_page("key", replay)
    assert corrected.records[0].source_record_id == first.records[0].source_record_id
    assert corrected.records[0].value == 67
    assert corrected.has_more
    finished = later.fetch_page("key", corrected.next_cursor)
    assert not finished.has_more
    assert requests[4][1]["start_datetime"] == [_T1]
    # Oura has no heart rate webhook. A delayed upload in the previous day
    # must still appear on an ordinary sync, followed by the new day.
    responses[-1] = {"data": [dict(_HR, timestamp="2025-01-01T23:00:00Z")]}
    responses.append({"data": []})
    advanced = later.fetch_page("key", done.next_cursor)
    assert advanced.has_more and advanced.records[0].started_at == "2025-01-01T23:00:00Z"
    assert requests[5][1]["start_datetime"] == [_T0]
    assert later.fetch_page("key", advanced.next_cursor) == finished
    assert requests[6] == requests[4]
    for invalid in ("broken", "steps|2025-01-01T00:00:00Z|2025-01-02T00:00:00Z|0|0|"):
        with pytest.raises(ConnectorRefused):
            later.fetch_page("key", invalid)


def test_reject_bad_pages_and_redirects(wire: Wire) -> None:
    """Refuse malformed data and redirects without disclosing credentials."""
    client, responses, requests = wire
    adapter = OuraAdapter(client, ("heart_rate",), _START, _END)
    body: object
    for body in (
        None,
        [],
        {},
        {"error": "private", "data": []},
        {"data": "bad"},
        {"data": [_HR] * 501},
        {"data": [], "extra": "x" * 2_097_152},
        {"data": [], "next_token": 5},
        {"data": [], "next_token": " "},
        {"data": [], "next_token": "x" * 513},
        {"data": [dict(_HR, timestamp="2025-01-01")]},
        {"data": [dict(_HR, bpm=True)]},
        {"data": [dict(_HR, source="other")]},
    ):
        responses.append(body)
        before = len(requests)
        with pytest.raises(ConnectorRefused, match="^Oura page refused$"):
            adapter.fetch_page("private", None)
        assert len(requests) == before + 1
    cursor = None
    for i in range(31):
        responses.append({"data": [], "next_token": str(i)})
        cursor = adapter.fetch_page("key", cursor).next_cursor
    responses.append({"data": [], "next_token": "another"})
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("key", cursor)


def test_sleep_projection_and_invalid_summaries(wire: Wire) -> None:
    """Reject inconsistent summaries and exclude measurements outside consent."""
    client, responses, requests = wire
    for point in (
        dict(_SLEEP, bedtime_end=_T0),
        dict(_SLEEP, id=""),
        dict(_SLEEP, total_sleep_duration=28801),
        dict(_SLEEP, average_breath=True),
    ):
        responses.append({"data": [point]})
        adapter = OuraAdapter(client, ("respiratory_rate", "sleep_duration"), _START, _END)
        with pytest.raises(ConnectorRefused):
            adapter.fetch_page("key", None)
    responses.append({"data": [_SLEEP]})
    result = OuraAdapter(client, ("sleep_duration",), _START, _END).fetch_page("key", None)
    assert result.records == (ImportRecord("sleep_duration", "sleep/a1", _T0, 7),)
    assert requests[-1][1]["fields"] == ["bedtime_end,bedtime_start,id,total_sleep_duration,type"]


def test_daily_steps_require_the_whole_local_day_to_follow_consent(wire: Wire) -> None:
    """Drop a partial first day even if the total was uploaded after consent."""
    client, responses, _ = wire
    adapter = OuraAdapter(client, ("steps",), _START, _END + timedelta(days=1))
    responses.append(
        {
            "data": [
                dict(_STEPS, timestamp="2025-01-01T04:00:00+02:00"),
                dict(_STEPS, day="2025-01-02", timestamp="2025-01-02T04:00:00+02:00"),
                dict(_STEPS, day="2025-01-03", timestamp="2025-01-02T04:00:00+02:00"),
            ]
        }
    )
    page = adapter.fetch_page("grant", None)
    assert page.skipped == 2
    assert page.records == (
        ImportRecord("steps", "daily_activity/b1", "2025-01-02T02:00:00Z", 501),
    )
