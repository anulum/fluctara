# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dexcom Compatibility Bridge
"""Dexcom Share compatibility bridge: it reports the missing integration and refuses data access.

No Dexcom developer application is registered, so no connection can exist and no glucose
reading is ever read or held. Dexcom account passwords are never accepted.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices.wearables_compat_bridges.common import PROVIDER_REQUIREMENTS, unavailable


class DexcomBridge:
    """The Dexcom Share routes' service; it holds no state because no connection can exist."""

    def status(self, user_id: str) -> dict[str, Any]:
        """Report that no Dexcom connection can exist; nothing reads Dexcom data."""
        del user_id
        return {
            "service": "dexcom_share",
            "connected": False,
            "polling": False,
            "region": None,
            "username": None,
            "current": None,
            "integration": "not_integrated",
            "requirement": PROVIDER_REQUIREMENTS["dexcom"],
        }

    def connect(self, user_id: str) -> dict[str, Any]:
        """Refuse a Dexcom connection; no Dexcom API client is integrated."""
        del user_id
        raise unavailable("dexcom", "Dexcom data access")

    def disconnect(self, user_id: str) -> dict[str, Any]:
        """Acknowledge a disconnect; no Dexcom connection is ever held."""
        del user_id
        return {"status": "disconnected"}

    def current(self, user_id: str) -> dict[str, Any]:
        """Refuse a current glucose reading; no Dexcom data is read."""
        del user_id
        raise unavailable("dexcom", "Dexcom data access")

    def readings(self, user_id: str, hours: int) -> dict[str, Any]:
        """Refuse glucose history; no Dexcom data is read."""
        del user_id, hours
        raise unavailable("dexcom", "Dexcom data access")

    def start_polling(self, user_id: str, interval: int) -> dict[str, Any]:
        """Refuse Dexcom polling; no Dexcom data is read."""
        del user_id, interval
        raise unavailable("dexcom", "Dexcom data access")

    def stop_polling(self, user_id: str) -> dict[str, Any]:
        """Refuse Dexcom polling control; no Dexcom data is read."""
        del user_id
        raise unavailable("dexcom", "Dexcom data access")
