# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — i18n & Accessibility Standalone Compatibility
"""Standalone-compatible /api/v3/i18n/* routes.

Mirrors the standalone API for
internationalisation & WCAG accessibility — language catalogue,
translation lookup/store, accessibility profiles, WCAG audit
heuristics, ARIA element configuration, keyboard shortcuts, user
locale preferences, and locale-aware formatting.

**Caveats (lead first):**
- Closed-form stub only — translations are stored in-memory and
  there is NO real localisation backend, NO PO/JSON file ingestion,
  NO ICU MessageFormat parser. Plural rules are nominal labels only.
- Language catalogue is a representative seeded subset (8
  languages) — NOT the standalone's full 30-language matrix.
  Missing language codes return 404, NOT a fallback.
- WCAG audit is a deterministic scoring heuristic that buckets
  issues by URL hash — NO real DOM crawl, NO accessibility tree
  traversal, NO axe-core / pa11y delegation.
- Language detection is a thin Unicode block sniffer copied from
  the standalone — NO statistical language model, NO library.
- Accessibility CSS generator returns a string of nominal CSS
  rules — NOT a tested theme.
- Keyboard shortcuts are an in-memory list — NO desktop integration.
- Tests check the HTTP contract and who owns a shared entry after
  replacement. Locale fidelity and WCAG conformance need separate review.

**Contract-locked American spellings (do NOT rename):**
- The route surface includes `/accessibility/color-blind-modes`,
  the `color_blind_mode` request field, and the `color_blind_mode`
  response field. These mirror standalone JSON keys / URL paths.
- `ColorBlindMode` enum values (`none`, `protanopia`, …) are
  contract-locked.
- `AccessibilityFeature` enum value `color_blind_mode` is the
  standalone wire value.
- `focus_highlight_color` request field uses American "color".
- All of these are pinned by the standalone contract surface.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.retention import AccountRecords, checked, owners_of
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/i18n", tags=["i18n-accessibility"])


# -----------------------------------------------------------------------------
# Enums (American spellings preserved verbatim per standalone wire contract)
# -----------------------------------------------------------------------------


class TextDirection(StrEnum):
    """Script reading direction for a locale (left-to-right or right-to-left)."""

    LTR = "ltr"
    RTL = "rtl"


class WCAGLevel(StrEnum):
    """WCAG conformance tiers supported by the static criteria reference."""

    A = "A"
    AA = "AA"
    AAA = "AAA"


# Contract-locked: American "color_blind_mode" comes from the standalone
# AccessibilityFeature enum and is part of the public wire contract.
class AccessibilityFeature(StrEnum):
    """Named accessibility feature flags exposed by the compatibility surface."""

    SCREEN_READER = "screen_reader"
    KEYBOARD_NAV = "keyboard_navigation"
    HIGH_CONTRAST = "high_contrast"
    REDUCED_MOTION = "reduced_motion"
    LARGE_TEXT = "large_text"
    FOCUS_INDICATORS = "focus_indicators"
    SKIP_LINKS = "skip_links"
    ARIA_LABELS = "aria_labels"
    ALT_TEXT = "alt_text"
    CAPTIONS = "captions"
    AUDIO_DESCRIPTIONS = "audio_descriptions"
    COLOR_BLIND = "color_blind_mode"  # American — contract-locked
    DYSLEXIA_FONT = "dyslexia_font"


# Contract-locked: standalone uses American "ColorBlindMode" / "color_blind_mode".
class ColorBlindMode(StrEnum):
    """Colour-vision deficiency filter modes (American spelling contract-locked)."""

    NONE = "none"
    PROTANOPIA = "protanopia"
    DEUTERANOPIA = "deuteranopia"
    TRITANOPIA = "tritanopia"
    ACHROMATOPSIA = "achromatopsia"


class ContrastMode(StrEnum):
    """Display contrast presets supported on accessibility profiles."""

    NORMAL = "normal"
    HIGH = "high"
    VERY_HIGH = "very_high"
    INVERTED = "inverted"


_COLOR_BLIND_DESCRIPTIONS: dict[str, str] = {
    "none": "No color adjustments",
    "protanopia": "Red-blind (1% of males)",
    "deuteranopia": "Green-blind (6% of males)",
    "tritanopia": "Blue-blind (rare)",
    "achromatopsia": "Total color blindness (very rare)",
}


# -----------------------------------------------------------------------------
# Seeded language catalogue — representative subset only
# -----------------------------------------------------------------------------


def _lang(
    code: str,
    name: str,
    native_name: str,
    direction: TextDirection,
    region: str,
    date_format: str,
    number_format: str,
    currency_symbol: str,
    plural_rules: list[str],
    completion_percent: float = 100.0,
) -> dict[str, Any]:
    return {
        "code": code,
        "name": name,
        "native_name": native_name,
        "direction": direction.value,
        "region": region,
        "date_format": date_format,
        "time_format": "HH:mm",
        "number_format": number_format,
        "currency_symbol": currency_symbol,
        "plural_rules": plural_rules,
        "completion_percent": completion_percent,
    }


_SEED_LANGUAGES: dict[str, dict[str, Any]] = {
    "en": _lang(
        "en",
        "English",
        "English",
        TextDirection.LTR,
        "GB",
        "YYYY-MM-DD",
        "1,234.56",
        "£",
        ["one", "other"],
        100.0,
    ),
    "es": _lang(
        "es",
        "Spanish",
        "Español",
        TextDirection.LTR,
        "ES",
        "DD/MM/YYYY",
        "1.234,56",
        "€",
        ["one", "other"],
        95.0,
    ),
    "fr": _lang(
        "fr",
        "French",
        "Français",
        TextDirection.LTR,
        "FR",
        "DD/MM/YYYY",
        "1 234,56",
        "€",
        ["one", "other"],
        92.0,
    ),
    "de": _lang(
        "de",
        "German",
        "Deutsch",
        TextDirection.LTR,
        "DE",
        "DD.MM.YYYY",
        "1.234,56",
        "€",
        ["one", "other"],
        88.0,
    ),
    "ar": _lang(
        "ar",
        "Arabic",
        "العربية",
        TextDirection.RTL,
        "SA",
        "DD/MM/YYYY",
        "1,234.56",
        "ر.س",
        ["zero", "one", "two", "few", "many", "other"],
        70.0,
    ),
    "he": _lang(
        "he",
        "Hebrew",
        "עברית",
        TextDirection.RTL,
        "IL",
        "DD/MM/YYYY",
        "1,234.56",
        "₪",
        ["one", "two", "many", "other"],
        65.0,
    ),
    "zh-CN": _lang(
        "zh-CN",
        "Chinese (Simplified)",
        "简体中文",
        TextDirection.LTR,
        "CN",
        "YYYY/MM/DD",
        "1,234.56",
        "¥",
        ["other"],
        80.0,
    ),
    "ja": _lang(
        "ja",
        "Japanese",
        "日本語",
        TextDirection.LTR,
        "JP",
        "YYYY/MM/DD",
        "1,234.56",
        "¥",
        ["other"],
        75.0,
    ),
}

_SEED_NAMESPACES: list[dict[str, Any]] = [
    {"id": "common", "name": "Common", "description": "Shared UI labels", "key_count": 12},
    {"id": "errors", "name": "Errors", "description": "Error messages", "key_count": 8},
    {"id": "settings", "name": "Settings", "description": "User settings labels", "key_count": 5},
]

_SEED_SHORTCUTS: list[dict[str, Any]] = [
    {
        "id": "open-search",
        "key": "K",
        "modifiers": ["Ctrl"],
        "action": "open_search",
        "description": "Open quick search",
        "category": "navigation",
        "customizable": True,
        "enabled": True,
    },
    {
        "id": "toggle-help",
        "key": "?",
        "modifiers": [],
        "action": "toggle_help",
        "description": "Toggle help overlay",
        "category": "general",
        "customizable": True,
        "enabled": True,
    },
    {
        "id": "increase-font",
        "key": "+",
        "modifiers": ["Ctrl"],
        "action": "increase_font",
        "description": "Increase font size",
        "category": "accessibility",
        "customizable": False,
        "enabled": True,
    },
]


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_languages: dict[str, dict[str, Any]] = {}
_namespaces: list[dict[str, Any]] = []
_translations: dict[str, dict[str, dict[str, Any]]] = {}  # lang -> key -> entry
_aria_configs: dict[str, dict[str, Any]] = {}
_shortcuts: dict[str, dict[str, Any]] = {}
_user_prefs: dict[str, dict[str, Any]] = {}


def _remove_translation(target: tuple[str, str], _writer: str) -> None:
    """Remove just this translation and release an empty language bucket."""
    language, key = target
    bucket = _translations[language]
    del bucket[key]
    if not bucket:
        del _translations[language]


def _retire_profile(profile_id: str, profile: dict[str, Any]) -> None:
    """Clear a preference that refers to this retired profile."""
    prefs = _user_prefs.get(profile["user_id"])
    if prefs is not None and prefs["accessibility_profile_id"] == profile_id:
        prefs["accessibility_profile_id"] = None


_translation_writers: AccountRecords[tuple[str, str], str] = AccountRecords(
    lambda _, writer: writer, _remove_translation
)
_aria_writers = owners_of(_aria_configs)
# There are only three editable fields per seeded shortcut. A later writer
# of one field must not take ownership of another writer's settings.
_shortcut_writers: dict[tuple[str, str], str] = {}
_profiles: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, profile: profile["user_id"], _retire_profile
)


def _seed() -> None:
    """Restore the original catalogue and clear each account and writer index."""
    _languages.clear()
    _languages.update({k: dict(v) for k, v in _SEED_LANGUAGES.items()})
    _namespaces.clear()
    _namespaces.extend(dict(ns) for ns in _SEED_NAMESPACES)
    _translations.clear()
    _translation_writers.clear()
    _aria_writers.clear()
    _shortcut_writers.clear()
    _profiles.clear()
    _aria_configs.clear()
    _shortcuts.clear()
    for s in _SEED_SHORTCUTS:
        _shortcuts[s["id"]] = dict(s)
    _user_prefs.clear()


_seed()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _require_language(code: str) -> dict[str, Any]:
    lang = _languages.get(code)
    if lang is None:
        raise HTTPException(404, "Language not found")
    return lang


def _language_completion(code: str) -> dict[str, Any]:
    """Closed-form completion stat — uses seeded percentage + counts."""
    lang = _languages.get(code)
    percent = float(lang["completion_percent"]) if lang else 0.0
    translated = sum(1 for t in _translations.get(code, {}).values() if t["value"])
    return {
        "code": code,
        "translated_keys": translated,
        "completion_percent": percent,
    }


def _parse_contrast_mode(value: str | None) -> ContrastMode:
    if not value:
        return ContrastMode.NORMAL
    try:
        return ContrastMode(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid contrast or color blind mode") from exc


def _parse_color_blind_mode(value: str | None) -> ColorBlindMode:
    if not value:
        return ColorBlindMode.NONE
    try:
        return ColorBlindMode(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid contrast or color blind mode") from exc


def _parse_wcag_level(value: str) -> WCAGLevel:
    try:
        return WCAGLevel(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid WCAG level") from exc


def _interpolate(template: str, variables: dict[str, str] | None) -> str:
    if not variables:
        return template
    result = template
    for k, v in variables.items():
        result = result.replace(f"{{{k}}}", v)
    return result


def _owned_profile(profile_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own profile, or 404 for a missing OR foreign id.

    Accessibility profiles are private to the user who created them (the create
    route stamps ``user_id``). Resolving a foreign ``profile_id`` to the same 404
    a missing one returns keeps ownership from leaking an existence oracle.
    """
    profile = _profiles.get(profile_id)
    if profile is None or profile["user_id"] != user_id:
        raise HTTPException(404, "Profile not found")
    return profile


