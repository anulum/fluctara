# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test I18n

from __future__ import annotations

from fluctara.i18n.suite import I18nAccessibilitySuite


def test_list_languages() -> None:
    eng = I18nAccessibilitySuite()
    langs = eng.list_languages()
    assert len(langs) == 30
    codes = [lang["code"] for lang in langs]
    assert "en" in codes
    assert "ar" in codes


def test_get_language() -> None:
    eng = I18nAccessibilitySuite()
    result = eng.get_language("ar")
    assert result is not None
    assert result["dir"] == "rtl"
    assert eng.get_language("nonexistent") is None


def test_set_and_get_translation() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_translation("nav.home", "en", "Home")
    eng.set_translation("nav.home", "de", "Startseite")
    result = eng.get_translation("nav.home", "de")
    assert result["value"] == "Startseite"


def test_get_translation_fallback() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_translation("nav.home", "en", "Home")
    result = eng.get_translation("nav.home", "fr")
    assert result["value"] == "Home"
    assert result.get("_fallback") is True


def test_get_translation_missing() -> None:
    eng = I18nAccessibilitySuite()
    result = eng.get_translation("missing.key", "en")
    assert result.get("_missing") is True
    assert result["value"] == "missing.key"


def test_batch_get_translations() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_translation("a", "en", "A")
    eng.set_translation("b", "en", "B")
    results = eng.batch_get_translations(["a", "b", "c"], "en")
    assert len(results) == 3
    assert results[0]["value"] == "A"
    assert results[2].get("_missing") is True


def test_list_translations() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_translation("x", "en", "X")
    eng.set_translation("y", "en", "Y")
    result = eng.list_translations("en")
    assert len(result) == 2


def test_translation_coverage() -> None:
    eng = I18nAccessibilitySuite()
    empty = eng.get_translation_coverage("de")
    assert empty["total_keys"] == 0
    assert empty["coverage_pct"] == 0.0
    eng.set_translation("a", "en", "A")
    eng.set_translation("b", "en", "B")
    eng.set_translation("a", "de", "A-de")
    cov = eng.get_translation_coverage("de")
    assert cov["total_keys"] == 2
    assert cov["translated"] == 1
    assert cov["coverage_pct"] == 50.0
    assert "b" in cov["missing_keys"]


def test_set_and_get_accessibility_profile() -> None:
    eng = I18nAccessibilitySuite()
    p = eng.set_profile(
        "u1",
        {
            "screen_reader": True,
            "high_contrast": True,
            "font_scale": 1.5,
        },
    )
    assert p.screen_reader is True
    assert p.font_scale == 1.5
    result = eng.get_profile("u1")
    assert result is not None
    assert result["high_contrast"] is True


def test_update_accessibility_profile() -> None:
    eng = I18nAccessibilitySuite()
    eng.set_profile("u1", {"screen_reader": True})
    updated = eng.set_profile("u1", {"reduced_motion": True})
    assert updated.screen_reader is True
    assert updated.reduced_motion is True


def test_update_accessibility_profile_ignores_unknown_setting() -> None:
    # Updating an existing profile with a key that is not a dataclass attribute
    # is silently ignored (the ``hasattr`` guard), leaving the profile intact.
    eng = I18nAccessibilitySuite()
    eng.set_profile("u1", {"high_contrast": True})
    updated = eng.set_profile("u1", {"not_a_real_field": 123})
    assert updated.high_contrast is True
    assert not hasattr(updated, "not_a_real_field")


def test_run_wcag_audit() -> None:
    eng = I18nAccessibilitySuite()
    result = eng.run_audit("AA")
    assert result.audit_id
    assert result.target_level == "AA"
    assert 0 <= result.score <= 100


def test_list_audits() -> None:
    eng = I18nAccessibilitySuite()
    assert eng.list_audits() == []
    eng.run_audit("A")
    eng.run_audit("AA")
    audits = eng.list_audits()
    assert len(audits) == 2
    assert eng.list_audits(limit=0) == []
    assert eng.list_audits(limit=-3) == []


def test_get_aria_config() -> None:
    eng = I18nAccessibilitySuite()
    config = eng.get_aria_config()
    assert config["live_regions"] is True
    assert config["skip_navigation"] is True


def test_color_blind_modes() -> None:
    eng = I18nAccessibilitySuite()
    modes = eng.get_color_blind_modes()
    assert len(modes) == 5
    names = [m["mode"] for m in modes]
    assert "protanopia" in names


def test_contrast_modes() -> None:
    eng = I18nAccessibilitySuite()
    modes = eng.get_contrast_modes()
    assert len(modes) == 3


def test_compute_contrast_ratio() -> None:
    eng = I18nAccessibilitySuite()
    result = eng.compute_contrast_ratio("#000000", "#FFFFFF")
    assert result["ratio"] == 21.0
    assert result["passes_aa"] is True
    assert result["passes_aaa"] is True


def test_low_contrast_fails() -> None:
    eng = I18nAccessibilitySuite()
    result = eng.compute_contrast_ratio("#777777", "#888888")
    assert result["passes_aa"] is False


def test_contrast_ratio_with_malformed_hex_treats_it_as_black() -> None:
    # A hex that is not six digits after stripping '#' yields zero luminance,
    # so the ratio against white collapses to the 21.0 black-on-white maximum.
    eng = I18nAccessibilitySuite()
    result = eng.compute_contrast_ratio("#fff", "#FFFFFF")
    assert result["ratio"] == 21.0
