# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test I18n Suite

from __future__ import annotations

from fluctara.i18n.suite import I18nAccessibilitySuite


def test_list_languages() -> None:
    eng = I18nAccessibilitySuite()
    langs = eng.list_languages()
    assert len(langs) > 0


def test_get_language() -> None:
    eng = I18nAccessibilitySuite()
    lang = eng.get_language("en")
    assert lang is not None


def test_set_and_get_translation() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_translation("greeting", "en", "Hello")
    result = eng.get_translation("greeting", "en")
    assert result is not None
