# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — I18n Accessibility Suite
"""i18n & accessibility suite: translations, accessibility profiles, WCAG audit, ARIA.

The mutable state is persistent: the suite composes
:class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"i18n"``).
Translations are stored one entity per locale (``translations`` entity, id =
locale, payload = the key→record map), so a locale's key set and insertion
order survive; accessibility profiles are one ``profile`` entity per user
(owner-scoped by the user-keyed id); WCAG audit results accumulate in a single
append-ordered ``audits`` entity, whose ``[-limit:]`` read keeps chronological
order. Writes run through the mixin's atomic ``_mutate``/lock. With ``db=None``
the in-memory fallback applies (tests/CLI). The language catalogue, ARIA
config, colour-blind / contrast-mode catalogues and the contrast-ratio
calculator are stateless reference data.
"""

from __future__ import annotations

import hashlib
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class I18nValidationError(ValueError):
    """Authorised refusal raised when i18n or accessibility input violates domain rules."""

    def __init__(self, detail: str) -> None:
        """Initialise the refusal with a fixed caller-safe validation sentence."""
        super().__init__(detail)
        self.detail = detail


class TextDirection(StrEnum):
    """Writing direction for supported interface locales."""

    LTR = "ltr"
    RTL = "rtl"


class WCAGLevel(StrEnum):
    """Supported WCAG conformance audit levels."""

    A = "A"
    AA = "AA"
    AAA = "AAA"


class ColorBlindMode(StrEnum):
    """Supported colour-vision simulation and compensation modes."""

    NONE = "none"
    PROTANOPIA = "protanopia"
    DEUTERANOPIA = "deuteranopia"
    TRITANOPIA = "tritanopia"
    ACHROMAT = "achromat"


class ContrastMode(StrEnum):
    """Supported visual contrast presets."""

    NORMAL = "normal"
    ENHANCED = "enhanced"
    HIGH_CONTRAST = "high_contrast"


class PresentationLens(StrEnum):
    """Supported workspace presentation lenses sharing identical DSP and safety engines."""

    CONTEMPLATIVE = "contemplative"
    INSTRUMENTATION = "instrumentation"


_BOOL_PROFILE_FIELDS = frozenset(
    {
        "screen_reader",
        "keyboard_nav",
        "high_contrast",
        "reduced_motion",
        "dyslexia_friendly",
    }
)
_MUTABLE_PROFILE_FIELDS = _BOOL_PROFILE_FIELDS | frozenset(
    {"language", "color_blind_mode", "contrast_mode", "font_scale", "presentation_lens"}
)


def _sanitise_profile_settings(settings: dict[str, Any]) -> dict[str, Any]:
    sanitised: dict[str, Any] = {}
    for key, value in settings.items():
        if key not in _MUTABLE_PROFILE_FIELDS:
            continue
        if key in _BOOL_PROFILE_FIELDS:
            if not isinstance(value, bool):
                raise I18nValidationError("Invalid boolean profile setting")
            sanitised[key] = value
        elif key == "color_blind_mode":
            try:
                sanitised[key] = ColorBlindMode(value).value
            except ValueError as exc:
                raise I18nValidationError("Invalid color_blind_mode") from exc
        elif key == "language":
            if value is None:
                sanitised[key] = None
            elif not isinstance(value, str):
                raise I18nValidationError("Invalid language")
            else:
                normalised_lang = value.strip().lower()
                if normalised_lang not in SUPPORTED_LANGUAGES and normalised_lang != "qps-rtl":
                    raise I18nValidationError("Unsupported language")
                sanitised[key] = normalised_lang
        elif key == "contrast_mode":
            try:
                sanitised[key] = ContrastMode(value).value
            except ValueError as exc:
                raise I18nValidationError("Invalid contrast_mode") from exc
        elif key == "presentation_lens":
            try:
                sanitised[key] = PresentationLens(value).value
            except ValueError as exc:
                raise I18nValidationError("Invalid presentation_lens") from exc
        else:  # font_scale
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise I18nValidationError("Invalid font_scale")
            scale = float(value)
            if not math.isfinite(scale) or scale <= 0.0 or scale > 5.0:
                raise I18nValidationError("Invalid font_scale")
            sanitised[key] = scale
    return sanitised


