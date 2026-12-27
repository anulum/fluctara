# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HIBP protocol test server
"""Local HTTP harness for the HIBP Pwned Passwords range protocol."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast


@dataclass(frozen=True)
class RecordedHIBPRequest:
    path: str
    headers: dict[str, str]


@dataclass
class HIBPTestServer:
    range_url: str
    requests: list[RecordedHIBPRequest]


@contextmanager
def run_hibp_server(
    password: str,
    *,
    count: int = 42,
    status_code: int = 200,
    malformed_count: bool = False,
) -> Iterator[HIBPTestServer]:
    """Serve one deterministic range response over a real local HTTP socket."""
    digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    suffix = digest[5:]
    raw_count = "invalid" if malformed_count else str(count)
    response_body = f"malformed-row\r\n{suffix}:{raw_count}\r\n{'0' * 35}:0\r\n".encode()
    requests: list[RecordedHIBPRequest] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
            requests.append(
                RecordedHIBPRequest(
                    path=self.path,
                    headers={key.lower(): value for key, value in self.headers.items()},
                )
            )
            self.send_response(status_code)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(response_body)))
            self.end_headers()
            self.wfile.write(response_body)

        def log_message(self, _format: str, *args: object) -> None:
            del args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = cast(tuple[str, int], server.server_address)
    try:
        yield HIBPTestServer(
            range_url=f"http://{host}:{port}/range",
            requests=requests,
        )
    finally:
        server.shutdown()
        thread.join(timeout=120)
        server.server_close()


def expected_prefix(password: str) -> str:
    """Return the five-character HIBP prefix for privacy assertions."""
    return hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()[:5]
