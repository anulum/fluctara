# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Database package tests
"""Exercise the public lazy database package facade."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

import fluctara.db as database


def test_database_package_import_defers_the_sqlalchemy_stack() -> None:
    """Importing ``fluctara.db`` does not eagerly load ``engine`` or ``models``."""
    code = """
import json
import sys

import fluctara.db as database

print(json.dumps({
    "engine_loaded": "fluctara.db.engine" in sys.modules,
    "models_loaded": "fluctara.db.models" in sys.modules,
    "exports": database.__all__,
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    result = json.loads(completed.stdout)

    assert result["engine_loaded"] is False
    assert result["models_loaded"] is False
    assert result["exports"] == database.__all__


def test_database_package_resolves_every_public_export_to_its_owner() -> None:
    """Every exported name in ``fluctara.db.__all__`` resolves to its defining object."""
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

    expected = {
        "Base": Base,
        "BiometricRecord": BiometricRecord,
        "ClinicalOutcome": ClinicalOutcome,
        "EntSession": EntSession,
        "Preset": Preset,
        "Profile": Profile,
        "QuestionnaireResponseRecord": QuestionnaireResponseRecord,
        "User": User,
        "get_engine": get_engine,
        "get_session": get_session,
        "init_db": init_db,
    }

    assert {name: getattr(database, name) for name in database.__all__} == expected


def test_database_package_rejects_an_unknown_public_export() -> None:
    """Accessing an undeclared attribute on ``fluctara.db`` raises ``AttributeError``."""
    unknown_name = "unknown_database_export"
    with pytest.raises(
        AttributeError,
        match="module 'fluctara.db' has no attribute 'unknown_database_export'",
    ):
        getattr(database, unknown_name)
