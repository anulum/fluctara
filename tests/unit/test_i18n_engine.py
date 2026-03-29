# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test I18n Engine

from __future__ import annotations

from fluctara.i18n.engine import I18nEngine


def test_list_languages():
    eng = I18nEngine()
    langs = eng.list_languages()
    assert len(langs) > 0


def test_get_language():
    eng = I18nEngine()
    lang = eng.get_language("en")
    assert lang is not None


def test_set_and_get_translation():
    eng = I18nEngine()
    eng.set_translation("greeting", "en", "Hello")
    result = eng.get_translation("greeting", "en")
    assert result is not None
