# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura cloud bench protocol tests
"""Exercise the bench against real loopback HTTP with synthetic measurement windows."""

from __future__ import annotations

import json
import os
import runpy
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.devices.bench import oura
from fluctara.devices.bench.oura import compare_live, main


@dataclass
class Exchange:
    """Public endpoint responses and received requests for a complete hour."""

    client: httpx.Client
    end: datetime
    receipt: dict[str, object]
    grant: dict[str, object]
    rows: list[dict[str, Any]]
    requests: list[tuple[str, str, str]]


@pytest.fixture
def exchange() -> Iterator[Exchange]:
    """Expose an authenticated synthetic session to the cloud comparison."""
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    receipt: dict[str, object] = {
        "provider": "oura",
        "has_more": False,
        "processed": 1,
        "pages": 1,
    }
    grant: dict[str, object] = {
        "id": "private-grant",
        "source": "oura",
        "scope": ["heart_rate"],
        "granted_at": (end - timedelta(hours=2)).isoformat(),
        "revoked_at": None,
    }
    start = end - timedelta(hours=1)
    rows: list[dict[str, Any]] = [
        {
            "source": "oura",
            "type": "heart_rate",
            "unit": "bpm",
            "provenance": "connected_app",
            "consent_id": grant["id"],
            "source_record_id": "heartrate/awake/" + start.isoformat().replace("+00:00", "Z"),
            "started_at": (end - timedelta(hours=1)).isoformat(),
            "value": 72,
        }
    ]
    requests: list[tuple[str, str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            """Suppress request logs in the test report."""

        def deliver(self, data: object) -> None:
            """Write an endpoint response and capture its request."""
            requests.append((self.command, self.path, self.headers["Authorization"]))
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            """Return the sync receipt."""
            self.deliver(receipt)

        def do_GET(self) -> None:
            """Return observations or consent for the authorized account."""
            if self.path.endswith("/consents"):
                self.deliver({"consents": [grant]})
            else:
                self.deliver({"observations": rows})

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            assert request.url.host == "example.org" and request.url.scheme == "https"
            path = request.url.raw_path.decode()
            request.url = httpx.URL(f"http://127.0.0.1:{server.server_port}{path}")

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url="https://example.org",
                event_hooks={"request": [local]},
                trust_env=False,
                headers={"Authorization": "Bearer local-session"},
            ) as client:
                yield Exchange(client, end, receipt, grant, rows, requests)
        finally:
            server.shutdown()
            thread.join()


def test_synthetic_replay(capsys: pytest.CaptureFixture[str]) -> None:
    """The command explicitly labels synthetic measurements without a qualification."""
    previous = sys.argv
    try:
        sys.argv = [oura.__file__, "--replay"]
        with pytest.raises(SystemExit) as result:
            runpy.run_path(oura.__file__, run_name="__main__")
        assert result.value.code == 0
    finally:
        sys.argv = previous
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out) == {
        "mode": "synthetic_replay",
        "samples": 3,
        "mean_bpm": 70,
        "absolute_difference_bpm": 1,
        "qualification": "none",
    }


def test_oura_bench_aggregates_only_requested_source(exchange: Exchange) -> None:
    """No provider identifiers, timestamps or session credentials leave the bench."""
    last = exchange.end - timedelta(microseconds=1)
    exchange.rows.append(
        {
            **exchange.rows[0],
            "source_record_id": "heartrate/rest/" + last.isoformat().replace("+00:00", "Z"),
            "started_at": last.isoformat(),
            "value": 65,
        }
    )
    exchange.rows.extend([{"source": "other"}, {"source": "oura", "consent_id": "old"}])
    result = compare_live(exchange.client, exchange.end, 75, owner_authorized=True)
    assert result == {
        "mode": "live_cloud",
        "samples": 2,
        "mean_bpm": 68.5,
        "absolute_difference_bpm": 6.5,
        "qualification": "none",
    }
    assert [(method, urlsplit(path).path) for method, path, _ in exchange.requests] == [
        ("POST", "/api/v1/health-data/oura/sync"),
        ("GET", "/api/v1/health-data/observations"),
        ("GET", "/api/v1/health-data/consents"),
    ]
    assert all(token == "Bearer local-session" for _, _, token in exchange.requests)
    assert parse_qs(urlsplit(exchange.requests[1][1]).query) == {
        "type": ["heart_rate"],
        "since": [(exchange.end - timedelta(hours=1)).isoformat()],
        "until": [(exchange.end - timedelta(microseconds=1)).isoformat()],
        "limit": ["500"],
    }


