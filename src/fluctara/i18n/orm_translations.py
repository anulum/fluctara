# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Translation Store
"""ORM-backed translation store — translations and locales."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMTranslationStore(PersistentEngineMixin):
    """Persistent translation store: translations and locales."""

    _engine_name = "i18n"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def add_locale(self, code: str, name: str, direction: str = "ltr") -> dict[str, Any]:
        data = {
            "code": code,
            "name": name,
            "direction": direction,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("locale", code, data)
        return data

    def get_locale(self, code: str) -> dict[str, Any] | None:
        return self._load("locale", code)

    def list_locales(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("locale", limit=limit)

    def set_translation(self, locale: str, key: str, value: str) -> dict[str, Any]:
        tid = f"{locale}_{key}"
        data = {
            "translation_id": tid,
            "locale": locale,
            "key": key,
            "value": value,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("translation", tid, data)
        return data

    def get_translation(self, locale: str, key: str) -> dict[str, Any] | None:
        tid = f"{locale}_{key}"
        return self._load("translation", tid)

    def delete_translation(self, locale: str, key: str) -> bool:
        tid = f"{locale}_{key}"
        return self._delete("translation", tid)

    def list_translations(self, limit: int = 200) -> list[dict[str, Any]]:
        return self._list_entities("translation", limit=limit)