def _serialise_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": profile["id"],
        "user_id": profile["user_id"],
        "name": profile["name"],
        "features": profile["features"],
        "contrast_mode": profile["contrast_mode"],
        "color_blind_mode": profile["color_blind_mode"],
        "font_size_scale": profile["font_size_scale"],
        "reduced_motion": profile["reduced_motion"],
        "screen_reader_optimized": profile["screen_reader_optimized"],
        "keyboard_only": profile["keyboard_only"],
        "focus_highlight_color": profile["focus_highlight_color"],
        "custom_css": profile["custom_css"],
        "created": profile["created"],
        "last_updated": profile["last_updated"],
    }


def _serialise_shortcut(shortcut: dict[str, Any]) -> dict[str, Any]:
    mods = shortcut["modifiers"]
    combo = "+".join([*mods, shortcut["key"]]) if mods else shortcut["key"]
    return {
        "id": shortcut["id"],
        "key": shortcut["key"],
        "modifiers": shortcut["modifiers"],
        "key_combo": combo,
        "action": shortcut["action"],
        "description": shortcut["description"],
        "category": shortcut["category"],
        "customizable": shortcut["customizable"],
        "enabled": shortcut["enabled"],
    }


def _wcag_checks_for(level: WCAGLevel) -> list[dict[str, str]]:
    base = [
        {"id": "1.1.1", "title": "Non-text Content", "level": "A"},
        {"id": "1.3.1", "title": "Info and Relationships", "level": "A"},
        {"id": "2.1.1", "title": "Keyboard", "level": "A"},
        {"id": "2.4.3", "title": "Focus Order", "level": "A"},
        {"id": "3.3.1", "title": "Error Identification", "level": "A"},
    ]
    aa = [
        {"id": "1.4.3", "title": "Contrast (Minimum)", "level": "AA"},
        {"id": "2.4.6", "title": "Headings and Labels", "level": "AA"},
        {"id": "3.2.4", "title": "Consistent Identification", "level": "AA"},
    ]
    aaa = [
        {"id": "1.4.6", "title": "Contrast (Enhanced)", "level": "AAA"},
        {"id": "2.4.10", "title": "Section Headings", "level": "AAA"},
    ]
    if level == WCAGLevel.A:
        return base
    if level == WCAGLevel.AA:
        return base + aa
    return base + aa + aaa


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class TranslationRequest(BaseModel):
    """Payload for resolving a single translation key with optional interpolation."""

    key: str = Field(..., min_length=1)
    language: str = "en"
    variables: dict[str, str] | None = None
    count: int | None = None


