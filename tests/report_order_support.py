# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Report write and withdrawal ordering
"""Coordinate a genuine in-flight report insert and an authenticated withdrawal."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

_CONSENT = "/api/v1/privacy/consent"


def withdraw_during_insert(
    client: TestClient,
    user: str,
    headers: dict[str, str],
    path: str,
    body: object,
    expected_status: int,
    purpose: str = "PUR-BIOMETRIC",
    table: str = "generic_store",
) -> None:
    """Hold the first report until the ledger confirms the withdrawal of ``purpose`` began.

    The report is held at this account's first insert into ``table``.
    """
    reached, proceed = Event(), Event()

    def pause_insert(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Stop only this account's first SQL insert, without replacing the database."""
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if f"INSERT INTO {table}" in statement and user in values and not reached.is_set():
            reached.set()
            assert proceed.wait(timeout=120)

    event.listen(Engine, "before_cursor_execute", pause_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(client.post, path, headers=headers, json=body)
            try:
                assert reached.wait(timeout=120)
                withdrawal = pool.submit(
                    client.post, f"{_CONSENT}/withdraw/{purpose}", headers=headers
                )
                deadline = monotonic() + 120
                while True:
                    choice = client.post(
                        "/api/v1/privacy/processing/check",
                        headers=headers,
                        json={"purpose": purpose, "action": "collect"},
                    )
                    if choice.json()["reason"] == "withdrawn":
                        break
                    assert monotonic() < deadline, "Withdrawal never reached the rights store"
            finally:
                proceed.set()
            assert writer.result(timeout=120).status_code == expected_status
            assert withdrawal.result(timeout=120).json() == {"withdrawn": True}
    finally:
        event.remove(Engine, "before_cursor_execute", pause_insert)
