# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Database
# License: GNU AGPL v3 | Commercial licensing available
"""Database layer: SQLAlchemy ORM models and session factory."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.db.engine import get_engine, get_session, init_db
    from fluctara.db.models import (
        Base,
        BiometricRecord,
        ClinicalOutcome,
        EntSession,
        Preset,
        Profile,
        QuestionnaireResponseRecord,
        User,
    )

__all__ = [
    "Base",
    "BiometricRecord",
    "ClinicalOutcome",
    "EntSession",
    "Preset",
    "Profile",
    "QuestionnaireResponseRecord",
    "User",
    "get_engine",
    "get_session",
    "init_db",
]

_EXPORTS = {
    "Base": ("fluctara.db.models", "Base"),
    "BiometricRecord": ("fluctara.db.models", "BiometricRecord"),
    "ClinicalOutcome": ("fluctara.db.models", "ClinicalOutcome"),
    "EntSession": ("fluctara.db.models", "EntSession"),
    "Preset": ("fluctara.db.models", "Preset"),
    "Profile": ("fluctara.db.models", "Profile"),
    "QuestionnaireResponseRecord": ("fluctara.db.models", "QuestionnaireResponseRecord"),
    "User": ("fluctara.db.models", "User"),
    "get_engine": ("fluctara.db.engine", "get_engine"),
    "get_session": ("fluctara.db.engine", "get_session"),
    "init_db": ("fluctara.db.engine", "init_db"),
}


def __getattr__(name: str) -> Any:
    try:
        module_name, attr_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc

    module = __import__(module_name, fromlist=[attr_name])
    value = getattr(module, attr_name)
    globals()[name] = value
    return value
