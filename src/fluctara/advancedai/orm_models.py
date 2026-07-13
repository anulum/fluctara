# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Model Store
"""ORM-backed model store — training history and model configs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMModelStore(PersistentEngineMixin):
    """Persistent model store: training runs and model configs."""

    _engine_name = "advancedai"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def log_training_run(
        self, model_name: str, epochs: int, metrics: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "run_id": rid,
            "model_name": model_name,
            "epochs": epochs,
            "metrics": metrics or {},
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("training_run", rid, data)
        return data

    def get_training_run(self, run_id: str) -> dict[str, Any] | None:
        return self._load("training_run", run_id)

    def list_training_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("training_run", limit=limit)

    def save_model_config(self, name: str, version: str, config: dict[str, Any]) -> dict[str, Any]:
        mid = uuid.uuid4().hex[:16]
        data = {
            "config_id": mid,
            "name": name,
            "version": version,
            "config": config,
            "saved_at": datetime.now(UTC).isoformat(),
        }
        self._store("model_config", mid, data)
        return data

    def get_model_config(self, config_id: str) -> dict[str, Any] | None:
        return self._load("model_config", config_id)

    def list_model_configs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("model_config", limit=limit)
