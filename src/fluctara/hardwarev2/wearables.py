# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable Integration Suite
"""Wearable integrations (hardware v2): Oura, WHOOP, Apple Watch, Garmin, Polar."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


@dataclass
class DeviceProvider:
    provider_id: str
    name: str
    features: list[str]
    auth_method: str
    accuracy: float
    extra_caps: dict[str, Any] = field(default_factory=dict)


@dataclass
class DeviceConnection:
    connection_id: str
    provider: str
    user_id: str
    access_token_masked: str
    connected_at: str
    status: str = "connected"


_PROVIDERS: dict[str, DeviceProvider] = {
    "oura": DeviceProvider(
        provider_id="oura",
        name="Oura Ring",
        features=["hrv", "sleep", "readiness", "activity"],
        auth_method="OAuth2",
        accuracy=0.99,
    ),
    "whoop": DeviceProvider(
        provider_id="whoop",
        name="WHOOP Strap",
        features=["hrv", "strain", "recovery", "sleep"],
        auth_method="OAuth2",
        accuracy=0.94,
    ),
    "apple_watch": DeviceProvider(
        provider_id="apple_watch",
        name="Apple Watch",
        features=["hrv", "heart_rate", "activity", "sleep"],
        auth_method="HealthKit",
        accuracy=0.97,
        extra_caps={"complications": True},
    ),
    "garmin": DeviceProvider(
        provider_id="garmin",
        name="Garmin",
        features=["hrv", "stress", "body_battery", "sleep"],
        auth_method="OAuth2",
        accuracy=0.95,
        extra_caps={"connect_iq": True},
    ),
    "polar": DeviceProvider(
        provider_id="polar",
        name="Polar",
        features=["hrv", "orthostatic", "sleep", "training_load"],
        auth_method="OAuth2",
        accuracy=0.96,
        extra_caps={"h10": True},
    ),
}


class WearableIntegrationSuite(PersistentEngineMixin):
    """Wearable integrations: provider connections, readiness/recovery, sessions.

    Connections and standalone sessions persist in the ORM ``GenericStore``
    (engine ``"hardwarev2"``) so a pairing survives a restart; without a
    database session the mixin falls back to an in-memory store. A connection
    is one entity per ``user:provider`` key — the key itself scopes the row to
    its owner, and the payload never holds the raw OAuth token, only the mask.
    The provider catalogue and the derived readiness/recovery metrics are
    computed, not stored.
    """

    _engine_name = "hardwarev2"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    @staticmethod
    def _connection_key(provider: str, user_id: str) -> str:
        return f"{user_id}:{provider}"

    def list_providers(self) -> list[dict[str, Any]]:
        return [asdict(p) for p in _PROVIDERS.values()]

    def connect(
        self,
        provider: str,
        user_id: str,
        access_token: str,
        refresh_token: str | None = None,
    ) -> DeviceConnection:
        if provider not in _PROVIDERS:
            raise ValueError(f"Unknown provider: {provider}")
        masked = access_token[:4] + "****" + access_token[-4:] if len(access_token) > 8 else "****"
        conn = DeviceConnection(
            connection_id=uuid.uuid4().hex[:16],
            provider=provider,
            user_id=user_id,
            access_token_masked=masked,
            connected_at=datetime.now(UTC).isoformat(),
        )
        self._store(
            "connection", self._connection_key(provider, user_id), asdict(conn), user_id=user_id
        )
        return conn

    def disconnect(self, provider: str, user_id: str) -> bool:
        def _mark(data: dict[str, Any]) -> dict[str, Any]:
            data["status"] = "disconnected"
            return data

        updated = self._mutate("connection", self._connection_key(provider, user_id), _mark)
        return updated is not None

    def get_status(self, provider: str, user_id: str) -> dict[str, Any]:
        conn = self._load("connection", self._connection_key(provider, user_id))
        if conn is None:
            return {"provider": provider, "user_id": user_id, "status": "not_connected"}
        return conn

    def get_oura_readiness(self, user_id: str) -> dict[str, Any]:
        self._require_connection("oura", user_id)
        seed = int(
            hashlib.md5(
                f"oura:{user_id}:{datetime.now(UTC).date()}".encode(), usedforsecurity=False
            ).hexdigest(),
            16,
        )
        score = 65 + (seed % 30)
        return {
            "user_id": user_id,
            "date": datetime.now(UTC).date().isoformat(),
            "readiness_score": score,
            "hrv_balance": round(40.0 + (seed % 40), 1),
            "resting_hr": 55 + (seed % 15),
            "body_temperature_delta": round(-0.5 + (seed % 10) * 0.1, 2),
            "recovery_index": round(50.0 + (seed % 40), 1),
            "sleep_balance": round(0.7 + (seed % 3) * 0.1, 2),
        }

    def get_whoop_recovery(self, user_id: str) -> dict[str, Any]:
        self._require_connection("whoop", user_id)
        seed = int(
            hashlib.md5(
                f"whoop:{user_id}:{datetime.now(UTC).date()}".encode(), usedforsecurity=False
            ).hexdigest(),
            16,
        )
        pct = 40 + (seed % 55)
        return {
            "user_id": user_id,
            "date": datetime.now(UTC).date().isoformat(),
            "recovery_score_pct": pct,
            "hrv_ms": round(35.0 + (seed % 60), 1),
            "resting_hr": 52 + (seed % 18),
            "sleep_performance_pct": 60 + (seed % 35),
            "strain_yesterday": round(8.0 + (seed % 13), 1),
            "recommendation": "moderate" if pct < 67 else "optimal",
        }

    def configure_complication(
        self, user_id: str, complication_type: str, data_source: str
    ) -> dict[str, Any]:
        self._require_connection("apple_watch", user_id)
        valid = {"hrv_gauge", "readiness_ring", "strain_bar", "recovery_score", "sleep_quality"}
        if complication_type not in valid:
            raise ValueError(f"complication_type must be one of {valid}")
        return {
            "user_id": user_id,
            "complication_type": complication_type,
            "data_source": data_source,
            "configured_at": datetime.now(UTC).isoformat(),
            "watch_face_slot": "corner",
            "refresh_rate_minutes": 15,
        }

    def start_standalone_session(
        self, user_id: str, device_type: str, config: dict[str, Any]
    ) -> dict[str, Any]:
        session_id = uuid.uuid4().hex[:16]
        session = {
            "session_id": session_id,
            "user_id": user_id,
            "device_type": device_type,
            "config": config,
            "started_at": datetime.now(UTC).isoformat(),
            "status": "active",
            "sampling_hz": config.get("sampling_hz", 4),
        }
        self._store("session", session_id, session, user_id=user_id)
        return session

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        if user_id is not None:
            # Owner-scoped read on the store's owner column: a foreign caller
            # gets the same None a missing id yields (no existence oracle).
            return self._load_owned("session", session_id, user_id)
        return self._load("session", session_id)

    def _require_connection(self, provider: str, user_id: str) -> None:
        conn = self._load("connection", self._connection_key(provider, user_id))
        if conn is None or conn["status"] != "connected":
            raise PermissionError(f"{provider} not connected for user {user_id}")
