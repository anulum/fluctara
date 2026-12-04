# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — W3C traceparent
"""A request accepts a traceparent and the response emits one."""

from __future__ import annotations

import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.middleware.observability import TRACEPARENT_HEADER, TraceparentMiddleware

_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(TraceparentMiddleware)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_a_valid_traceparent_keeps_its_trace_id() -> None:
    incoming = "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"
    response = TestClient(_app()).get("/health", headers={TRACEPARENT_HEADER: incoming})
    assert response.status_code == 200
    emitted = response.headers[TRACEPARENT_HEADER]
    match = _TRACEPARENT.fullmatch(emitted)
    assert match is not None
    assert match.group(1) == "0123456789abcdef0123456789abcdef"
    assert match.group(2) != "0123456789abcdef"


def test_a_missing_or_invalid_traceparent_starts_a_new_trace() -> None:
    client = TestClient(_app())
    missing = client.get("/health")
    invalid = client.get("/health", headers={TRACEPARENT_HEADER: "not-a-trace"})
    assert _TRACEPARENT.fullmatch(missing.headers[TRACEPARENT_HEADER])
    assert _TRACEPARENT.fullmatch(invalid.headers[TRACEPARENT_HEADER])
    assert missing.headers[TRACEPARENT_HEADER] != invalid.headers[TRACEPARENT_HEADER]