class TranslationBatchRequest(BaseModel):
    """Payload for resolving a non-empty list of translation keys for one locale."""

    keys: list[str] = Field(..., min_length=1)
    language: str = "en"


class AddTranslationRequest(BaseModel):
    """Payload for storing a translation entry and optional plural forms."""

    key: str = Field(..., min_length=1)
    language: str
    value: str = Field(..., min_length=1)
    context: str | None = None
    plural_forms: dict[str, str] | None = None
    translator: str | None = None


# Contract-locked American spellings: focus_highlight_color +
# color_blind_mode are part of the standalone wire contract.
class AccessibilityProfileRequest(BaseModel):
    """Payload for creating an owner-scoped accessibility profile."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(..., min_length=1)
    features: dict[str, bool] | None = None
    contrast_mode: str | None = "normal"
    color_blind_mode: str | None = "none"
    font_size_scale: float = Field(1.0, ge=0.5, le=3.0)
    reduced_motion: bool = False
    screen_reader_optimized: bool = False
    keyboard_only: bool = False
    focus_highlight_color: str = "#0066ff"
    custom_css: str | None = None


class AccessibilityProfileUpdateRequest(BaseModel):
    """Payload for partially updating an owned accessibility profile."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str | None = None
    features: dict[str, bool] | None = None
    contrast_mode: str | None = None
    color_blind_mode: str | None = None
    font_size_scale: float | None = Field(None, ge=0.5, le=3.0)
    reduced_motion: bool | None = None
    screen_reader_optimized: bool | None = None
    keyboard_only: bool | None = None
    focus_highlight_color: str | None = None
    custom_css: str | None = None


