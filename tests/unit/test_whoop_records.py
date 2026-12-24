# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP v2 protocol tests
"""Exercise WHOOP collection reads over loopback HTTP."""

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
from fluctara.health_data.connectors.whoop_records import WHOOP_TYPES, WhoopAdapter, whoop_scopes

_START = datetime(2025, 1, 1, tzinfo=UTC)
_END = _START + timedelta(days=1)
_T0 = "2025-01-01T00:00:00Z"
_T1 = "2025-01-02T00:00:00Z"
_UUID = "ecfc6a15-4661-442f-a9a4-f160dd7afae8"
_RECOVERY = {
    "user_id": 42,
    "cycle_id": 93845,
    "created_at": _T0,
    "score_state": "SCORED",
    "score": {"resting_heart_rate": 62, "hrv_rmssd_milli": 41.25},
}
_STAGES = {
    "total_light_sleep_time_milli": 12_600_000,
    "total_slow_wave_sleep_time_milli": 5_400_000,
    "total_rem_sleep_time_milli": 7_200_000,
    "total_no_data_time_milli": 300_000,
    "total_awake_time_milli": 3_300_000,
}
_SLEEP = {
    "id": _UUID,
    "user_id": 42,
    "start": "2025-01-01T01:00:00+01:00",
    "end": "2025-01-01T09:00:00+01:00",
    "score_state": "SCORED",
    "score": {"stage_summary": _STAGES, "respiratory_rate": 14.5},
}
_BASE = "https://api.prod.whoop.com/"
_PATH = "/developer/v2/"
type Wire = tuple[httpx.Client, list[object], list[tuple[str, dict[str, list[str]], str, str]]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve queued WHOOP responses and capture authenticated collection requests."""
    responses: list[object] = []
    requests: list[tuple[str, dict[str, list[str]], str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            """Record the collection query and serve the next response."""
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
            """Suppress request logging, including opaque tokens."""

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def route(request: httpx.Request) -> None:
            """Route only WHOOP URLs to loopback."""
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
    """Bind scopes and destination before making an authenticated request."""
    client, _, requests = wire
    assert whoop_scopes(("resting_hr", "hrv_rmssd")) == ("offline", "read:profile", "read:recovery")
    assert whoop_scopes(tuple(WHOOP_TYPES)) == (
        "offline",
        "read:profile",
        "read:recovery",
        "read:sleep",
        "read:workout",
    )
    for scope in ((), ("sleep_score",)):
        with pytest.raises(ConnectorRefused):
            whoop_scopes(scope)
    for end in (_START, _END.replace(tzinfo=None)):
        with pytest.raises(ConnectorRefused):
            WhoopAdapter(client, ("sleep_session",), _START, end, identity="42")
    for account in ("", "01", str(2**63)):
        with pytest.raises(ConnectorRefused):
            WhoopAdapter(client, ("sleep_session",), _START, _END, identity=account)
    adapter = WhoopAdapter(client, ("sleep_session",), _START, _END, identity="42")
    client.base_url = _BASE + "other/"
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("private", None)
    assert not requests


def test_collection_units_and_boundaries(wire: Wire) -> None:
    """Preserve offsets, measured stages, WHOOP identities and recording times."""
    client, responses, requests = wire
    adapter = WhoopAdapter(client, tuple(WHOOP_TYPES), _START, _END, identity="42")
    assert adapter.provider == "whoop"
    responses.extend(
        [
            {
                "records": [
                    _RECOVERY,
                    dict(_RECOVERY, created_at=_T1),
                    dict(_RECOVERY, score_state="PENDING_SCORE"),
                    dict(_RECOVERY, score={"resting_heart_rate": 19, "hrv_rmssd_milli": 501}),
                ]
            },
            {
                "records": [
                    _SLEEP,
                    dict(_SLEEP, start="2024-12-31T23:59:59Z"),
                    dict(_SLEEP, end="2025-01-02T00:00:01Z", start="2025-01-01T23:00:00Z"),
                ]
            },
            {
                "records": [
                    {
                        "user_id": 42,
                        "id": _UUID.upper(),
                        "start": "2025-01-01T23:30:00Z",
                        "end": _T1,
                        "score_state": "UNSCORABLE",
                    }
                ],
                "next_token": None,
            },
        ]
    )
    recovery = adapter.fetch_page("grant", None)
    assert recovery.records == (
        ImportRecord("hrv_rmssd", "recovery/93845", _T0, 41.25),
        ImportRecord("resting_hr", "recovery/93845", _T0, 62),
    )
    assert recovery.has_more and recovery.skipped == 6
    assert requests[0] == (
        _PATH + "recovery",
        {"start": [_T0], "end": [_T1], "limit": ["25"]},
        "Bearer grant",
        "Fluctara/1",
    )
    sleep = adapter.fetch_page("grant", recovery.next_cursor)
    assert sleep.records == (
        ImportRecord("respiratory_rate", f"sleep/{_UUID}", _T0, 14.5),
        ImportRecord("sleep_duration", f"sleep/{_UUID}", _T0, 7),
        ImportRecord("sleep_session", f"sleep/{_UUID}", _T0, 28800, "2025-01-01T08:00:00Z"),
    )
    assert sleep.has_more and sleep.skipped == 6
    assert requests[1][0] == _PATH + "activity/sleep"
    workout = adapter.fetch_page("grant", sleep.next_cursor)
    assert workout.records == (
        ImportRecord("activity_session", f"workout/{_UUID}", "2025-01-01T23:30:00Z", 1800, _T1),
    )
    assert not workout.has_more
    assert requests[2][0] == _PATH + "activity/workout"
    assert adapter.fetch_page("grant", workout.next_cursor) == SyncPage(
        (), workout.next_cursor, False
    )
    assert len(requests) == 3


def test_replay_and_paginated_resume(wire: Wire) -> None:
    """Freeze filters across resumes and retain cycle identity across corrections."""
    client, responses, requests = wire
    scope = ("resting_hr",)
    adapter = WhoopAdapter(client, scope, _START, _END, identity="42")
    assert not adapter.in_progress(None)
    assert adapter.replay_cursor(_START, None) is None
    changed = dict(_RECOVERY, score={"resting_heart_rate": 67})
    responses.extend(
        [
            {"records": [_RECOVERY], "next_token": "a+b|c"},
            {"records": [], "next_token": "a+b|c"},
            {"records": []},
            {"records": [changed]},
            {"records": []},
            {"records": [changed]},
        ]
    )
    first = adapter.fetch_page("key", None)
    assert adapter.in_progress(first.next_cursor)
    with pytest.raises(ConnectorRefused):
        adapter.replay_cursor(_START, first.next_cursor)
    later = WhoopAdapter(client, scope, _START, _END + timedelta(days=14), identity="42")
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", first.next_cursor)
    done = later.fetch_page("key", first.next_cursor)
    assert requests[2][1] == {**requests[0][1], "nextToken": ["a+b|c"]}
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
    assert requests[4][1]["start"] == ["2025-01-15T00:00:00Z"]
    assert later.fetch_page("key", done.next_cursor) == corrected
    assert requests[5] == requests[3]
    other = WhoopAdapter(client, scope, _START, _END, identity="43")
    with pytest.raises(ConnectorRefused):
        other.fetch_page("key", first.next_cursor)
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", "broken")


def test_reject_bad_pages_and_redirects(wire: Wire) -> None:
    """Refuse malformed records, identity changes and non-advancing tokens."""
    client, responses, requests = wire
    adapter = WhoopAdapter(client, ("resting_hr",), _START, _END, identity="42")
    body: object
    for body in (
        None,
        [],
        {},
        {"error": "private", "records": []},
        {"records": "bad"},
        {"records": [_RECOVERY] * 26},
        {"records": [], "extra": "x" * 2_097_152},
        {"records": [], "next_token": 5},
        {"records": [], "next_token": " "},
        {"records": [], "next_token": "x" * 513},
        {"records": [dict(_RECOVERY, created_at="2025-01-01")]},
        {"records": [dict(_RECOVERY, cycle_id=True)]},
        {"records": [dict(_RECOVERY, score={"resting_heart_rate": True})]},
        {"records": [dict(_RECOVERY, user_id="42")]},
        {"records": [_RECOVERY, dict(_RECOVERY, user_id=43, score_state="PENDING_SCORE")]},
    ):
        responses.append(body)
        before = len(requests)
        with pytest.raises(ConnectorRefused, match="^WHOOP page refused$"):
            adapter.fetch_page("private", None)
        assert len(requests) == before + 1
    cursor = None
    for i in range(31):
        responses.append({"records": [], "next_token": str(i)})
        cursor = adapter.fetch_page("key", cursor).next_cursor
    responses.append({"records": [], "next_token": "another"})
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("key", cursor)


def test_sleep_projection_and_invalid_summaries(wire: Wire) -> None:
    """Reject inconsistent sleep data and omit absent or pending measurements."""
    client, responses, _ = wire
    scope = ("respiratory_rate", "sleep_duration")
    adapter = WhoopAdapter(client, scope, _START, _END, identity="42")
    for point in (
        dict(_SLEEP, end=_T0),
        dict(_SLEEP, id=""),
        dict(_SLEEP, score={"stage_summary": dict(_STAGES, total_rem_sleep_time_milli=-1)}),
        dict(_SLEEP, score={"stage_summary": dict(_STAGES, total_rem_sleep_time_milli=28800000)}),
    ):
        responses.append({"records": [point]})
        with pytest.raises(ConnectorRefused):
            adapter.fetch_page("key", None)
    responses.append(
        {
            "records": [
                dict(_SLEEP, score={"stage_summary": _STAGES}),
                dict(_SLEEP, score_state="UNSCORABLE"),
            ]
        }
    )
    page = adapter.fetch_page("key", None)
    assert page.records == (ImportRecord("sleep_duration", f"sleep/{_UUID}", _T0, 7),)
    assert page.skipped == 3
