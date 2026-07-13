# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hardware V2 ORM
"""Tests for the persistence-backed wearable device store.

Covers device registration, lookup with the not-found return and per-user
listing, and calibration creation, lookup with the not-found return and
listing. Uses the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.hardwarev2.orm_devices import ORMWearableDeviceStore


def _eng() -> ORMWearableDeviceStore:
    return ORMWearableDeviceStore(db=None)


class TestDevices:
    def test_register_get_list(self):
        eng = _eng()
        device = eng.register_device("u1", "Halo-X", serial="SN1", firmware="1.2")
        assert eng.get_device(device["device_id"])["model"] == "Halo-X"
        assert len(eng.list_devices("u1")) == 1

    def test_get_missing(self):
        assert _eng().get_device("nope") is None


class TestCalibrations:
    def test_calibrate_get_list(self):
        eng = _eng()
        device = eng.register_device("u1", "Halo-X")
        cal = eng.calibrate(device["device_id"], {"gain": 1.5})
        assert eng.get_calibration(cal["calibration_id"])["parameters"]["gain"] == 1.5
        assert len(eng.list_calibrations()) == 1

    def test_get_missing(self):
        assert _eng().get_calibration("nope") is None