class WCAGAuditRequest(BaseModel):
    """Payload for the unimplemented WCAG audit endpoint (always returns HTTP 501)."""

    page_url: str = Field(..., min_length=1)
    level: str = "AA"


class ARIAConfigRequest(BaseModel):
    """Payload describing ARIA attributes for a UI element identifier."""

    element_id: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    label: str | None = None
    labelledby: str | None = None
    describedby: str | None = None
    live: str | None = None
    atomic: bool = False
    relevant: str | None = None
    expanded: bool | None = None
    haspopup: str | None = None
    controls: str | None = None
    owns: str | None = None
    hidden: bool = False


class UserPreferencesRequest(BaseModel):
    """Payload for saving a caller's locale, timezone and formatting preferences."""

    language: str = Field(..., min_length=1)
    timezone: str = "UTC"
    date_format: str | None = None
    time_format: str | None = None
    first_day_of_week: int = Field(0, ge=0, le=6)
    accessibility_profile_id: str | None = None


class KeyboardShortcutUpdateRequest(BaseModel):
    """Payload for customising a mutable keyboard shortcut binding."""

    key: str | None = None
    modifiers: list[str] | None = None
    enabled: bool | None = None


# -----------------------------------------------------------------------------
# Routes — status & languages
# -----------------------------------------------------------------------------


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the catalogue's size and the caller's own accessibility profiles.

    The profile count used to span every account, telling a caller how many other people
    had made one. ``wcag_audits`` is zero because no audit is performed at all: see
    :func:`run_wcag_audit`.
    """
    with _LOCK:
        return {
            "status": "operational",
            "languages": len(_languages),
            "translations": sum(len(t) for t in _translations.values()),
            "accessibility_profiles": len(_profiles.keys_for(user_id)),
            "wcag_audits": 0,  # no audit is produced; see run_wcag_audit
        }


@router.get("/languages")
def get_languages() -> dict[str, Any]:
    """Return every language in the seeded compatibility catalogue."""
    with _LOCK:
        languages = [dict(lang) for lang in _languages.values()]
    return {"languages": languages, "total": len(languages)}


# Static /languages/rtl is registered BEFORE dynamic /languages/{code}
# so the literal is matched first. The standalone source declares them
# in the opposite order which makes /languages/rtl unreachable in
# upstream — we deliberately diverge to honour the contract intent.
@router.get("/languages/rtl")
def get_rtl_languages() -> dict[str, Any]:
    """Return all right-to-left locales registered in the catalogue."""
    with _LOCK:
        rtl_languages = [
            {"code": lang["code"], "name": lang["name"], "native_name": lang["native_name"]}
            for lang in _languages.values()
            if lang["direction"] == TextDirection.RTL.value
        ]
    return {"rtl_languages": rtl_languages, "total": len(rtl_languages)}


@router.get("/languages/{code}")
def get_language(code: str) -> dict[str, Any]:
    """Return metadata and translation completion stats for one locale, or HTTP 404."""
    with _LOCK:
        lang = _require_language(code)
        completion = _language_completion(code)
        return {**lang, "completion": completion}


# -----------------------------------------------------------------------------
# Routes — translations
# -----------------------------------------------------------------------------


@router.post("/translate")
def translate(request: TranslationRequest) -> dict[str, Any]:
    """Resolve one translation key with variable interpolation and plural forms."""
    with _LOCK:
        bucket = _translations.get(request.language, {})
        entry = bucket.get(request.key)
        if entry is None:
            translation: str = request.key
        else:
            template = entry["value"]
            translation = _interpolate(template, request.variables)
            if request.count is not None and entry.get("plural_forms"):
                key = "one" if request.count == 1 else "other"
                form = entry["plural_forms"].get(key)
                if form:
                    translation = _interpolate(form, request.variables)
    return {
        "key": request.key,
        "language": request.language,
        "translation": translation,
    }


@router.post("/translate/batch")
def translate_batch(request: TranslationBatchRequest) -> dict[str, Any]:
    """Resolve a batch of translation keys for one locale, echoing unknown keys."""
    translations: dict[str, str] = {}
    with _LOCK:
        bucket = _translations.get(request.language, {})
        for key in request.keys:
            entry = bucket.get(key)
            translations[key] = entry["value"] if entry else key
    return {
        "language": request.language,
        "translations": translations,
        "count": len(translations),
    }


@router.get("/translations/{language}")
def get_translations(language: str, namespace: str | None = Query(None)) -> dict[str, Any]:
    """List stored translations for ``language``, optionally filtered by ``namespace``."""
    with _LOCK:
        bucket = _translations.get(language, {})
        if namespace:
            filtered = {k: v["value"] for k, v in bucket.items() if v.get("context") == namespace}
        else:
            filtered = {k: v["value"] for k, v in bucket.items()}
        completion = _language_completion(language)
    return {
        "language": language,
        "namespace": namespace,
        "translations": filtered,
        "count": len(filtered),
        "completion": completion,
    }


@router.post("/translations")
def add_translation(
    request: AddTranslationRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Store a translation string for a supported catalogue language."""
    with _LOCK:
        if request.language not in _languages:
            raise HTTPException(400, "Unsupported language")
        entry = {
            "id": f"tr_{uuid.uuid4().hex[:12]}",
            "key": request.key,
            "language": request.language,
            "value": request.value,
            "context": request.context,
            "plural_forms": request.plural_forms,
            "translator": request.translator,
            "created": _now_iso(),
        }
        checked(entry)
        _translations.setdefault(request.language, {})[request.key] = entry
        _translation_writers[request.language, request.key] = user_id
    return {
        "id": entry["id"],
        "key": entry["key"],
        "language": entry["language"],
        "value": entry["value"],
        "message": "Translation added successfully",
    }


