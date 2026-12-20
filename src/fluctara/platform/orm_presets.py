# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Presets
"""ORM-backed preset manager — persists user presets to the database."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import Preset as PresetModel
from fluctara.platform.presets import BUILT_IN, Preset, PresetCategory


class ORMPresetLibrary:
    """Preset library that reads/writes user presets via SQLAlchemy."""

    def __init__(self, db: Session):
        """Use the request's ``db`` session."""
        self._db = db

    def get_builtin(self) -> dict[str, Preset]:
        """Return a copy of the built-in presets by id."""
        return dict(BUILT_IN)

    def get_preset(self, preset_id: str, user_id: str | None = None) -> Preset | None:
        """Fetch a preset by id.

        Built-ins are public. When ``user_id`` is given, a stored preset is
        returned only to its owner — a non-owner gets ``None`` (treated as
        not-found by callers, so the preset's existence is not leaked).
        """
        if preset_id in BUILT_IN:
            return BUILT_IN[preset_id]
        row = self._db.get(PresetModel, preset_id)
        if row is None:
            return None
        if user_id is not None and row.user_id != user_id:
            return None
        return _row_to_preset(row)

    def list_all(
        self, category: PresetCategory | None = None, user_id: str | None = None
    ) -> list[Preset]:
        """Return the built-in presets, then the stored ones (only ``user_id``'s when given).

        Without ``user_id`` every account's stored presets are listed; the routes always pass it.
        """
        builtin = list(BUILT_IN.values())
        if category:
            builtin = [p for p in builtin if p.category == category]

        query = self._db.query(PresetModel)
        if user_id:
            query = query.filter(PresetModel.user_id == user_id)
        if category:
            # params_json stores category; filter in Python for simplicity
            rows = query.all()
            user_presets = [
                _row_to_preset(r) for r in rows if _extract_category(r) == category.value
            ]
        else:
            user_presets = [_row_to_preset(r) for r in query.all()]
        return builtin + user_presets

    def create_user_preset(
        self,
        name: str,
        beat_frequency: float,
        carrier_frequency: float,
        duration_min: int,
        user_id: str,
        category: str | PresetCategory = "custom",
        **kwargs: Any,
    ) -> Preset:
        """Store a preset owned by ``user_id``; the optional fields come from ``kwargs``.

        Raises ``ValueError`` for an unknown category before writing to the database.
        """
        validated_category = PresetCategory(category)
        row = PresetModel(
            user_id=user_id,
            name=name,
            description=kwargs.get("description", ""),
            carrier_hz=carrier_frequency,
            beat_hz=beat_frequency,
            noise_type=kwargs.get("noise_type"),
            noise_amp=kwargs.get("noise_amp"),
            params_json=json.dumps(
                {
                    "duration_min": duration_min,
                    "category": validated_category.value,
                    "modulation_depth": kwargs.get("modulation_depth", 0.8),
                    "fade_in_s": kwargs.get("fade_in_s", 10.0),
                    "fade_out_s": kwargs.get("fade_out_s", 10.0),
                    "tags": kwargs.get("tags", []),
                    "contraindications": kwargs.get("contraindications", []),
                    "references": kwargs.get("references", []),
                }
            ),
        )
        self._db.add(row)
        self._db.commit()
        self._db.refresh(row)
        return _row_to_preset(row)

    def delete_user_preset(self, preset_id: str, user_id: str | None = None) -> bool:
        """Delete a stored preset.

        Built-in presets cannot be deleted. With ``user_id`` set, deletion requires
        ownership. Requests from other users leave the preset unchanged.
        """
        if preset_id in BUILT_IN:
            return False
        row = self._db.get(PresetModel, preset_id)
        if row is None:
            return False
        if user_id is not None and row.user_id != user_id:
            return False
        self._db.delete(row)
        self._db.commit()
        return True

    def search(self, query: str, user_id: str | None = None) -> list[Preset]:
        """Return presets matching ``query``: name or description in any case, tags as written."""
        q = query.lower()
        return [
            p
            for p in self.list_all(user_id=user_id)
            if q in p.name.lower() or q in p.description.lower() or any(q in t for t in p.tags)
        ]


def _safe_category(raw: Any) -> PresetCategory:
    """Resolve ``raw`` to a :class:`PresetCategory`, falling back to ``CUSTOM``."""
    try:
        return PresetCategory(raw)
    except ValueError:
        return PresetCategory.CUSTOM


def _extract_category(row: PresetModel) -> str:
    try:
        params = json.loads(row.params_json or "{}")
        return _safe_category(params.get("category", "custom")).value
    except json.JSONDecodeError, TypeError:
        return "custom"


def _row_to_preset(row: PresetModel) -> Preset:
    try:
        params = json.loads(row.params_json or "{}")
    except json.JSONDecodeError, TypeError:
        params = {}

    return Preset(
        preset_id=row.id,
        name=row.name,
        description=row.description or "",
        category=_safe_category(params.get("category", "custom")),
        beat_frequency=row.beat_hz or 0.0,
        carrier_frequency=row.carrier_hz or 0.0,
        duration_min=params.get("duration_min", 30),
        modulation_depth=params.get("modulation_depth", 0.8),
        fade_in_s=params.get("fade_in_s", 10.0),
        fade_out_s=params.get("fade_out_s", 10.0),
        tags=params.get("tags", []),
        contraindications=params.get("contraindications", []),
        references=params.get("references", []),
        created_by=row.user_id,
    )
