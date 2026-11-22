# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings
"""Withings Health Mate API adapter — weight, BP, sleep, SpO2."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS


class WithingsClient(OAuthClient):
    """Withings API client; credentials from ``WITHINGS_*``. No route uses it yet."""

    AUTH_URL = PROVIDER_ENDPOINTS["withings"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["withings"].token_url
    API_BASE = PROVIDER_ENDPOINTS["withings"].api_base
    ENV_PREFIX = "WITHINGS"

    async def get_measure(self, start_ts: int, end_ts: int, meas_type: int = 1) -> dict[str, Any]:
        """Read measures of ``meas_type`` (1 = weight) between two Unix times in seconds."""
        return await self.api_get(
            f"/measure?action=getmeas&startdate={start_ts}&enddate={end_ts}&meastype={meas_type}"
        )

    async def get_sleep(self, start_ts: int, end_ts: int) -> dict[str, Any]:
        """Request the sleep summaries, passing the integers as ``startdateymd``/``enddateymd``.

        Withings documents those two parameters as ``YYYY-MM-DD`` dates, so Unix times sent
        here do not name the intended days.
        """
        return await self.api_get(
            f"/v2/sleep?action=getsummary&startdateymd={start_ts}&enddateymd={end_ts}"
        )
