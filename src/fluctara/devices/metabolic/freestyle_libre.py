# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Abbott FreeStyle Libre / LibreLink adapter — flash glucose readings."""

from __future__ import annotations

import os
from typing import Any


class LibreLinkClient:
    """LibreLinkUp API for FreeStyle Libre 2/3 glucose data."""

    API_BASE = "https://api.libreview.io"

    def __init__(self) -> None:
        self._email = os.environ.get("LIBRE_EMAIL", "")
        self._password = os.environ.get("LIBRE_PASSWORD", "")
        self._token: str = ""
        self._patient_id: str = ""

    @property
    def is_authenticated(self) -> bool:
        return bool(self._token)

    async def login(self) -> bool:
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{self.API_BASE}/llu/auth/login",
                json={"email": self._email, "password": self._password},
                headers={
                    "Content-Type": "application/json",
                    "product": "llu.android",
                    "version": "4.7.0",
                },
            ) as resp,
        ):
            if resp.status != 200:
                return False
            data = await resp.json()
            auth = data.get("data", {}).get("authTicket", {})
            self._token = auth.get("token", "")
            return bool(self._token)

    async def get_connections(self) -> list[dict[str, Any]]:
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.API_BASE}/llu/connections",
                headers={"Authorization": f"Bearer {self._token}"},
            ) as resp,
        ):
            resp.raise_for_status()
            data = await resp.json()
            return data.get("data", [])  # type: ignore[no-any-return]

    async def get_glucose_history(self, patient_id: str) -> list[dict[str, Any]]:
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.API_BASE}/llu/connections/{patient_id}/graph",
                headers={"Authorization": f"Bearer {self._token}"},
            ) as resp,
        ):
            resp.raise_for_status()
            data = await resp.json()
            return data.get("data", {}).get("graphData", [])  # type: ignore[no-any-return]
