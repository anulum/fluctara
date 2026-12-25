# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink protocol tests
"""Exercise consent-bound Polar collection reads through loopback HTTP."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import httpx
import pytest

from fluctara.health_data.connectors.core import ConnectorRefused, ImportRecord, SyncPage
from fluctara.health_data.connectors.polar_records import POLAR_TYPES, PolarAdapter, polar_scopes

_START = datetime(2026, 10, 24, 22, tzinfo=UTC)
_END = _START + timedelta(days=1)
_SOURCE = "sleep/2026-10-25"
_T0 = "2026-10-24T22:00:00Z"
_SLEEP = {
    "date": "2026-10-25",
    "polar_user": "https://www.polaraccesslink/v3/users/14",
    "sleep_start_time": "2026-10-25T00:00:00+02:00",
    "sleep_end_time": "2026-10-25T07:00:00+01:00",
    "total_interruption_duration": 1800,
    "sleep_score": 90,
    "heart_rate_samples": {"02:23": 65},
}
_TRAINING = {
    "id": "2AC312F",
    "polar_user": "https://polaraccesslink.com/v3/users/14",
    "start_time": "2026-10-24T18:30:00.000",
    "start_time_utc_offset": -210,
    "duration": "PT1H2M3.125S",
    "heart_rate": {"average": 120},
}
_BASE = "https://www.polaraccesslink.com/"
_ACTIVITY = ("activity_session",)
_ALL = tuple(POLAR_TYPES)
type Wire = tuple[httpx.Client, list[object], list[tuple[str, str, str]]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve queued responses and capture real AccessLink request boundaries."""
    responses: list[object] = []
    requests: list[tuple[str, str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        """Send one queued document or an unexpected redirect."""

        def do_GET(self) -> None:
            """Record the requested resource and bearer authentication."""
            auth = self.headers.get("Authorization", "")
            requests.append((self.path, auth, self.headers.get("Accept-Encoding", "")))
            body = responses.pop(0)
            payload = json.dumps(body).encode()
            self.send_response(302 if body is None else 200)
            self.send_header("Location", "/unexpected")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            """Keep test traffic out of the console."""

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def route(request: httpx.Request) -> None:
            """Deliver validated provider requests to the local HTTP server."""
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


def test_grant_and_destination(wire: Wire) -> None:
    """Refuse ambiguous clocks, invalid owners and unapproved destinations before HTTP."""
    client, _, requests = wire
    assert polar_scopes(_ALL) == ("accesslink.read_all",)
    assert polar_scopes(_ACTIVITY) == ("accesslink.read_all",)
    for scope in ((), ("steps",), ("heart_rate", "sleep_session")):
        with pytest.raises(ConnectorRefused):
            polar_scopes(scope)
    for end in (_START, _END.replace(tzinfo=None)):
        with pytest.raises(ConnectorRefused):
            PolarAdapter(client, _ALL, _START, end, "14")
    with pytest.raises(ConnectorRefused):
        PolarAdapter(client, _ALL, _START, _END, ".*")
    reader = PolarAdapter(client, _ALL, _START, _END, "14")
    client.base_url = _BASE + "other/"
    with pytest.raises(ConnectorRefused):
        reader.fetch_page("private", None)
    assert not requests


def test_two_collections_freeze_horizon_and_replay(wire: Wire) -> None:
    """Read complete intervals across an offset change and rescan delayed uploads."""
    client, responses, requests = wire
    reader = PolarAdapter(client, _ALL, _START, _END, "14")
    assert reader.provider == "polar"
    assert not reader.in_progress(None)
    assert reader.replay_cursor(_START, None) is None
    future = dict(_SLEEP, sleep_end_time="2026-10-25T22:00:00Z")
    responses.extend(
        [
            [
                _TRAINING,
                dict(_TRAINING, start_time_utc_offset=None),
                dict(_TRAINING, start_time_utc_offset=-209),
            ],
            {"nights": [_SLEEP, future]},
            [_TRAINING],
            {"nights": [_SLEEP]},
        ]
    )
    first = reader.fetch_page("access", None)
    assert first.has_more and first.skipped == 2
    assert first.records == (
        ImportRecord(
            "activity_session", "exercise/2AC312F", _T0, 3723.125, "2026-10-24T23:02:03.125000Z"
        ),
    )
    assert reader.in_progress(first.next_cursor)
    with pytest.raises(ConnectorRefused):
        reader.replay_cursor(_START, first.next_cursor)
    later = PolarAdapter(client, _ALL, _START, _END + timedelta(hours=2), "14")
    done = later.fetch_page("access", first.next_cursor)
    assert not done.has_more and done.skipped == 3
    assert done.records == (
        ImportRecord("sleep_duration", _SOURCE, _T0, 7.5),
        ImportRecord("sleep_score", _SOURCE, _T0, 90),
        ImportRecord("sleep_session", _SOURCE, _T0, 28800, "2026-10-25T06:00:00Z"),
    )
    assert not later.in_progress(done.next_cursor)
    assert reader.fetch_page("access", done.next_cursor) == SyncPage((), done.next_cursor, False)
    assert later.replay_cursor(_START, done.next_cursor) is None
    with pytest.raises(ConnectorRefused):
        later.replay_cursor(_START.replace(tzinfo=None), done.next_cursor)
    resumed = later.fetch_page("access", done.next_cursor)
    assert resumed.records == first.records
    assert resumed.next_cursor != first.next_cursor
    assert later.fetch_page("access", resumed.next_cursor).records == done.records
    assert (
        requests
        == [
            ("/v3/exercises", "Bearer access", "identity"),
            ("/v3/users/sleep", "Bearer access", "identity"),
        ]
        * 2
    )


def test_sleep_optional_fields_and_partial_consent(wire: Wire) -> None:
    """Never infer sleep time from elapsed duration when awake time is missing."""
    client, responses, requests = wire
    night = {
        "date": "2026-10-25",
        "sleep_start_time": _T0,
        "sleep_end_time": "2026-10-25T02:00:00Z",
    }
    responses.append({"nights": [night, dict(_SLEEP, sleep_start_time="2026-10-24T21:59:59Z")]})
    scope = ("sleep_duration", "sleep_session", "sleep_score")
    reader = PolarAdapter(client, scope, _START, _END, "14")
    page = reader.fetch_page("access", None)
    assert page.skipped == 5
    assert page.records == (
        ImportRecord("sleep_session", _SOURCE, _T0, 14400, "2026-10-25T02:00:00Z"),
    )
    assert requests == [("/v3/users/sleep", "Bearer access", "identity")]


def test_corrected_night_keeps_source_id(wire: Wire) -> None:
    """Reconcile by Polar result date when the reported sleep onset changes."""
    client, responses, _ = wire
    reader = PolarAdapter(client, ("sleep_session",), _START, _END, "14")
    corrected = dict(_SLEEP, sleep_start_time="2026-10-25T00:15:00+02:00")
    responses.extend([{"nights": [_SLEEP]}, {"nights": [corrected]}])
    first = reader.fetch_page("access", None)
    replay = reader.fetch_page("access", reader.replay_cursor(_START, first.next_cursor))
    assert first.records[0].source_record_id == replay.records[0].source_record_id == _SOURCE
    assert replay.records[0].started_at == "2026-10-24T22:15:00Z"
    assert replay.records[0].value == 27900


def test_minimal_grant_and_cursors(wire: Wire) -> None:
    """Reject incompatible continuations without leaking credentials or skipped types."""
    client, responses, requests = wire
    reader = PolarAdapter(client, ("sleep_score",), _START, _END, "14")
    responses.append({"nights": [_SLEEP]})
    page = reader.fetch_page("access", None)
    assert page.records == (ImportRecord("sleep_score", _SOURCE, _T0, 90),)
    cursor = page.next_cursor
    assert cursor is not None
    for bad in (
        "",
        "x" * 513,
        cursor.replace("sleep_score", "sleep_session"),
        cursor.replace("2026-10-25", "2026-10-26"),
        cursor[:-1] + "2",
        cursor[:-1] + "3",
        cursor + "|1",
    ):
        with pytest.raises(ConnectorRefused):
            reader.fetch_page("access", bad)
    assert len(requests) == 1


def test_reject_invalid_exercises_and_redirects(wire: Wire) -> None:
    """Reject malformed offsets, durations, owner links and non-list responses."""
    client, responses, requests = wire
    reader = PolarAdapter(client, _ACTIVITY, _START, _END, "14")
    invalid: list[dict[str, object]] = [
        {"start_time_utc_offset": True},
        {"start_time_utc_offset": -841},
        {"start_time": _T0},
        {"id": "../other"},
        {"polar_user": "https://www.polaraccesslink.com/v3/users/15"},
        {"duration": "PT"},
        {"duration": "PT1M1H"},
        {"duration": "PT1.1234567S"},
        {"duration": "PT0S"},
        {"duration": "PT25H"},
    ]
    responses.extend([[dict(_TRAINING, **change)] for change in invalid])
    responses.extend([None, {}, [None], [{}] * 501, "x" * 2_097_153])
    count = len(responses)
    for _ in range(count):
        with pytest.raises(ConnectorRefused, match="Polar page refused"):
            reader.fetch_page("access", None)
    assert requests == [("/v3/exercises", "Bearer access", "identity")] * count


def test_reject_invalid_sleep_and_oversize_pages(wire: Wire) -> None:
    """Refuse bad sleep measurements, naive timestamps and excess expanded records."""
    client, responses, _ = wire
    scope = ("sleep_duration", "sleep_session", "sleep_score")
    reader = PolarAdapter(client, scope, _START, _END, "14")
    invalid: list[dict[str, object]] = [
        {"sleep_start_time": "2026-10-24T22:00:00"},
        {"sleep_start_time": "2026-10-24T22:00:00-00:00"},
        {"sleep_start_time": "2026-10-24T22:00:00+01:60"},
        {"sleep_end_time": _T0},
        {"date": "20261025"},
        {"date": "2026-02-30"},
        {"sleep_score": False},
        {"sleep_score": 101},
        {"total_interruption_duration": 28801},
        {"total_interruption_duration": -1},
    ]
    responses.extend({"nights": [dict(_SLEEP, **change)]} for change in invalid)
    responses.extend([{"error": "denied"}, {"nights": [_SLEEP] * 167}, {}])
    for _ in range(len(responses)):
        with pytest.raises(ConnectorRefused, match="Polar page refused"):
            reader.fetch_page("access", None)
