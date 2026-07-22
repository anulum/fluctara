# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test I18n Locales

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

LOCALES_DIR = Path(__file__).resolve().parents[2] / "src" / "fluctara" / "i18n" / "locales"

REQUIRED_SECTIONS = {
    "meta",
    "common",
    "nav",
    "session",
    "evs",
    "protocol",
    "biometrics",
    "notifications",
    "auth",
    "errors",
    "onboarding",
}
REQUIRED_COMMON_KEYS = {
    "app_name",
    "ok",
    "cancel",
    "save",
    "delete",
    "loading",
    "error",
    "success",
    "settings",
    "login",
    "signup",
}


def _load_locale(code: str) -> dict[str, Any]:
    path = LOCALES_DIR / f"{code}.json"
    assert path.exists(), f"Locale file {code}.json not found"
    with open(path, encoding="utf-8") as f:
        return cast("dict[str, Any]", json.load(f))


def test_locales_directory_exists() -> None:
    assert LOCALES_DIR.is_dir()


def test_english_locale_exists() -> None:
    data = _load_locale("en")
    assert data["meta"]["language"] == "en"


def test_all_locales_have_required_sections() -> None:
    for path in LOCALES_DIR.glob("*.json"):
        code = path.stem
        data = _load_locale(code)
        missing = REQUIRED_SECTIONS - set(data.keys())
        assert not missing, f"{code}.json missing sections: {missing}"


def test_all_locales_have_common_keys() -> None:
    _ = _load_locale("en")
    for path in LOCALES_DIR.glob("*.json"):
        code = path.stem
        data = _load_locale(code)
        missing = REQUIRED_COMMON_KEYS - set(data.get("common", {}).keys())
        assert not missing, f"{code}.json common missing keys: {missing}"


def test_all_locales_match_english_structure() -> None:
    en = _load_locale("en")
    for path in LOCALES_DIR.glob("*.json"):
        code = path.stem
        if code == "en":
            continue
        data = _load_locale(code)
        for section in REQUIRED_SECTIONS:
            if section == "meta":
                continue
            en_keys = set(en.get(section, {}).keys())
            loc_keys = set(data.get(section, {}).keys())
            missing = en_keys - loc_keys
            assert not missing, f"{code}.json section '{section}' missing keys: {missing}"


def test_meta_fields() -> None:
    for path in LOCALES_DIR.glob("*.json"):
        code = path.stem
        data = _load_locale(code)
        meta = data["meta"]
        assert "language" in meta
        assert "name" in meta
        assert "direction" in meta
        assert meta["direction"] in ("ltr", "rtl")


def test_rtl_languages() -> None:
    for code in ("ar", "he", "fa", "ur"):
        path = LOCALES_DIR / f"{code}.json"
        if not path.exists():
            continue
        data = _load_locale(code)
        assert data["meta"]["direction"] == "rtl", f"{code} should be RTL"


def test_no_empty_translations() -> None:
    for path in LOCALES_DIR.glob("*.json"):
        code = path.stem
        data = _load_locale(code)
        for section, values in data.items():
            if section == "meta":
                continue
            if isinstance(values, dict):
                for key, val in values.items():
                    assert val, f"{code}.json {section}.{key} is empty"


def test_locale_count() -> None:
    files = list(LOCALES_DIR.glob("*.json"))
    assert len(files) >= 4, f"Expected at least 4 locales, got {len(files)}"
