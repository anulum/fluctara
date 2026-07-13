# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test i18n ORM
"""Tests for the persistence-backed internationalisation engine.

Covers locale registration, lookup with the not-found return and listing, and
translation set, lookup with the not-found return, deletion and listing. Uses
the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.i18n.orm_translations import ORMTranslationStore


def _eng() -> ORMTranslationStore:
    return ORMTranslationStore(db=None)


class TestLocales:
    def test_add_get_list(self):
        eng = _eng()
        eng.add_locale("ar", "Arabic", direction="rtl")
        assert eng.get_locale("ar")["direction"] == "rtl"
        assert len(eng.list_locales()) == 1

    def test_get_missing(self):
        assert _eng().get_locale("zz") is None


class TestTranslations:
    def test_set_get_delete_list(self):
        eng = _eng()
        eng.set_translation("sk", "greeting", "Ahoj")
        assert eng.get_translation("sk", "greeting")["value"] == "Ahoj"
        assert len(eng.list_translations()) == 1
        assert eng.delete_translation("sk", "greeting") is True
        assert eng.get_translation("sk", "greeting") is None

    def test_get_missing(self):
        assert _eng().get_translation("sk", "absent") is None
