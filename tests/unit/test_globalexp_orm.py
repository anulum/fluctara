# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Global Experience ORM
"""Tests for the persistence-backed global experience store.

Covers experience creation, lookup with the not-found return, listing and
deletion, and translation registration and listing. Uses the in-memory backend
(db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.globalexp.orm_experiences import ORMGlobalExperienceStore


def _eng() -> ORMGlobalExperienceStore:
    return ORMGlobalExperienceStore(db=None)


class TestExperiences:
    def test_create_get_list_delete(self):
        eng = _eng()
        exp = eng.create_experience("Aurora", "EU", "desc")
        assert eng.get_experience(exp["experience_id"])["region"] == "EU"
        assert len(eng.list_experiences()) == 1
        assert eng.delete_experience(exp["experience_id"]) is True
        assert eng.get_experience(exp["experience_id"]) is None

    def test_get_missing(self):
        assert _eng().get_experience("nope") is None


class TestTranslations:
    def test_add_and_list(self):
        eng = _eng()
        exp = eng.create_experience("Aurora", "EU")
        eng.add_translation(exp["experience_id"], "sk", "Polárna žiara", "popis")
        assert len(eng.list_translations()) == 1
