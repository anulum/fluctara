# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Integration Suite
"""Tests for the hardware v2 wearable provider surface.

Covers the provider list and its agreement with the device catalogue, the refusal of
every operation that would need a provider integration (connect, Oura readiness, WHOOP
recovery, Apple Watch complications, standalone sessions), the validation that still
runs before a refusal, and the honest reporting of connection and session records stored
by earlier versions. The suite has no numerical kernel, so it carries no Rust path.
"""

from __future__ import annotations

import pytest

from fluctara.devices.catalog import DEVICE_CATALOG, IntegrationStatus
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable
from fluctara.hardwarev2.wearables import (
    _PROVIDERS,
    COMPLICATION_TYPES,
    WearableIntegrationSuite,
)


def _legacy_connection(
    suite: WearableIntegrationSuite, provider: str, user_id: str, status: str = "connected"
) -> None:
    """Store a connection row shaped like the ones earlier versions wrote."""
    suite._store(
        "connection",
        f"{user_id}:{provider}",
        {
            "connection_id": "0123456789abcdef",
            "provider": provider,
            "user_id": user_id,
            "access_token_masked": "abcd****5678",
            "connected_at": "2026-04-01T10:00:00+00:00",
            "status": status,
        },
        user_id=user_id,
    )


def _legacy_session(suite: WearableIntegrationSuite, session_id: str, user_id: str) -> None:
    """Store a session row shaped like the ones earlier versions wrote."""
    suite._store(
        "session",
        session_id,
        {
            "session_id": session_id,
            "user_id": user_id,
            "device_type": "polar_h10",
            "config": {},
            "started_at": "2026-04-01T10:00:00+00:00",
            "status": "active",
            "sampling_hz": 4,
        },
        user_id=user_id,
    )


class TestProviderList:
    """The provider list states the hardware integration status, not invented accuracy."""

    def test_lists_five_providers_without_accuracy_or_capability_claims(self) -> None:
        """Every provider is listed with integration and requirement only."""
        providers = WearableIntegrationSuite().list_providers()
        assert {p["provider_id"] for p in providers} == {
            "oura",
            "whoop",
            "apple_watch",
            "garmin",
            "polar",
        }
        for provider in providers:
            assert set(provider) == {
                "provider_id",
                "name",
                "features",
                "auth_method",
                "integration",
                "requirement",
            }
            assert provider["integration"] == IntegrationStatus.NOT_INTEGRATED.value

    def test_every_provider_resolves_to_its_catalogue_path(self) -> None:
        """Keep the catalogue requirement but refuse hardware access for tracker imports."""
        for provider in _PROVIDERS.values():
            path = provider.path()
            assert path in DEVICE_CATALOG[provider.device_type].paths
            assert path.transport is provider.transport
            record = provider.to_dict()
            if provider.provider_id in {"oura", "whoop", "polar"}:
                assert path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
                assert record["integration"] == "not_integrated"
                assert "separate wellness tracker" in record["requirement"]
                assert record["requirement"].endswith(path.requirement)
            else:
                assert record["integration"] == path.status.value
                assert record["requirement"] == path.requirement


