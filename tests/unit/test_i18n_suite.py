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
    """English lookup returns its public catalogue identity and writing direction."""
    eng = I18nAccessibilitySuite()
    lang = eng.get_language("en")
    assert lang == {"code": "en", "name": "English", "native": "English", "dir": "ltr"}


def test_set_and_get_translation() -> None:
    """Exact-locale reads preserve the stored text and overwrite only that key and locale."""
    eng = I18nAccessibilitySuite()
    saved = eng.set_translation("greeting", "en", "Hello", context="welcome")
    eng.set_translation("farewell", "en", "Goodbye")
    eng.set_translation("greeting", "sk", "Ahoj")
    result = eng.get_translation("greeting", "en")
    assert result == {
        "key": "greeting",
        "locale": "en",
        "value": "Hello",
        "context": "welcome",
        "updated_at": saved.updated_at,
    }
    eng.set_translation("greeting", "en", "Welcome", context="home")
    assert eng.get_translation("greeting", "en")["value"] == "Welcome"
    assert eng.get_translation("greeting", "en")["context"] == "home"
    assert eng.get_translation("farewell", "en")["value"] == "Goodbye"
    assert eng.get_translation("greeting", "sk")["value"] == "Ahoj"
