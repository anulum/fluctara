# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable authenticated SSGF runtime
"""Provide real registered accounts and application lifespan for SSGF tests."""

from __future__ import annotations

import secrets
import shutil
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import create_app


@dataclass
class SSGFRuntime:
    """Actual application client, registered account identifiers and bearer tokens."""

    client: TestClient
    users: tuple[str, str]
    tokens: tuple[str, str]

    def headers(self, account: int = 0) -> dict[str, str]:
        """Return the disposable account's bearer header.

        Parameters
        ----------
        account : int
            Registered fixture account index, zero or one.

        Returns
        -------
        dict[str, str]
            Actual signed access token in the HTTP authorisation header.
        """
        return {"Authorization": f"Bearer {self.tokens[account]}"}

    def websocket_url(self, account: int = 0) -> str:
        """Return the real socket URL authenticated with the disposable token.

        Parameters
        ----------
        account : int
            Registered fixture account index, zero or one.

        Returns
        -------
        str
            Mounted SSGF socket path carrying that account's real access token.
        """
        return f"/ws/ssgf?token={self.tokens[account]}"


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SSGFRuntime]:
    """Own actual stores/lifespan and remove only this fixture's directory on exit.

    Parameters
    ----------
    tmp_path_factory : pytest.TempPathFactory
        Provider of a uniquely owned directory for real SQL stores.

    Yields
    ------
    SSGFRuntime
        Fully mounted application client with two registered fixture accounts.

    Notes
    -----
    Only environment configuration is scoped; no engine or authentication
    dependency is replaced. Lifespan shutdown precedes connection/store reset
    and removal of the exact directory created by this fixture.
    """
    directory = tmp_path_factory.mktemp("ssgf-real")
    secret = secrets.token_urlsafe(48)
    with pytest.MonkeyPatch.context() as environment:
        for key, value in {
            "FLUCTARA_PRODUCTION": "false",
            "FLUCTARA_AUTH_SECRET": secret,
            "FLUCTARA_AUTH_DB_PATH": str(directory / "auth.db"),
            "FLUCTARA_RIGHTS_DB_PATH": str(directory / "rights.db"),
            "FLUCTARA_DB_PATH": str(directory / "runtime.db"),
            "FLUCTARA_DB_URL": sqlite_url_for_path(directory / "runtime.db"),
            "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
        }.items():
            environment.setenv(key, value)
        reset_user_store()
        store = get_user_store()
        users = tuple(
            store.create_user(f"ssgf-{name}@fluctara.test", name, secrets.token_urlsafe(32)).id
            for name in ("alice", "bob")
        )
        assert len(users) == 2
        try:
            with TestClient(create_app(), raise_server_exceptions=False) as client:
                yield SSGFRuntime(
                    client,
                    (users[0], users[1]),
                    (create_token(users[0], secret), create_token(users[1], secret)),
                )
        finally:
            store.close()
            reset_user_store()
            shutil.rmtree(directory)