@router.get("/namespaces")
def get_namespaces() -> dict[str, Any]:
    """Return the seeded translation namespaces."""
    with _LOCK:
        namespaces = [dict(ns) for ns in _namespaces]
    return {"namespaces": namespaces, "total": len(namespaces)}


@router.get("/completion")
def get_completion_stats() -> dict[str, Any]:
    """Return per-language translation completion statistics sorted descending."""
    with _LOCK:
        stats = [_language_completion(code) for code in _languages]
    stats.sort(key=lambda x: float(x["completion_percent"]), reverse=True)
    fully = sum(1 for s in stats if float(s["completion_percent"]) >= 100)
    return {
        "languages": stats,
        "total_languages": len(stats),
        "fully_translated": fully,
    }


# -----------------------------------------------------------------------------
# Routes — accessibility profiles
# -----------------------------------------------------------------------------


@router.post("/accessibility/profiles")
def create_accessibility_profile(
    request: AccessibilityProfileRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create an owner-scoped accessibility profile for the authenticated caller."""
    contrast = _parse_contrast_mode(request.contrast_mode)
    color_blind = _parse_color_blind_mode(request.color_blind_mode)
    profile_id = f"prof_{uuid.uuid4().hex[:12]}"
    profile: dict[str, Any] = {
        "id": profile_id,
        "user_id": user_id,
        "name": request.name,
        "features": dict(request.features or {}),
        "contrast_mode": contrast.value,
        "color_blind_mode": color_blind.value,
        "font_size_scale": request.font_size_scale,
        "reduced_motion": request.reduced_motion,
        "screen_reader_optimized": request.screen_reader_optimized,
        "keyboard_only": request.keyboard_only,
        "focus_highlight_color": request.focus_highlight_color,
        "custom_css": request.custom_css,
        "created": _now_iso(),
        "last_updated": _now_iso(),
    }
    with _LOCK:
        _profiles[profile_id] = checked(profile)
    return {
        "id": profile_id,
        "user_id": profile["user_id"],
        "name": profile["name"],
        "message": "Accessibility profile created",
    }


@router.get("/accessibility/profiles/{profile_id}")
def get_accessibility_profile(
    profile_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one accessibility profile owned by the caller, or HTTP 404."""
    with _LOCK:
        profile = _owned_profile(profile_id, user_id)
        return _serialise_profile(profile)


def _apply_profile_updates(
    profile: dict[str, Any], request: AccessibilityProfileUpdateRequest
) -> None:
    """Apply non-None fields from the update request to the profile dict."""
    if request.name is not None:
        profile["name"] = request.name
    if request.features is not None:
        profile["features"] = dict(request.features)
    if request.contrast_mode is not None:
        profile["contrast_mode"] = _parse_contrast_mode(request.contrast_mode).value
    if request.color_blind_mode is not None:
        profile["color_blind_mode"] = _parse_color_blind_mode(request.color_blind_mode).value
    if request.font_size_scale is not None:
        profile["font_size_scale"] = request.font_size_scale
    if request.reduced_motion is not None:
        profile["reduced_motion"] = request.reduced_motion
    if request.screen_reader_optimized is not None:
        profile["screen_reader_optimized"] = request.screen_reader_optimized
    if request.keyboard_only is not None:
        profile["keyboard_only"] = request.keyboard_only
    if request.focus_highlight_color is not None:
        profile["focus_highlight_color"] = request.focus_highlight_color
    if request.custom_css is not None:
        profile["custom_css"] = request.custom_css


@router.patch("/accessibility/profiles/{profile_id}")
def update_accessibility_profile(
    profile_id: str,
    request: AccessibilityProfileUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update selected fields of an accessibility profile owned by the caller."""
    with _LOCK:
        profile = dict(_owned_profile(profile_id, user_id))
        _apply_profile_updates(profile, request)
        profile["last_updated"] = _now_iso()
        _profiles[profile_id] = checked(profile)
    return {"id": profile["id"], "message": "Profile updated successfully"}


@router.get("/accessibility/profiles/{profile_id}/css")
def get_accessibility_css(
    profile_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Render nominal CSS rules derived from a caller-owned accessibility profile."""
    with _LOCK:
        profile = _owned_profile(profile_id, user_id)
        rules = [
            f"html {{ font-size: {profile['font_size_scale'] * 100}%; }}",
            f":focus {{ outline-color: {profile['focus_highlight_color']}; }}",
        ]
        if profile["reduced_motion"]:
            rules.append("* { animation: none !important; }")
        if profile["custom_css"]:
            rules.append(profile["custom_css"])
    return {"profile_id": profile_id, "css": "\n".join(rules)}


@router.get("/accessibility/features")
def get_accessibility_features() -> dict[str, Any]:
    """List all named accessibility feature identifiers."""
    features = [
        {"id": f.value, "name": f.name.replace("_", " ").title()} for f in AccessibilityFeature
    ]
    return {"features": features, "total": len(features)}


@router.get("/accessibility/contrast-modes")
def get_contrast_modes() -> dict[str, Any]:
    """List all supported display contrast mode presets."""
    modes = [{"id": m.value, "name": m.name.replace("_", " ").title()} for m in ContrastMode]
    return {"modes": modes}


# Contract-locked American URL: /accessibility/color-blind-modes mirrors
# the standalone wire path. Do not rename to /colour-blind-modes.
@router.get("/accessibility/color-blind-modes")
def get_color_blind_modes() -> dict[str, Any]:
    """List colour-vision deficiency modes with human-readable descriptions."""
    modes = [
        {
            "id": m.value,
            "name": m.name.replace("_", " ").title(),
            "description": _COLOR_BLIND_DESCRIPTIONS.get(m.value, ""),
        }
        for m in ColorBlindMode
    ]
    return {"modes": modes}


# -----------------------------------------------------------------------------
# Routes — WCAG audit
# -----------------------------------------------------------------------------


@router.post("/accessibility/wcag/audit")
def run_wcag_audit(request: WCAGAuditRequest) -> dict[str, Any]:
    """Refuse an accessibility audit; nothing here fetches or inspects a page.

    The answer used to be a score derived from the characters of the URL, with a count of
    failures and warnings scaled from that number, a list of issues all labelled rule
    1.1.1, and two fixed recommendations. No page was ever loaded. An accessibility audit
    means rendering the page and checking it against the success criteria, which needs a
    browser and the page itself.
    """
    _parse_wcag_level(request.level)
    raise HTTPException(
        501,
        "No accessibility audit is performed: nothing here fetches or renders the page, so "
        "no success criterion is checked. A score would be a number about a page nobody "
        "looked at.",
    )


@router.get("/accessibility/wcag/audits/{audit_id}")
def get_wcag_audit(audit_id: str) -> dict[str, Any]:
    """Answer that the audit is not found, because no audit is ever produced.

    The path stays for the clients that call it; :func:`run_wcag_audit` explains why there
    is nothing to read.
    """
    del audit_id
    raise HTTPException(404, "Audit not found")


@router.get("/accessibility/wcag/criteria")
def get_wcag_criteria(level: str = Query("AA")) -> dict[str, Any]:
    """Return the reference WCAG success criteria up to conformance ``level``."""
    parsed = _parse_wcag_level(level)
    criteria = _wcag_checks_for(parsed)
    return {"level": level, "criteria": criteria, "total": len(criteria)}


# -----------------------------------------------------------------------------
# Routes — ARIA configuration
# -----------------------------------------------------------------------------


def _build_aria_attrs(config: dict[str, Any]) -> dict[str, str]:
    attrs: dict[str, str] = {"role": config["role"]}
    direct_keys = (
        "label",
        "labelledby",
        "describedby",
        "live",
        "relevant",
        "haspopup",
        "controls",
        "owns",
    )
    for key in direct_keys:
        value = config.get(key)
        if value is not None:
            attrs[f"aria-{key}"] = str(value)
    if config.get("expanded") is not None:
        attrs["aria-expanded"] = "true" if config["expanded"] else "false"
    if config.get("atomic"):
        attrs["aria-atomic"] = "true"
    if config.get("hidden"):
        attrs["aria-hidden"] = "true"
    return attrs


@router.post("/accessibility/aria")
def set_aria_config(
    request: ARIAConfigRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Store an in-memory ARIA attribute configuration for ``element_id``."""
    config = request.model_dump()
    with _LOCK:
        _aria_configs[request.element_id] = checked(config)
        _aria_writers[request.element_id] = user_id
    return {
        "element_id": request.element_id,
        "role": request.role,
        "message": "ARIA configuration set",
    }


@router.get("/accessibility/aria/{element_id}")
def get_aria_config(element_id: str) -> dict[str, Any]:
    """Return stored ARIA config and HTML attributes for ``element_id``, or HTTP 404."""
    with _LOCK:
        config = _aria_configs.get(element_id)
        if config is None:
            raise HTTPException(404, "ARIA config not found")
        attrs = _build_aria_attrs(config)
    return {
        "element_id": element_id,
        "config": {
            "role": config["role"],
            "label": config.get("label"),
            "labelledby": config.get("labelledby"),
            "describedby": config.get("describedby"),
            "live": config.get("live"),
            "atomic": config.get("atomic"),
            "relevant": config.get("relevant"),
            "expanded": config.get("expanded"),
            "haspopup": config.get("haspopup"),
            "controls": config.get("controls"),
            "owns": config.get("owns"),
            "hidden": config.get("hidden"),
        },
        "html_attributes": attrs,
    }


# -----------------------------------------------------------------------------
# Routes — keyboard shortcuts
# -----------------------------------------------------------------------------


@router.get("/accessibility/shortcuts")
def get_keyboard_shortcuts(category: str | None = Query(None)) -> dict[str, Any]:
    """Return configured keyboard shortcuts, optionally filtered by ``category``."""
    with _LOCK:
        items = list(_shortcuts.values())
    if category:
        items = [s for s in items if s["category"] == category]
    serialised = [_serialise_shortcut(s) for s in items]
    by_category: dict[str, list[dict[str, Any]]] = {}
    for s in serialised:
        by_category.setdefault(s["category"], []).append(s)
    return {
        "shortcuts": serialised,
        "by_category": by_category,
        "total": len(serialised),
    }


@router.patch("/accessibility/shortcuts/{shortcut_id}")
def update_keyboard_shortcut(
    shortcut_id: str,
    request: KeyboardShortcutUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update key binding, modifiers or enabled state of a customisable shortcut."""
    with _LOCK:
        shortcut = _shortcuts.get(shortcut_id)
        if shortcut is None or not shortcut["customizable"]:
            raise HTTPException(404, "Shortcut not found or not customizable")
        changes = request.model_dump(exclude_none=True)
        shortcut = checked({**shortcut, **changes})
        _shortcuts[shortcut_id] = shortcut
        for field in changes:
            _shortcut_writers[shortcut_id, field] = user_id
    return {
        "id": shortcut["id"],
        "key": shortcut["key"],
        "modifiers": shortcut["modifiers"],
        "enabled": shortcut["enabled"],
        "message": "Shortcut updated",
    }


# -----------------------------------------------------------------------------
# Routes — user preferences
# -----------------------------------------------------------------------------


@router.post("/preferences")
def set_user_preferences(
    request: UserPreferencesRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Save locale and formatting preferences for the authenticated caller."""
    with _LOCK:
        if request.language not in _languages:
            raise HTTPException(400, "Unsupported language")
        prefs = {
            "user_id": user_id,
            "language": request.language,
            "timezone": request.timezone,
            "date_format": request.date_format,
            "time_format": request.time_format,
            "first_day_of_week": request.first_day_of_week,
            "accessibility_profile_id": request.accessibility_profile_id,
            "created": _now_iso(),
            "last_updated": _now_iso(),
        }
        _user_prefs[user_id] = checked(prefs)
    return {
        "user_id": prefs["user_id"],
        "language": prefs["language"],
        "timezone": prefs["timezone"],
        "message": "Preferences saved",
    }


@router.get("/preferences/{path_user_id}")
def get_user_preferences(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the authenticated caller's locale preferences (ignoring ``path_user_id``)."""
    # User preferences are private; serve the token user's own.
    del path_user_id
    with _LOCK:
        prefs = _user_prefs.get(user_id)
        if prefs is None:
            raise HTTPException(404, "User preferences not found")
        lang_config = _languages.get(prefs["language"])
    return {
        "user_id": prefs["user_id"],
        "language": prefs["language"],
        "language_name": lang_config["name"] if lang_config else prefs["language"],
        "language_native_name": lang_config["native_name"] if lang_config else prefs["language"],
        "text_direction": lang_config["direction"] if lang_config else "ltr",
        "timezone": prefs["timezone"],
        "date_format": prefs["date_format"],
        "time_format": prefs["time_format"],
        "first_day_of_week": prefs["first_day_of_week"],
        "accessibility_profile_id": prefs["accessibility_profile_id"],
        "created": prefs["created"],
        "last_updated": prefs["last_updated"],
    }


# -----------------------------------------------------------------------------
# Routes — utility (detect / format)
# -----------------------------------------------------------------------------


_UNICODE_BLOCKS: list[tuple[str, str, str, float, str]] = [
    # (low, high, code, confidence, name)
    ("\u0600", "\u06ff", "ar", 0.8, "Arabic"),
    ("\u0590", "\u05ff", "he", 0.8, "Hebrew"),
    ("\u0400", "\u04ff", "ru", 0.7, "Russian"),
    ("\uac00", "\ud7af", "ko", 0.9, "Korean"),
    ("\u0e00", "\u0e7f", "th", 0.9, "Thai"),
    ("\u0900", "\u097f", "hi", 0.8, "Hindi"),
]


@router.get("/detect-language")
def detect_language(text: str = Query(..., min_length=1)) -> dict[str, Any]:
    """Guess a language code from Unicode script blocks present in ``text``."""
    for low, high, code, confidence, name in _UNICODE_BLOCKS:
        if any(low <= c <= high for c in text):
            return {"detected": code, "confidence": confidence, "name": name}
    if any("\u4e00" <= c <= "\u9fff" for c in text):
        if any("\u3040" <= c <= "\u309f" or "\u30a0" <= c <= "\u30ff" for c in text):
            return {"detected": "ja", "confidence": 0.7, "name": "Japanese"}
        return {"detected": "zh-CN", "confidence": 0.6, "name": "Chinese"}
    return {"detected": "en", "confidence": 0.5, "name": "English"}


@router.get("/format/date")
def format_date(
    date: str = Query(..., min_length=1),
    language: str = Query("en"),
) -> dict[str, Any]:
    """Format an ISO-8601 date string according to ``language``'s catalogue pattern."""
    with _LOCK:
        lang_config = _languages.get(language)
    if lang_config is None:
        raise HTTPException(400, "Unsupported language")
    try:
        parsed = datetime.fromisoformat(date.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, "Invalid date format") from exc
    format_str = lang_config["date_format"]
    py_format = format_str.replace("YYYY", "%Y").replace("MM", "%m").replace("DD", "%d")
    formatted = parsed.strftime(py_format)
    return {
        "original": date,
        "formatted": formatted,
        "language": language,
        "format": format_str,
    }


def _separators_for_pattern(pattern: str) -> tuple[str, str]:
    if "," in pattern and "." in pattern:
        if pattern.index(",") < pattern.index("."):
            return ",", "."
        return ".", ","
    if " " in pattern:
        return " ", ","
    return ",", "."


@router.get("/format/number")
def format_number(
    number: float = Query(...),
    language: str = Query("en"),
    currency: bool = Query(False),
) -> dict[str, Any]:
    """Format a finite number using ``language``'s grouping and decimal separators."""
    # A plain float query accepts inf/nan; int(inf) raises OverflowError and
    # int(nan) raises ValueError, so reject a non-finite value as a 400 rather
    # than letting it surface as an unhandled 500.
    if not math.isfinite(number):
        raise HTTPException(400, "number must be a finite value")
    with _LOCK:
        lang_config = _languages.get(language)
    if lang_config is None:
        raise HTTPException(400, "Unsupported language")
    thousands_sep, decimal_sep = _separators_for_pattern(lang_config["number_format"])
    if number.is_integer():
        formatted = f"{int(number):,}".replace(",", thousands_sep)
    else:
        raw_int, dec_str = f"{abs(number):,.2f}".split(".")
        sign = "-" if number < 0 and (raw_int != "0" or dec_str != "00") else ""
        int_str = raw_int.replace(",", thousands_sep)
        formatted = f"{sign}{int_str}{decimal_sep}{dec_str}"
    if currency:
        formatted = f"{lang_config['currency_symbol']}{formatted}"
    return {
        "original": number,
        "formatted": formatted,
        "language": language,
        "currency_symbol": lang_config["currency_symbol"] if currency else None,
    }


def erase_user_data(user_id: str) -> int:
    """Erase private records and shared fields last written by this account."""
    removed = 0
    with _LOCK:
        if _user_prefs.pop(user_id, None) is not None:
            removed += 1
        for pid in _profiles.keys_for(user_id):
            del _profiles[pid]
            removed += 1
        for target in _translation_writers.keys_for(user_id):
            _remove_translation(target, _translation_writers.pop(target))
            removed += 1
        for element_id in _aria_writers.keys_for(user_id):
            del _aria_writers[element_id]
            del _aria_configs[element_id]
            removed += 1
        for seed in _SEED_SHORTCUTS:
            shortcut_id = seed["id"]
            for field in ("key", "modifiers", "enabled"):
                if _shortcut_writers.get((shortcut_id, field)) == user_id:
                    del _shortcut_writers[shortcut_id, field]
                    _shortcuts[shortcut_id][field] = seed[field]
                    removed += 1
    return removed
