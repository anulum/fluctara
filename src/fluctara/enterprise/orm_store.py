# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Enterprise Store
"""ORM-backed enterprise store — organizations, licenses, usage."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMEnterpriseStore(PersistentEngineMixin):
    """Persistent enterprise store: organizations, licences, usage records."""

    _engine_name = "enterprise"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_organization(self, name: str, admin_id: str, plan: str = "basic") -> dict[str, Any]:
        oid = uuid.uuid4().hex[:16]
        data = {
            "org_id": oid,
            "name": name,
            "admin_id": admin_id,
            "plan": plan,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("organization", oid, data, user_id=admin_id)
        return data

    def get_organization(self, org_id: str) -> dict[str, Any] | None:
        return self._load("organization", org_id)

    def list_organizations(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("organization", limit=limit)

    def issue_license(self, org_id: str, tier: str, seats: int = 1) -> dict[str, Any]:
        lid = uuid.uuid4().hex[:16]
        data = {
            "license_id": lid,
            "org_id": org_id,
            "tier": tier,
            "seats": seats,
            "active": True,
            "issued_at": datetime.now(UTC).isoformat(),
        }
        self._store("license", lid, data)
        return data

    def get_license(self, license_id: str) -> dict[str, Any] | None:
        return self._load("license", license_id)

    def record_usage(self, org_id: str, metric: str, value: float) -> dict[str, Any]:
        uid = uuid.uuid4().hex[:16]
        data = {
            "usage_id": uid,
            "org_id": org_id,
            "metric": metric,
            "value": value,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("usage", uid, data)
        return data

    def list_usage(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("usage", limit=limit)
