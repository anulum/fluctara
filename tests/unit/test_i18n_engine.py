# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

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
