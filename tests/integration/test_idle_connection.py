# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Connections that a proxy keeps
"""A proxy sends a POST over a kept connection only once, so the API must not close it first."""

from __future__ import annotations

import secrets
import time
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

import pytest
from tools import load_baseline as lb

from tests.unit._perf_budget import perf_budget


@pytest.mark.timeout(perf_budget(60.0))
def test_the_api_answers_a_post_on_a_connection_that_was_idle(tmp_path: Path) -> None:
    """Uvicorn closes an idle connection after five seconds unless its command says otherwise."""
    env = lb.production_env(tmp_path, *(secrets.token_hex(32) for _ in range(3)))
    server = lb.ServerProcess(env, lb.free_port(), None, tmp_path / "server.log")
    try:
        server.start()
        with closing(HTTPConnection("127.0.0.1", server.port, timeout=10)) as connection:
            connection.request("GET", "/live")
            answer = connection.getresponse()
            assert answer.status == 200, answer.read()
            answer.read()
            kept = connection.sock
            time.sleep(6)
            connection.request("POST", "/api/v1/auth/login", body=b"{}")
            assert connection.getresponse().status == 422
            assert connection.sock is kept
    finally:
        server.stop()