def test_live_authority_and_freshness_before_sync(exchange: Exchange) -> None:
    """Decline stale, future and unauthorized measurements before accessing the account."""
    for end, authorized in (
        (exchange.end, False),
        (exchange.end.replace(tzinfo=None), True),
        (exchange.end - timedelta(hours=25), True),
        (exchange.end + timedelta(hours=2), True),
        (exchange.end - timedelta(minutes=1), True),
    ):
        with pytest.raises(ValueError):
            compare_live(exchange.client, end, 70, owner_authorized=authorized)
    assert not exchange.requests


def test_incomplete_sync_and_withdrawn_consent(exchange: Exchange) -> None:
    """A partial sync or revoked or late consent cannot support the comparison."""
    exchange.receipt["has_more"] = True
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.end, 70, owner_authorized=True)
    assert len(exchange.requests) == 1
    exchange.receipt["has_more"] = False
    exchange.grant["revoked_at"] = exchange.end.isoformat()
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.end, 70, owner_authorized=True)
    exchange.grant.update(revoked_at=None, granted_at=exchange.end.isoformat())
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.end, 70, owner_authorized=True)


def test_oura_bench_rejects_unreliable_series(exchange: Exchange) -> None:
    """Reject duplicate identities, time mismatches, truncation and invalid measurements."""
    (first,) = exchange.rows
    for rows in (
        [],
        [{**first, "started_at": (exchange.end - timedelta(minutes=3)).isoformat()}],
        [first] * 500,
        [first, first],
        [{**first, "source_record_id": "heartrate/other/" + first["started_at"]}],
        [{**first, "started_at": (exchange.end - timedelta(minutes=61)).isoformat()}],
        [{**first, "type": "steps"}],
        [{**first, "provenance": "manual"}],
        [{**first, "unit": "Hz"}],
        [{**first, "value": True}],
        [{**first, "value": 251}],
        [{**first, "started_at": exchange.end.isoformat()}],
    ):
        exchange.rows[:] = rows
        with pytest.raises(ValueError):
            compare_live(exchange.client, exchange.end, 70, owner_authorized=True)


def test_live_cli_refuses_unsafe_input(capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI never echoes accidental secrets or accesses a non-HTTPS origin."""
    flags = ["--live", "--owner-authorized", "--hour-ending", "2020-01-01T00:00:00Z"]
    config = {
        "FLUCTARA_BENCH_ORIGIN": "http://example.org",
        "FLUCTARA_BENCH_SESSION": "private-session",
        "FLUCTARA_BENCH_REFERENCE_BPM": "70",
    }
    original = {key: os.environ.get(key) for key in config}
    try:
        os.environ.update(config)
        assert main(["--live"]) == 1
        assert main([*flags, "--token", "private-session"]) == 1
        assert main(flags) == 1
        os.environ["FLUCTARA_BENCH_ORIGIN"] = "https://127.0.0.1:1"
        os.environ["FLUCTARA_BENCH_SESSION"] = ""
        assert main(flags) == 1
        os.environ["FLUCTARA_BENCH_SESSION"] = "private-session"
        assert main(flags) == 1
        output = capsys.readouterr()
        assert "private-session" not in output.err and not output.out
    finally:
        for name, value in original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
