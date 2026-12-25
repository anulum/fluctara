# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable Integration Suite
"""Wearable provider surface (hardware v2): Oura, WHOOP, Apple Watch, Garmin, Polar.

No provider API client stands behind this surface. It lists the providers with the
hardware status and requirement, refuses operations
that would need a provider integration with :class:`ProviderIntegrationUnavailable`, and
reports connection and session records stored by earlier versions without presenting
them as live.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, NoReturn

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
from fluctara.refusals import RequestRefusal

COMPLICATION_TYPES = frozenset(
    {"hrv_gauge", "readiness_ring", "strain_bar", "recovery_score", "sleep_quality"}
)
_COMPLICATION_REQUIREMENT = "Complications need a FLUCTARA watchOS app; none exists."
_STANDALONE_REQUIREMENT = (
    "No standalone recorder stores samples; connect a device through /api/v1/devices."
)


@dataclass(frozen=True)
class DeviceProvider:
    """A wearable provider and the catalogue entry that records its integration.

    Attributes
    ----------
    provider_id : str
        Identifier used in routes.
    name : str
        Display name.
    features : list[str]
        Data kinds the vendor offers; this API reads none of them.
    auth_method : str
        How the vendor grants access.
    device_type : DeviceType
        Catalogue entry holding the integration status.
    transport : DeviceTransport
        Catalogue path the provider's data would use.
    """

    provider_id: str
    name: str
    features: list[str]
    auth_method: str
    device_type: DeviceType
    transport: DeviceTransport

    def path(self) -> DevicePath:
        """Return the catalogue path that records this provider's integration."""
        return next(
            path
            for path in DEVICE_CATALOG[self.device_type].paths
            if path.transport is self.transport
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the public provider record with its hardware status and requirement."""
        path = _hardware_path(self)
        return {
            "provider_id": self.provider_id,
            "name": self.name,
            "features": list(self.features),
            "auth_method": self.auth_method,
            "integration": path.status.value,
            "requirement": path.requirement,
        }


def _hardware_path(provider: DeviceProvider) -> DevicePath:
    """Keep tracker imports separate from connections on the hardware API."""
    path = provider.path()
    if path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
        return DevicePath(
            path.transport,
            IntegrationStatus.NOT_INTEGRATED,
            "Hardware connections are unavailable. Only the separate wellness tracker "
            "can import saved records. " + path.requirement,
        )
    return path


_PROVIDERS: dict[str, DeviceProvider] = {
    "oura": DeviceProvider(
        provider_id="oura",
        name="Oura Ring",
        features=["hrv", "sleep", "readiness", "activity"],
        auth_method="OAuth2",
        device_type=DeviceType.OURA_RING,
        transport=DeviceTransport.CLOUD_OAUTH,
    ),
    "whoop": DeviceProvider(
        provider_id="whoop",
        name="WHOOP Strap",
        features=["hrv", "strain", "recovery", "sleep"],
        auth_method="OAuth2",
        device_type=DeviceType.WHOOP_BAND,
        transport=DeviceTransport.CLOUD_OAUTH,
    ),
    "apple_watch": DeviceProvider(
        provider_id="apple_watch",
        name="Apple Watch",
        features=["hrv", "heart_rate", "activity", "sleep"],
        auth_method="HealthKit",
        device_type=DeviceType.APPLE_WATCH,
        transport=DeviceTransport.COMPANION_APP,
    ),
    "garmin": DeviceProvider(
        provider_id="garmin",
        name="Garmin",
        features=["hrv", "stress", "body_battery", "sleep"],
        auth_method="OAuth2",
        device_type=DeviceType.GARMIN,
        transport=DeviceTransport.CLOUD_OAUTH,
    ),
    "polar": DeviceProvider(
        provider_id="polar",
        name="Polar",
        features=["hrv", "orthostatic", "sleep", "training_load"],
        auth_method="OAuth2",
        device_type=DeviceType.POLAR_H10,
        transport=DeviceTransport.CLOUD_OAUTH,
    ),
}


def _provider(provider: str) -> DeviceProvider:
    """Return a known provider or raise ``ValueError`` naming the unknown one."""
    known = _PROVIDERS.get(provider)
    if known is None:
        raise RequestRefusal(f"Unknown provider: {provider}")
    return known


def _unavailable(provider: DeviceProvider, operation: str) -> ProviderIntegrationUnavailable:
    """Build the refusal for a provider operation from its hardware requirement."""
    return ProviderIntegrationUnavailable(
        provider.provider_id, operation, _hardware_path(provider).requirement
    )


class WearableIntegrationSuite(PersistentEngineMixin):
    """Provider listing, refusals and stored records for the hardware v2 routes.

    Records persist in the ORM ``GenericStore`` (engine ``"hardwarev2"``); without a
    database session the mixin falls back to an in-memory store. Nothing new is
    written: earlier versions stored a connection per ``user:provider`` key from any
    client-supplied token (only its mask) and a session record per id, and those rows
    remain readable and disconnectable by their owner.
    """

    _engine_name = "hardwarev2"

    _seal_at_rest = True

    """These rows hold readings from a person's body; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind the suite to a database session, or to the in-memory store."""
        self._init_persistent(db)

    @staticmethod
    def _connection_key(provider: str, user_id: str) -> str:
        return f"{user_id}:{provider}"

    def list_providers(self) -> list[dict[str, Any]]:
        """List every provider with its hardware integration status and requirement."""
        return [provider.to_dict() for provider in _PROVIDERS.values()]

    def connect(
        self,
        provider: str,
        user_id: str,
        access_token: str,
        refresh_token: str | None = None,
    ) -> NoReturn:
        """Refuse a connection; a client-supplied token is neither verified nor stored."""
        known = _provider(provider)
        del user_id, access_token, refresh_token
        raise _unavailable(known, "Connecting with a provider token")

    def disconnect(self, provider: str, user_id: str) -> bool:
        """Mark a stored connection disconnected; return whether one existed."""

        def _mark(data: dict[str, Any]) -> dict[str, Any]:
            data["status"] = "disconnected"
            return data

        updated = self._mutate("connection", self._connection_key(provider, user_id), _mark)
        return updated is not None

    def get_status(self, provider: str, user_id: str) -> dict[str, Any]:
        """Report the caller's stored connection, if any, and the provider's integration.

        A connection stored as ``connected`` by an earlier version is reported as
        ``unverified``: its token was never checked with the provider and nothing reads
        data with it.
        """
        path = _hardware_path(_provider(provider))
        integration = {"integration": path.status.value, "requirement": path.requirement}
        stored = self._load("connection", self._connection_key(provider, user_id))
        if stored is None:
            return {
                "provider": provider,
                "user_id": user_id,
                "status": "not_connected",
            } | integration
        record = dict(stored)
        if record.get("status") == "connected":
            record["status"] = "unverified"
        return record | integration

    def get_oura_readiness(self, user_id: str) -> NoReturn:
        """Refuse Oura readiness; no Oura data is read."""
        del user_id
        raise _unavailable(_PROVIDERS["oura"], "Oura readiness")

    def get_whoop_recovery(self, user_id: str) -> NoReturn:
        """Refuse WHOOP recovery; no WHOOP data is read."""
        del user_id
        raise _unavailable(_PROVIDERS["whoop"], "WHOOP recovery")

    def configure_complication(
        self, user_id: str, complication_type: str, data_source: str
    ) -> NoReturn:
        """Validate the complication type, then refuse: no watchOS app shows complications."""
        del user_id, data_source
        if complication_type not in COMPLICATION_TYPES:
            raise RequestRefusal(
                "complication_type must be one of: " + ", ".join(sorted(COMPLICATION_TYPES))
            )
        raise ProviderIntegrationUnavailable(
            "apple_watch", "Apple Watch complications", _COMPLICATION_REQUIREMENT
        )

    def start_standalone_session(
        self, user_id: str, device_type: str, config: dict[str, Any]
    ) -> NoReturn:
        """Refuse a standalone session; nothing would record its samples."""
        del user_id, device_type, config
        raise ProviderIntegrationUnavailable(
            "standalone_recorder", "Standalone recording", _STANDALONE_REQUIREMENT
        )

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Return a stored session, owner-scoped when ``user_id`` is given.

        Sessions were stored as ``active`` by an earlier version although nothing ever
        recorded into them; they are reported as ``not_recording``.
        """
        if user_id is not None:
            # Owner-scoped read on the store's owner column: a foreign caller
            # gets the same None a missing id yields (no existence oracle).
            stored = self._load_owned("session", session_id, user_id)
        else:
            stored = self._load("session", session_id)
        if stored is None:
            return None
        return stored | {"status": "not_recording", "recording": False}
