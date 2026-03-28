# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed hardware v2 engine — devices, calibrations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMHardwareV2Engine(PersistentEngineMixin):
    _engine_name = "hardwarev2"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def register_device(
        self, user_id: str, model: str, serial: str = "", firmware: str = ""
    ) -> dict[str, Any]:
        did = uuid.uuid4().hex[:16]
        data = {
            "device_id": did,
            "user_id": user_id,
            "model": model,
            "serial": serial,
            "firmware": firmware,
            "status": "active",
            "registered_at": datetime.now(UTC).isoformat(),
        }
        self._store("device", did, data, user_id=user_id)
        return data

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        return self._load("device", device_id)

    def list_devices(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("device", user_id=user_id, limit=limit)

    def calibrate(self, device_id: str, parameters: dict[str, Any] | None = None) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "calibration_id": cid,
            "device_id": device_id,
            "parameters": parameters or {},
            "calibrated_at": datetime.now(UTC).isoformat(),
        }
        self._store("calibration", cid, data)
        return data

    def get_calibration(self, calibration_id: str) -> dict[str, Any] | None:
        return self._load("calibration", calibration_id)

    def list_calibrations(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("calibration", limit=limit)
