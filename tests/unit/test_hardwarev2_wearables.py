# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Integration Suite
"""Tests for the wearable hardware integration engine.

Covers the five provider catalogue, OAuth token masking with the
short-token guard, connect/disconnect/status transitions, the
connection-required guard on Oura readiness, WHOOP recovery (both the
moderate and optimal recommendation branches) and Apple Watch
complications, standalone session start with the default sampling rate,
and a connect-plus-status timing budget.

The engine masks tokens and derives deterministic demo metrics by md5
seed; it has no numerical kernel, so it carries no Rust path.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.hardwarev2.wearables import DeviceConnection, WearableIntegrationSuite
from tests.unit._perf_budget import perf_budget


class TestWearableIntegrationSuite:
    def setup_method(self) -> Any:
        self.engine = WearableIntegrationSuite()

    def test_list_providers(self) -> None:
        providers = self.engine.list_providers()
        assert len(providers) == 5
        names = {p["provider_id"] for p in providers}
        assert "oura" in names
        assert "whoop" in names
        assert "apple_watch" in names

    def test_connect(self) -> None:
        conn = self.engine.connect("oura", "u1", "abcd1234efgh5678")
        assert isinstance(conn, DeviceConnection)
        assert conn.provider == "oura"
        assert conn.status == "connected"
        assert "****" in conn.access_token_masked

    def test_connect_short_token(self) -> None:
        conn = self.engine.connect("oura", "u1", "short")
        assert conn.access_token_masked == "****"

    def test_connect_unknown_provider(self) -> None:
        with pytest.raises(ValueError, match="Unknown provider"):
            self.engine.connect("fitbit", "u1", "token")

    def test_disconnect(self) -> None:
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        assert self.engine.disconnect("oura", "u1") is True

    def test_disconnect_not_connected(self) -> None:
        assert self.engine.disconnect("oura", "u1") is False

    def test_get_status_connected(self) -> None:
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        status = self.engine.get_status("oura", "u1")
        assert status["provider"] == "oura"
        assert status["status"] == "connected"

    def test_get_status_not_connected(self) -> None:
        status = self.engine.get_status("oura", "u1")
        assert status["status"] == "not_connected"

    def test_get_oura_readiness(self) -> None:
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        result = self.engine.get_oura_readiness("u1")
        assert "readiness_score" in result
        assert 65 <= result["readiness_score"] <= 95

    def test_get_oura_readiness_not_connected(self) -> None:
        with pytest.raises(PermissionError):
            self.engine.get_oura_readiness("u1")

    def test_get_whoop_recovery(self) -> None:
        self.engine.connect("whoop", "u1", "abcd1234efgh5678")
        result = self.engine.get_whoop_recovery("u1")
        assert "recovery_score_pct" in result
        assert result["recommendation"] in ("moderate", "optimal")

    def test_get_whoop_recovery_not_connected(self) -> None:
        with pytest.raises(PermissionError):
            self.engine.get_whoop_recovery("u1")

    def test_configure_complication(self) -> None:
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        result = self.engine.configure_complication("u1", "hrv_gauge", "oura")
        assert result["complication_type"] == "hrv_gauge"

    def test_configure_complication_all_types(self) -> None:
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        for ct in ["hrv_gauge", "readiness_ring", "strain_bar", "recovery_score", "sleep_quality"]:
            result = self.engine.configure_complication("u1", ct, "oura")
            assert result["complication_type"] == ct

    def test_configure_complication_invalid_type(self) -> None:
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        with pytest.raises(ValueError, match="complication_type"):
            self.engine.configure_complication("u1", "invalid_type", "oura")

    def test_configure_complication_not_connected(self) -> None:
        with pytest.raises(PermissionError):
            self.engine.configure_complication("u1", "hrv_gauge", "oura")

    def test_start_standalone_session(self) -> None:
        session = self.engine.start_standalone_session("u1", "apple_watch", {"sampling_hz": 10})
        assert session["status"] == "active"
        assert session["sampling_hz"] == 10

    def test_start_standalone_session_default_hz(self) -> None:
        session = self.engine.start_standalone_session("u1", "oura", {})
        assert session["sampling_hz"] == 4

    def test_get_session(self) -> None:
        session = self.engine.start_standalone_session("u1", "oura", {})
        fetched = self.engine.get_session(session["session_id"])
        assert fetched is not None

    def test_get_session_nonexistent(self) -> None:
        assert self.engine.get_session("no-id") is None

    def test_require_connection_disconnected(self) -> None:
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        self.engine.disconnect("oura", "u1")
        with pytest.raises(PermissionError):
            self.engine.get_oura_readiness("u1")


class TestHardwareV2SessionOwnership:
    """The by-id session read scopes to its owner when a caller is supplied."""

    def setup_method(self) -> Any:
        self.engine = WearableIntegrationSuite()
        self.session = self.engine.start_standalone_session("alice", "oura", {})
        self.sid = self.session["session_id"]

    def test_owner_reads_own_session(self) -> None:
        assert self.engine.get_session(self.sid, user_id="alice") == self.session

    def test_foreign_user_gets_nothing(self) -> None:
        assert self.engine.get_session(self.sid, user_id="bob") is None

    def test_unscoped_read_still_returns_session(self) -> None:
        # user_id=None is the internal/unscoped path — behaviour unchanged.
        assert self.engine.get_session(self.sid) == self.session

    def test_missing_id_with_owner_is_none(self) -> None:
        assert self.engine.get_session("no-such-id", user_id="alice") is None


class TestHardwareV2Workflow:
    """Connection state transitions and both WHOOP recommendation branches."""

    def test_connect_status_disconnect_status(self) -> None:
        engine = WearableIntegrationSuite()
        engine.connect("polar", "u9", "abcd1234efgh5678")
        assert engine.get_status("polar", "u9")["status"] == "connected"
        engine.disconnect("polar", "u9")
        assert engine.get_status("polar", "u9")["status"] == "disconnected"

    def test_whoop_recovery_covers_both_recommendations(self) -> None:
        engine = WearableIntegrationSuite()
        recommendations = set()
        for i in range(50):
            uid = f"user-{i}"
            engine.connect("whoop", uid, "abcd1234efgh5678")
            recommendations.add(engine.get_whoop_recovery(uid)["recommendation"])
        assert recommendations == {"moderate", "optimal"}


class TestHardwareV2Performance:
    """Connect and status checks sit on the device-pairing path; keep them cheap."""

    def test_connect_and_status_budget(self) -> None:
        engine = WearableIntegrationSuite()
        start = time.perf_counter()
        for i in range(10_000):
            uid = f"u{i}"
            engine.connect("oura", uid, "abcd1234efgh5678")
            engine.get_status("oura", uid)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), f"connect+status too slow: {elapsed:.3f}s for 10k pairs"