SUPPORTED_LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"name": "English", "native": "English", "dir": "ltr"},
    "es": {"name": "Spanish", "native": "Espanol", "dir": "ltr"},
    "fr": {"name": "French", "native": "Francais", "dir": "ltr"},
    "de": {"name": "German", "native": "Deutsch", "dir": "ltr"},
    "it": {"name": "Italian", "native": "Italiano", "dir": "ltr"},
    "pt": {"name": "Portuguese", "native": "Portugues", "dir": "ltr"},
    "nl": {"name": "Dutch", "native": "Nederlands", "dir": "ltr"},
    "pl": {"name": "Polish", "native": "Polski", "dir": "ltr"},
    "cs": {"name": "Czech", "native": "Cestina", "dir": "ltr"},
    "sk": {"name": "Slovak", "native": "Slovencina", "dir": "ltr"},
    "ru": {"name": "Russian", "native": "Russkij", "dir": "ltr"},
    "uk": {"name": "Ukrainian", "native": "Ukrainska", "dir": "ltr"},
    "ja": {"name": "Japanese", "native": "Nihongo", "dir": "ltr"},
    "ko": {"name": "Korean", "native": "Hangugeo", "dir": "ltr"},
    "zh": {"name": "Chinese (Simplified)", "native": "Zhongwen", "dir": "ltr"},
    "zh-TW": {"name": "Chinese (Traditional)", "native": "Zhongwen", "dir": "ltr"},
    "ar": {"name": "Arabic", "native": "al-Arabiyya", "dir": "rtl"},
    "he": {"name": "Hebrew", "native": "Ivrit", "dir": "rtl"},
    "fa": {"name": "Persian", "native": "Farsi", "dir": "rtl"},
    "ur": {"name": "Urdu", "native": "Urdu", "dir": "rtl"},
    "hi": {"name": "Hindi", "native": "Hindi", "dir": "ltr"},
    "bn": {"name": "Bengali", "native": "Bangla", "dir": "ltr"},
    "th": {"name": "Thai", "native": "Phaasa Thai", "dir": "ltr"},
    "vi": {"name": "Vietnamese", "native": "Tieng Viet", "dir": "ltr"},
    "tr": {"name": "Turkish", "native": "Turkce", "dir": "ltr"},
    "sv": {"name": "Swedish", "native": "Svenska", "dir": "ltr"},
    "da": {"name": "Danish", "native": "Dansk", "dir": "ltr"},
    "no": {"name": "Norwegian", "native": "Norsk", "dir": "ltr"},
    "fi": {"name": "Finnish", "native": "Suomi", "dir": "ltr"},
    "el": {"name": "Greek", "native": "Ellinika", "dir": "ltr"},
}


@dataclass
class Translation:
    """Single stored translation string for a key and locale."""

    key: str
    locale: str
    value: str
    context: str = ""
    updated_at: str = ""


@dataclass
class AccessibilityProfile:
    """Persisted per-user accessibility and display preferences."""

    profile_id: str
    user_id: str
    language: str | None = None
    screen_reader: bool = False
    keyboard_nav: bool = False
    high_contrast: bool = False
    reduced_motion: bool = False
    dyslexia_friendly: bool = False
    color_blind_mode: str = "none"
    contrast_mode: str = "normal"
    font_scale: float = 1.0
    presentation_lens: str = PresentationLens.CONTEMPLATIVE.value
    updated_at: str = ""


@dataclass
class WCAGAuditResult:
    """Recorded output of a deterministic WCAG checklist evaluation."""

    audit_id: str
    target_level: str
    passed: bool
    score: float
    violations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    timestamp: str = ""


WCAG_CRITERIA: dict[str, list[dict[str, Any]]] = {
    "A": [
        {"id": "1.1.1", "name": "Non-text Content", "weight": 1.0},
        {"id": "1.3.1", "name": "Info and Relationships", "weight": 1.0},
        {"id": "2.1.1", "name": "Keyboard", "weight": 1.0},
        {"id": "2.4.1", "name": "Bypass Blocks", "weight": 0.8},
        {"id": "3.1.1", "name": "Language of Page", "weight": 0.6},
        {"id": "4.1.1", "name": "Parsing", "weight": 0.8},
        {"id": "4.1.2", "name": "Name, Role, Value", "weight": 1.0},
    ],
    "AA": [
        {"id": "1.4.3", "name": "Contrast (Minimum)", "weight": 1.0},
        {"id": "1.4.4", "name": "Resize Text", "weight": 0.8},
        {"id": "1.4.5", "name": "Images of Text", "weight": 0.6},
        {"id": "2.4.5", "name": "Multiple Ways", "weight": 0.7},
        {"id": "2.4.6", "name": "Headings and Labels", "weight": 0.8},
        {"id": "3.2.3", "name": "Consistent Navigation", "weight": 0.9},
        {"id": "3.2.4", "name": "Consistent Identification", "weight": 0.9},
    ],
    "AAA": [
        {"id": "1.4.6", "name": "Contrast (Enhanced)", "weight": 1.0},
        {"id": "1.4.8", "name": "Visual Presentation", "weight": 0.7},
        {"id": "2.1.3", "name": "Keyboard (No Exception)", "weight": 1.0},
        {"id": "2.4.9", "name": "Link Purpose (Link Only)", "weight": 0.8},
        {"id": "3.1.5", "name": "Reading Level", "weight": 0.6},
        {"id": "3.2.5", "name": "Change on Request", "weight": 0.7},
    ],
}

