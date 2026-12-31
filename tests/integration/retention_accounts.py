# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signed-in callers for compatibility retention tests
"""Exercise the application with separate accounts and clear their process data."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data

LARGE = "Ž" * 32_768
"""64 KiB before adding the JSON quotes, field name and accompanying fields."""


class Account:
    """A caller of the normal authenticated HTTP routes on the test application."""

    def __init__(self, client: TestClient) -> None:
        """Sign requests as a new account for this test."""
        self.client = client
        self.user_id = f"retention_{uuid4().hex}"
        token = create_token(self.user_id, get_auth_secret())
        self.headers = {"Authorization": f"Bearer {token}"}

    def request(self, method: str, path: str, data: object = None, *, status: int = 200) -> Any:
        """Require the expected HTTP result and return its decoded body."""
        response = self.client.request(method, path, headers=self.headers, json=data)
        assert response.status_code == status, (method, path, response.text[:400])
        return response.json()

    def post(self, path: str, data: object = None, *, status: int = 200) -> Any:
        """Submit a JSON value to the real route, checking acceptance or refusal."""
        return self.request("POST", path, data, status=status)

    def get(self, path: str, *, status: int = 200) -> Any:
        """Read what a subsequent request sees for this account."""
        return self.request("GET", path, status=status)


@contextmanager
def accounts(client: TestClient) -> Iterator[tuple[Account, Account]]:
    """Give a writer and an independent reader their own state for the scope of a test."""
    first, second = Account(client), Account(client)
    try:
        yield first, second
    finally:
        erase_compat_memory_data(first.user_id)
        erase_compat_memory_data(second.user_id)
