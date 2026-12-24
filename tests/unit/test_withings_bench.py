# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings cloud bench protocol tests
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

from fluctara.devices.bench import withings
from fluctara.devices.bench.withings import compare_live, main


@dataclass
class Exchange:
    """Public endpoint responses and received requests for a weight comparison."""

    client: httpx.Client
    start: datetime
    receipt: dict[str, object]
    grant: dict[str, object]
    rows: list[dict[str, Any]]
    requests: list[tuple[str, str, str]]


@pytest.fixture
def exchange() -> Iterator[Exchange]:
    """Expose an authenticated synthetic session to the cloud comparison."""
    start = datetime.now(UTC) - timedelta(hours=10)
    receipt: dict[str, object] = {
        "provider": "withings",
        "has_more": False,
        "processed": 1,
        "pages": 1,
    }
    grant: dict[str, object] = {
        "id": "private-grant",
        "source": "withings",
        "scope": ["body_mass"],
        "granted_at": (start - timedelta(hours=2)).isoformat(),
        "revoked_at": None,
    }
    rows: list[dict[str, Any]] = [
        {
            "source": "withings",
            "type": "body_mass",
            "unit": "kg",
            "provenance": "connected_app",
            "consent_id": grant["id"],
            "source_record_id": "measure/123/1",
            "started_at": start.isoformat(),
            "value": 72.25,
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
            """Return observations or consent for the authorised account."""
            if self.path.endswith("/consents"):
                self.deliver({"consents": [grant]})
            else:
                self.deliver({"observations": rows})

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            """Route authenticated test requests to loopback only."""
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
                yield Exchange(client, start, receipt, grant, rows, requests)
        finally:
            server.shutdown()
            thread.join()


def test_synthetic_replay(capsys: pytest.CaptureFixture[str]) -> None:
    """The command explicitly labels synthetic measurements without a qualification."""
    previous = sys.argv
    try:
        sys.argv = [withings.__file__, "--replay"]
        with pytest.raises(SystemExit) as result:
            runpy.run_path(withings.__file__, run_name="__main__")
        assert result.value.code == 0
    finally:
        sys.argv = previous
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out) == {
        "mode": "synthetic_replay",
        "samples": 1,
        "absolute_difference_kg": 0.1,
        "qualification": "none",
    }


def test_exact_body_mass(exchange: Exchange) -> None:
    """Report only the difference for a single authorised measurement and no raw values."""
    exchange.rows.extend([{"source": "other"}, {"source": "withings", "consent_id": "old"}])
    result = compare_live(exchange.client, exchange.start, 72.7, owner_authorized=True)
    assert result == {
        "mode": "live_cloud",
        "samples": 1,
        "absolute_difference_kg": 0.45,
        "qualification": "none",
    }
    assert [(method, urlsplit(path).path) for method, path, _ in exchange.requests] == [
        ("POST", "/api/v1/health-data/withings/sync"),
        ("GET", "/api/v1/health-data/observations"),
        ("GET", "/api/v1/health-data/consents"),
    ]
    assert all(token == "Bearer local-session" for _, _, token in exchange.requests)
    assert parse_qs(urlsplit(exchange.requests[1][1]).query) == {
        "type": ["body_mass"],
        "since": [exchange.start.isoformat()],
        "until": [exchange.start.isoformat()],
        "limit": ["500"],
    }


def test_live_authority_and_freshness_before_sync(exchange: Exchange) -> None:
    """Decline stale, future and unauthorised comparisons before any account access."""
    for start, authorized in (
        (exchange.start, False),
        (exchange.start.replace(tzinfo=None), True),
        (exchange.start - timedelta(days=2), True),
        (exchange.start + timedelta(days=1), True),
    ):
        with pytest.raises(ValueError):
            compare_live(exchange.client, start, 72, owner_authorized=authorized)
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.start, 0, owner_authorized=True)
    assert not exchange.requests


def test_incomplete_sync_and_withdrawn_consent(exchange: Exchange) -> None:
    """Do not compare incomplete or unauthorised results."""
    exchange.receipt["has_more"] = True
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.start, 72, owner_authorized=True)
    assert len(exchange.requests) == 1
    exchange.receipt["has_more"] = False
    exchange.grant["revoked_at"] = exchange.start.isoformat()
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.start, 72, owner_authorized=True)
    exchange.grant.update(revoked_at=None, scope=["sleep_session"])
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.start, 72, owner_authorized=True)
    late = (exchange.start + timedelta(seconds=1)).isoformat()
    exchange.grant.update(scope=["body_mass"], granted_at=late)
    with pytest.raises(ValueError):
        compare_live(exchange.client, exchange.start, 72, owner_authorized=True)


def test_ambiguous_or_invalid_mass(exchange: Exchange) -> None:
    """Reject conflicting, missing or mislabeled observations instead of averaging them."""
    (first,) = exchange.rows
    for rows in (
        [],
        [{**first, "started_at": (exchange.start - timedelta(minutes=3)).isoformat()}],
        [first] * 500,
        [first, first],
        [{**first, "unit": "seconds"}],
        [{**first, "type": "sleep_session"}],
        [{**first, "source_record_id": "measure/123/11"}],
        [{**first, "provenance": "manual"}],
        [{**first, "value": True}],
        [{**first, "value": 501}],
    ):
        exchange.rows[:] = rows
        with pytest.raises(ValueError):
            compare_live(exchange.client, exchange.start, 72, owner_authorized=True)


def test_live_cli_refuses_unsafe_input(capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI never echoes accidental secrets or accesses a non-HTTPS origin."""
    flags = ["--live", "--owner-authorized", "--measured-at", "2020-01-01T00:00:00Z"]
    config = {
        "FLUCTARA_BENCH_ORIGIN": "http://example.org",
        "FLUCTARA_BENCH_SESSION": "private-session",
        "FLUCTARA_BENCH_REFERENCE_KG": "70",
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