class TestRefusals:
    """Operations that would need a provider integration are refused."""

    def setup_method(self) -> None:
        """Start each test from an empty in-memory suite."""
        self.suite = WearableIntegrationSuite()

    def test_connect_is_refused_and_stores_nothing(self) -> None:
        """A client token neither connects nor reaches the store."""
        with pytest.raises(ProviderIntegrationUnavailable) as refused:
            self.suite.connect("oura", "u1", "SECRET-RAW-TOKEN-VALUE", "REFRESH-VALUE")
        payload = refused.value.payload()
        assert payload["provider"] == "oura"
        assert payload["requirement"] == _PROVIDERS["oura"].to_dict()["requirement"]
        assert "SECRET" not in str(payload)
        assert "REFRESH" not in str(payload)
        assert self.suite.get_status("oura", "u1")["status"] == "not_connected"

    def test_connect_unknown_provider_is_value_error(self) -> None:
        """An unknown provider is named before any refusal."""
        with pytest.raises(ValueError, match="Unknown provider: fitbit"):
            self.suite.connect("fitbit", "u1", "token")

    @pytest.mark.parametrize(
        ("method", "provider"),
        [("get_oura_readiness", "oura"), ("get_whoop_recovery", "whoop")],
    )
    def test_provider_readings_are_refused_even_with_a_stored_connection(
        self, method: str, provider: str
    ) -> None:
        """A stored connection does not turn into provider readings."""
        _legacy_connection(self.suite, provider, "u1")
        with pytest.raises(ProviderIntegrationUnavailable) as refused:
            getattr(self.suite, method)("u1")
        assert refused.value.provider == provider

    def test_complication_type_is_validated_before_the_refusal(self) -> None:
        """An unknown complication type is a ValueError listing the valid ones."""
        with pytest.raises(ValueError, match="complication_type must be one of"):
            self.suite.configure_complication("u1", "weather", "oura")

    @pytest.mark.parametrize("complication_type", sorted(COMPLICATION_TYPES))
    def test_valid_complication_is_refused(self, complication_type: str) -> None:
        """Every valid complication type is refused; no watchOS app exists."""
        with pytest.raises(ProviderIntegrationUnavailable) as refused:
            self.suite.configure_complication("u1", complication_type, "oura")
        assert refused.value.provider == "apple_watch"
        assert "watchOS" in refused.value.requirement

    def test_standalone_session_is_refused_and_stores_nothing(self) -> None:
        """A standalone session is refused without echoing the client's device type."""
        with pytest.raises(ProviderIntegrationUnavailable) as refused:
            self.suite.start_standalone_session("u1", "<device-from-client>", {"sampling_hz": 10})
        assert refused.value.provider == "standalone_recorder"
        assert "<device-from-client>" not in str(refused.value.payload())


class TestStoredRecords:
    """Records written by earlier versions stay readable without being presented as live."""

    def setup_method(self) -> None:
        """Start each test from an empty in-memory suite."""
        self.suite = WearableIntegrationSuite()

    def test_status_without_a_connection(self) -> None:
        """No stored row reports not_connected with the provider's integration."""
        assert self.suite.get_status("garmin", "u1") == {
            "provider": "garmin",
            "user_id": "u1",
            "status": "not_connected",
            "integration": "not_integrated",
            "requirement": _PROVIDERS["garmin"].path().requirement,
        }

    def test_status_of_unknown_provider_is_value_error(self) -> None:
        """An unknown provider has no status."""
        with pytest.raises(ValueError, match="Unknown provider: bogus"):
            self.suite.get_status("bogus", "u1")

    def test_stored_connected_row_is_reported_unverified(self) -> None:
        """A row stored as connected is reported as unverified."""
        _legacy_connection(self.suite, "oura", "u1")
        status = self.suite.get_status("oura", "u1")
        assert status["status"] == "unverified"
        assert status["connection_id"] == "0123456789abcdef"
        assert status["integration"] == "not_integrated"

    def test_disconnect_marks_the_stored_row(self) -> None:
        """Disconnect flips a stored row and reports a missing one."""
        _legacy_connection(self.suite, "polar", "u9")
        assert self.suite.disconnect("polar", "u9") is True
        assert self.suite.get_status("polar", "u9")["status"] == "disconnected"
        assert self.suite.disconnect("whoop", "u9") is False

    def test_stored_session_is_reported_not_recording(self) -> None:
        """A session stored as active is reported as not recording."""
        _legacy_session(self.suite, "sess-1", "alice")
        session = self.suite.get_session("sess-1")
        assert session is not None
        assert session["status"] == "not_recording"
        assert session["recording"] is False
        assert session["device_type"] == "polar_h10"

    def test_session_read_is_owner_scoped(self) -> None:
        """A foreign owner gets the same None as a missing id."""
        _legacy_session(self.suite, "sess-1", "alice")
        owned = self.suite.get_session("sess-1", user_id="alice")
        assert owned is not None and owned["session_id"] == "sess-1"
        assert self.suite.get_session("sess-1", user_id="bob") is None
        assert self.suite.get_session("no-such-id", user_id="alice") is None
        assert self.suite.get_session("no-such-id") is None
