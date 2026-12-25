# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink sleep bench tests
"""Exercise Polar replay and the authenticated comparison over local HTTP."""

from __future__ import annotations

import json
import runpy
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.devices.bench import polar

_ROOT = "/api/v1/health-data"
type Exchange = tuple[httpx.Client, list[object], list[tuple[str, str, str]]]


@pytest.fixture
def exchange() -> Iterator[Exchange]:
    """Queue synthetic tracker responses and capture authenticated HTTP requests."""
    replies: list[object] = []
    requests: list[tuple[str, str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        """Serve one tracker response per comparison request."""

        def log_message(self, format: str, *args: object) -> None:
            """Keep session details out of test output."""

        def do_GET(self) -> None:
            """Record the request before returning its JSON response."""
            requests.append((self.command, self.path, self.headers["Authorization"]))
            body = json.dumps(replies.pop(0)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def local(request: httpx.Request) -> None:
            """Route the synthetic HTTPS account session only to loopback."""
            assert request.url.host == "example.org" and request.url.scheme == "https"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                base_url="https://example.org",
                event_hooks={"request": [local]},
                trust_env=False,
                headers={"Authorization": "Bearer local-session"},
            ) as client:
                yield client, replies, requests
        finally:
            server.shutdown()
            thread.join()


def _responses(start: datetime, record_id: str) -> list[object]:
    """Supply one permitted Polar night alongside a different provider's reading."""
    grant = {
        "id": "private-grant",
        "source": "polar",
        "scope": ["sleep_duration"],
        "granted_at": (start - timedelta(hours=1)).isoformat(),
        "revoked_at": None,
    }
    row = {
        "source": "polar",
        "type": "sleep_duration",
        "unit": "hours",
        "provenance": "connected_app",
        "consent_id": grant["id"],
        "source_record_id": record_id,
        "started_at": start.astimezone(UTC).isoformat(),
        "value": 7.25,
    }
    return [
        {"provider": "polar", "has_more": False, "processed": 1, "pages": 1},
        {"observations": [row, dict(row, source="whoop")]},
        {"consents": [grant]},
    ]


def test_polar_replay(capsys: pytest.CaptureFixture[str]) -> None:
    """Compare seven hours asleep, excluding the hour awake, against 425 minutes."""
    previous = sys.argv
    try:
        sys.argv = [polar.__file__, "--replay"]
        with pytest.raises(SystemExit) as result:
            runpy.run_path(polar.__file__, run_name="__main__")
        assert result.value.code == 0
    finally:
        sys.argv = previous
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out) == {
        "mode": "synthetic_replay",
        "samples": 1,
        "absolute_difference_minutes": 5,
        "qualification": "none",
    }


def test_polar_uses_exact_start_and_result_date(exchange: Exchange) -> None:
    """Normalise offset-aware start for selection and report only the difference."""
    client, replies, requests = exchange
    start = datetime.now(timezone(timedelta(hours=3))) - timedelta(hours=10)
    day = (start + timedelta(hours=8)).date()
    replies.extend(_responses(start, f"sleep/{day}"))
    result = polar.compare_live(client, start, 438.5, owner_authorized=True)
    assert result == {
        "mode": "live_cloud",
        "samples": 1,
        "absolute_difference_minutes": 3.5,
        "qualification": "none",
    }
    assert [(method, urlsplit(url).path) for method, url, _ in requests] == [
        ("POST", f"{_ROOT}/polar/sync"),
        ("GET", f"{_ROOT}/observations"),
        ("GET", f"{_ROOT}/consents"),
    ]
    assert all(auth == "Bearer local-session" for _, _, auth in requests)
    assert parse_qs(urlsplit(requests[1][1]).query) == {
        "type": ["sleep_duration"],
        "since": [start.astimezone(UTC).isoformat()],
        "until": [start.astimezone(UTC).isoformat()],
        "limit": ["500"],
    }


def test_polar_requires_a_real_canonical_night(exchange: Exchange) -> None:
    """Reject exercise references, WHOOP IDs, impossible and noncanonical dates."""
    client, replies, _ = exchange
    start = datetime.now(UTC) - timedelta(hours=10)
    for invalid in (
        "exercise/2026-01-01",
        "sleep/ecfc6a15-4661-442f-a9a4-f160dd7afae8",
        "sleep/2026-02-29",
        "sleep/20260101",
    ):
        replies.extend(_responses(start, invalid))
        with pytest.raises(ValueError, match="Invalid Polar sleep"):
            polar.compare_live(client, start, 425, owner_authorized=True)


def test_polar_requires_own_completed_sync(exchange: Exchange) -> None:
    """Do not access observations for an unauthorised or cross-provider sync."""
    client, replies, requests = exchange
    start = datetime.now(UTC) - timedelta(hours=10)
    with pytest.raises(ValueError):
        polar.compare_live(client, start, 425, owner_authorized=False)
    assert not requests
    replies.append({"provider": "whoop", "has_more": False})
    with pytest.raises(ValueError, match="Polar sync incomplete"):
        polar.compare_live(client, start, 425, owner_authorized=True)
    assert len(requests) == 1


def test_polar_cli_private_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Never print unapproved input when the operator omits authorization."""
    assert polar.main(["--live", "--sleep-start", "private"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert output.err == "Polar comparison unavailable. Check consent, sync and inputs.\n"