DEFAULT_ARIA_CONFIG = {
    "live_regions": True,
    "landmark_roles": True,
    "aria_labels": True,
    "focus_management": True,
    "screen_reader_announcements": True,
    "skip_navigation": True,
    "form_validation_alerts": True,
}


class I18nAccessibilitySuite(PersistentEngineMixin):
    """Persistent i18n & accessibility suite: translations, profiles, WCAG audits, ARIA."""

    _engine_name = "i18n"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Select the database session for locale and accessibility preferences."""
        self._init_persistent(db)

    # --- Languages ---

    def list_languages(self) -> list[dict[str, Any]]:
        """Return static metadata for all supported interface languages."""
        return [{"code": code, **info} for code, info in SUPPORTED_LANGUAGES.items()]

    def get_language(self, code: str) -> dict[str, Any] | None:
        """Return language metadata for ``code``, or ``None`` if unsupported."""
        info = SUPPORTED_LANGUAGES.get(code)
        if not info:
            return None
        return {"code": code, **info}

    # --- Translations ---

    def _locale_map(self, locale: str) -> dict[str, dict[str, Any]]:
        """Return the stored key→record map for a locale (empty if none)."""
        state = self._load("translations", locale)
        return state["records"] if state else {}

    def set_translation(self, key: str, locale: str, value: str, context: str = "") -> Translation:
        """Store or overwrite a translation record for ``(locale, key)``."""
        t = Translation(
            key=key,
            locale=locale,
            value=value,
            context=context,
            updated_at=datetime.now(UTC).isoformat(),
        )

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            state["records"][key] = asdict(t)
            return state

        self._mutate("translations", locale, _apply, create_default=lambda: {"records": {}})
        return t

    def get_translation(self, key: str, locale: str, fallback: str = "en") -> dict[str, Any]:
        """Resolve ``key`` in ``locale``, falling back to ``fallback`` or a missing marker."""
        t = self._locale_map(locale).get(key)
        if t:
            return dict(t)
        fb = self._locale_map(fallback).get(key)
        if fb:
            result = dict(fb)
            result["_fallback"] = True
            return result
        return {"key": key, "locale": locale, "value": key, "_missing": True}

    def batch_get_translations(
        self, keys: list[str], locale: str, fallback: str = "en"
    ) -> list[dict[str, Any]]:
        """Resolve multiple translation ``keys`` in ``locale`` preserving input order."""
        return [self.get_translation(k, locale, fallback) for k in keys]

    def list_translations(self, locale: str) -> list[dict[str, Any]]:
        """Return all stored translation records for ``locale``."""
        return [dict(t) for t in self._locale_map(locale).values()]

    def get_translation_coverage(self, locale: str) -> dict[str, Any]:
        """Report how many English reference keys are translated for ``locale``."""
        en_keys = set(self._locale_map("en").keys())
        locale_keys = set(self._locale_map(locale).keys())
        total = len(en_keys)
        translated = len(locale_keys & en_keys)
        return {
            "locale": locale,
            "total_keys": total,
            "translated": translated,
            "coverage_pct": round(100 * translated / total, 1) if total else 0.0,
            "missing_keys": sorted(en_keys - locale_keys),
        }

    # --- Accessibility profiles ---

    def set_profile(self, user_id: str, settings: dict[str, Any]) -> AccessibilityProfile:
        """Create or merge validated accessibility settings for ``user_id``."""
        sanitised = _sanitise_profile_settings(settings)
        # The per-key lock makes the read-modify-write atomic while ignoring
        # unknown or immutable keys (profile_id, user_id, updated_at) on both
        # creation and update.
        with self._key_lock("profile", user_id):
            existing = self._authoritative_load("profile", user_id)
            if existing is not None:
                profile = AccessibilityProfile(**existing)
                for k, v in sanitised.items():
                    setattr(profile, k, v)
                profile.updated_at = datetime.now(UTC).isoformat()
            else:
                profile = AccessibilityProfile(
                    profile_id=uuid.uuid4().hex[:12],
                    user_id=user_id,
                    updated_at=datetime.now(UTC).isoformat(),
                    **sanitised,
                )
            self._store("profile", user_id, asdict(profile), user_id=user_id)
            return profile

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return ``user_id``'s stored accessibility profile, or ``None`` if unset."""
        state = self._load("profile", user_id)
        if not state:
            return None
        result = dict(state)
        result.setdefault("language", None)
        result.setdefault("presentation_lens", PresentationLens.CONTEMPLATIVE.value)
        return result

    # --- WCAG audit ---

    def run_audit(
        self, target_level: str = "AA", components: list[str] | None = None
    ) -> WCAGAuditResult:
        """Run a deterministic WCAG checklist evaluation for ``target_level`` and persist it."""
        del components
        try:
            validated_level = WCAGLevel(target_level).value
        except ValueError as exc:
            raise I18nValidationError("Invalid WCAG target level") from exc

        levels_to_check = ["A"]
        if validated_level in ("AA", "AAA"):
            levels_to_check.append("AA")
        if validated_level == "AAA":
            levels_to_check.append("AAA")

        violations = []
        warnings = []
        total_weight = 0.0
        passed_weight = 0.0

        for level in levels_to_check:
            for criterion in WCAG_CRITERIA[level]:
                total_weight += criterion["weight"]
                # Deterministic simulated criterion check: A at 90%, AA at 80%, AAA at 70%.
                pass_rate = {"A": 0.90, "AA": 0.80, "AAA": 0.70}[level]
                crit_hash = hashlib.sha256(criterion["id"].encode("utf-8")).digest()[0] % 100
                if crit_hash < pass_rate * 100:
                    passed_weight += criterion["weight"]
                else:
                    entry = {
                        "criterion": criterion["id"],
                        "name": criterion["name"],
                        "level": level,
                    }
                    if crit_hash < (pass_rate + 0.1) * 100:
                        warnings.append(entry)
                        passed_weight += criterion["weight"] * 0.5
                    else:
                        violations.append(entry)

        score = round(100 * passed_weight / total_weight, 1)
        passed = len(violations) == 0

        result = WCAGAuditResult(
            audit_id=uuid.uuid4().hex[:12],
            target_level=validated_level,
            passed=passed,
            score=score,
            violations=violations,
            warnings=warnings,
            timestamp=datetime.now(UTC).isoformat(),
        )

        def _apply(state: dict[str, Any]) -> dict[str, Any]:
            state["results"].append(asdict(result))
            return state

        self._mutate("audits", "log", _apply, create_default=lambda: {"results": []})
        return result

    def list_audits(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to the newest ``limit`` recorded WCAG audit entries in append order."""
        if limit <= 0:
            return []
        state = self._load("audits", "log")
        results: list[dict[str, Any]] = state["results"] if state else []
        return [dict(a) for a in results[-limit:]]

    # --- ARIA ---

    def get_aria_config(self) -> dict[str, Any]:
        """Return a detached copy of the default ARIA capability descriptor."""
        return dict(DEFAULT_ARIA_CONFIG)

    # --- Color blind / contrast ---

    def get_color_blind_modes(self) -> list[dict[str, Any]]:
        """Return supported colour-vision modes with human-readable descriptions."""
        descriptions = {
            "none": "Standard vision",
            "protanopia": "Red-blind (1% male, 0.01% female)",
            "deuteranopia": "Green-blind (1% male, 0.01% female)",
            "tritanopia": "Blue-blind (0.003% population)",
            "achromat": "Complete color blindness (0.003% population)",
        }
        return [{"mode": m.value, "description": descriptions[m.value]} for m in ColorBlindMode]

    def get_contrast_modes(self) -> list[dict[str, Any]]:
        """Return supported visual contrast presets and their minimum contrast ratios."""
        ratios = {"normal": 4.5, "enhanced": 7.0, "high_contrast": 10.0}
        return [{"mode": m.value, "min_contrast_ratio": ratios[m.value]} for m in ContrastMode]

    def compute_contrast_ratio(self, fg_hex: str, bg_hex: str) -> dict[str, Any]:
        """Compute WCAG 2.1 contrast ratio and AA/AAA pass flags for two sRGB hex colours."""
        fg_lum = self._relative_luminance(fg_hex)
        bg_lum = self._relative_luminance(bg_hex)
        lighter = max(fg_lum, bg_lum)
        darker = min(fg_lum, bg_lum)
        ratio = round((lighter + 0.05) / (darker + 0.05), 2)
        return {
            "foreground": fg_hex,
            "background": bg_hex,
            "ratio": ratio,
            "passes_aa": ratio >= 4.5,
            "passes_aa_large": ratio >= 3.0,
            "passes_aaa": ratio >= 7.0,
        }

    @staticmethod
    def _relative_luminance(hex_color: str) -> float:
        h = hex_color.lstrip("#")
        if len(h) != 6:
            return 0.0
        try:
            r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
        except ValueError:
            return 0.0

        def _linearise(c: float) -> float:
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        return 0.2126 * _linearise(r) + 0.7152 * _linearise(g) + 0.0722 * _linearise(b)
