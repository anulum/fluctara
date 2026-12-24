# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings protocol tests
"""Exercise Withings collection reads over loopback HTTP."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs

import httpx
import pytest

from fluctara.health_data.connectors.core import ConnectorRefused, ImportRecord, SyncPage
from fluctara.health_data.connectors.withings_records import (
    WITHINGS_TYPES,
    WithingsAdapter,
    withings_scopes,
)

_START = datetime(2025, 1, 1, tzinfo=UTC)
_END = _START + timedelta(days=1)
_T0 = "2025-01-01T00:00:00Z"
_EPOCH = int(_START.timestamp())
_WEIGHT = {"type": 1, "unit": -3, "value": 72100}
_PULSE = {"type": 11, "unit": 0, "value": 65}
_GROUP = {"date": _EPOCH, "grpid": 123, "category": 1, "attrib": 0, "measures": [_WEIGHT, _PULSE]}
_BASE = "https://wbsapi.withings.net/"
type Wire = tuple[httpx.Client, list[object], list[tuple[str, dict[str, list[str]], str, str]]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve queued Withings responses and capture authenticated collection requests."""
    responses: list[object] = []
    requests: list[tuple[str, dict[str, list[str]], str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            """Record the collection query and serve the next response."""
            form = self.rfile.read(int(self.headers["Content-Length"])).decode()
            requests.append(
                (
                    self.path,
                    parse_qs(form),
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
            """Route only Withings URLs to loopback."""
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
    """Require an exact endpoint, usable bounds and the minimum OAuth scopes."""
    client, _, requests = wire
    assert withings_scopes(("steps",)) == ("user.activity",)
    assert withings_scopes(("body_mass", "heart_rate")) == ("user.metrics",)
    assert withings_scopes(tuple(WITHINGS_TYPES)) == ("user.activity", "user.metrics")
    for scope in ((), ("resting_hr",)):
        with pytest.raises(ConnectorRefused):
            withings_scopes(scope)
    for end in (_START, _END.replace(tzinfo=None)):
        with pytest.raises(ConnectorRefused):
            WithingsAdapter(client, ("steps",), _START, end)
    adapter = WithingsAdapter(client, ("steps",), _START, _END)
    client.base_url = _BASE + "other/"
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("private", None)
    assert not requests


def test_measurements_and_daily_totals(wire: Wire) -> None:
    """Apply per-measure scaling and ignore goals, ambiguous ownership and partial days."""
    client, responses, requests = wire
    scope = ("heart_rate", "steps", "body_mass")
    adapter = WithingsAdapter(client, scope, _START, _END)
    assert adapter.provider == "withings"
    groups = [
        _GROUP,
        dict(_GROUP, category=2),
        dict(_GROUP, attrib=1),
        dict(_GROUP, attrib=2),
        dict(_GROUP, date=_EPOCH + 86400),
        dict(_GROUP, measures=[dict(_PULSE, value=251), dict(_WEIGHT, value=10)]),
    ]
    activities = [
        {"date": "2025-01-01", "timezone": "UTC", "steps": 531},
        {"date": "2025-01-01", "timezone": "Europe/Paris", "steps": 112},
        {"date": "2025-01-01", "timezone": "America/New_York", "steps": 332},
    ]
    responses.extend(
        [
            {"status": 0, "body": {"measuregrps": groups, "more": 0}},
            {"status": 0, "body": {"activities": activities, "more": False}},
        ]
    )
    first = adapter.fetch_page("grant", None)
    assert first.has_more and first.skipped == 10
    assert first.records == (
        ImportRecord("body_mass", "measure/123/1", _T0, 72.1),
        ImportRecord("heart_rate", "measure/123/11", _T0, 65),
    )
    assert requests[0] == (
        "/measure",
        {
            "action": ["getmeas"],
            "category": ["1"],
            "meastypes": ["1,11"],
            "startdate": [str(_EPOCH)],
            "enddate": [str(_EPOCH + 86400)],
        },
        "Bearer grant",
        "Fluctara/1",
    )
    second = adapter.fetch_page("grant", first.next_cursor)
    assert second.records == (ImportRecord("steps", "activity/2025-01-01", _T0, 531),)
    assert not second.has_more and second.skipped == 2
    assert requests[1][:2] == (
        "/v2/measure",
        {
            "action": ["getactivity"],
            "startdateymd": ["2024-12-31"],
            "enddateymd": ["2025-01-04"],
            "data_fields": ["steps"],
        },
    )
    assert adapter.fetch_page("grant", second.next_cursor) == SyncPage(
        (), second.next_cursor, False
    )
    assert len(requests) == 2


def test_daylight_saving_and_offset(wire: Wire) -> None:
    """The Paris spring clock change produces a complete 23-hour local day."""
    client, responses, requests = wire
    start = datetime(2025, 3, 29, 23, tzinfo=UTC)
    adapter = WithingsAdapter(client, ("steps",), start, start + timedelta(hours=23))
    day = {"date": "2025-03-30", "timezone": "Europe/Paris", "steps": 2000}
    responses.append({"status": 0, "body": {"activities": [day], "more": True, "offset": 7}})
    first = adapter.fetch_page("grant", None)
    assert first.records == (
        ImportRecord("steps", "activity/2025-03-30", "2025-03-29T23:00:00Z", 2000),
    )
    responses.append({"status": 0, "body": {"activities": []}})
    assert not adapter.fetch_page("grant", first.next_cursor).has_more
    assert requests[1][1] == {**requests[0][1], "offset": ["7"]}


def test_replay_and_paginated_resume(wire: Wire) -> None:
    """Preserve filters across continuations and revisit recent corrections."""
    client, responses, requests = wire
    scope = ("body_mass",)
    adapter = WithingsAdapter(client, scope, _START, _END)
    assert not adapter.in_progress(None)
    assert adapter.replay_cursor(_START, None) is None
    first_group = {"measuregrps": [_GROUP], "more": 1, "offset": 34}
    changed = dict(_GROUP, measures=[dict(_WEIGHT, value=75000)])
    correction = {"status": 0, "body": {"measuregrps": [changed]}}
    empty = {"status": 0, "body": {"measuregrps": []}}
    responses.extend(
        [
            {"status": 0, "body": first_group},
            {"status": 0, "body": first_group},
            empty,
            correction,
            empty,
            correction,
        ]
    )
    first = adapter.fetch_page("key", None)
    assert adapter.in_progress(first.next_cursor)
    with pytest.raises(ConnectorRefused):
        adapter.replay_cursor(_START, first.next_cursor)
    later = WithingsAdapter(client, scope, _START, _END + timedelta(days=3))
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", first.next_cursor)
    done = later.fetch_page("key", first.next_cursor)
    assert requests[2][1] == {**requests[0][1], "offset": ["34"]}
    assert requests[0][1]["meastypes"] == ["1"]
    assert not later.in_progress(done.next_cursor)
    assert adapter.replay_cursor(_END, done.next_cursor) == done.next_cursor
    with pytest.raises(ConnectorRefused):
        later.replay_cursor(_START.replace(tzinfo=None), done.next_cursor)
    replay = later.replay_cursor(_START - timedelta(days=1), done.next_cursor)
    corrected = later.fetch_page("key", replay)
    assert corrected.records[0].source_record_id == first.records[0].source_record_id
    assert corrected.records[0].value == 75
    assert corrected.has_more
    finished = later.fetch_page("key", corrected.next_cursor)
    assert not finished.has_more
    assert requests[4][1]["startdate"] == [str(_EPOCH + 3 * 86400)]
    assert later.fetch_page("key", done.next_cursor) == corrected
    assert requests[5] == requests[3]
    other = WithingsAdapter(client, ("steps",), _START, _END)
    with pytest.raises(ConnectorRefused):
        other.fetch_page("key", first.next_cursor)
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", "broken")
    with pytest.raises(ConnectorRefused):
        later.fetch_page("key", "body_mass|2025-01-01|2025-01-02|0|0|0")


def test_reject_bad_pages_and_redirects(wire: Wire) -> None:
    """Refuse malformed data, nonzero statuses and unbounded pagination."""
    client, responses, requests = wire
    adapter = WithingsAdapter(client, ("body_mass",), _START, _END)
    body: object
    for body in (
        None,
        {},
        {"status": 401, "body": {"measuregrps": []}},
        {"status": 0, "body": {"measuregrps": [_GROUP] * 501}},
        {"status": 0, "body": {"measuregrps": [], "extra": "x" * 2_097_152}},
        {"status": 0, "body": {"measuregrps": [], "more": 2}},
        {"status": 0, "body": {"measuregrps": [], "more": 1, "offset": True}},
        {"status": 0, "body": {"measuregrps": [dict(_GROUP, grpid=0)]}},
        {"status": 0, "body": {"measuregrps": [dict(_GROUP, measures=[dict(_WEIGHT, unit=99)])]}},
    ):
        responses.append(body)
        before = len(requests)
        with pytest.raises(ConnectorRefused, match="^Withings page refused$"):
            adapter.fetch_page("private", None)
        assert len(requests) == before + 1
    responses.append({"status": 0, "body": {"measuregrps": [dict(_GROUP, measures=[_PULSE])]}})
    assert not adapter.fetch_page("key", None).records
    cursor = None
    for offset in range(1, 32):
        responses.append({"status": 0, "body": {"measuregrps": [], "more": 1, "offset": offset}})
        cursor = adapter.fetch_page("key", cursor).next_cursor
    responses.append({"status": 0, "body": {"measuregrps": [], "more": 1, "offset": 32}})
    with pytest.raises(ConnectorRefused):
        adapter.fetch_page("key", cursor)
