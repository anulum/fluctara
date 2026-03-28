# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Withings Health Mate API adapter — weight, BP, sleep, SpO2."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class WithingsClient(OAuthClient):
    AUTH_URL = "https://account.withings.com/oauth2_user/authorize2"
    TOKEN_URL = "https://wbsapi.withings.net/v2/oauth2"
    API_BASE = "https://wbsapi.withings.net"
    ENV_PREFIX = "WITHINGS"

    async def get_measure(self, start_ts: int, end_ts: int, meas_type: int = 1) -> dict[str, Any]:
        return await self.api_get(
            f"/measure?action=getmeas&startdate={start_ts}&enddate={end_ts}&meastype={meas_type}"
        )

    async def get_sleep(self, start_ts: int, end_ts: int) -> dict[str, Any]:
        return await self.api_get(
            f"/v2/sleep?action=getsummary&startdateymd={start_ts}&enddateymd={end_ts}"
        )
