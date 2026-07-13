# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mobile ORM
"""Tests for the persistence-backed mobile device store.

Covers device registration, lookup with the not-found return and per-user
listing, and push-token registration, lookup with the not-found return and
revocation. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.mobile.orm_devices import ORMMobileDeviceStore


def _eng() -> ORMMobileDeviceStore:
    return ORMMobileDeviceStore(db=None)


class TestDevices:
    def test_register_get_list(self):
        eng = _eng()
        device = eng.register_device("u1", "ios", model="iPhone 17")
        assert eng.get_device(device["device_id"])["platform"] == "ios"
        assert len(eng.list_devices("u1")) == 1

    def test_get_missing(self):
        assert _eng().get_device("nope") is None


class TestPushTokens:
    def test_register_get_revoke(self):
        eng = _eng()
        device = eng.register_device("u1", "android")
        eng.register_push_token("u1", device["device_id"], "tok-123")
        assert eng.get_push_token(device["device_id"])["token"] == "tok-123"
        assert eng.revoke_push_token(device["device_id"]) is True
        assert eng.get_push_token(device["device_id"]) is None

    def test_get_missing(self):
        assert _eng().get_push_token("nope") is None
