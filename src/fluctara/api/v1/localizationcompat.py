# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Localization Compatibility (Phase 30)
"""Standalone-compatible Phase 30 localization and accessibility routes."""

from __future__ import annotations

import re
from threading import RLock
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/localization", tags=["localization"])

_LANGUAGES = {
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "sk": "Slovenčina",
    "cs": "Čeština",
    "ja": "日本語",
    "zh": "中文",
}

_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "session.start": "Start session",
        "session.stop": "Stop session",
        "wellness.title": "Wellness",
        "audio.binaural": "Binaural beat",
    },
    "de": {
        "session.start": "Sitzung starten",
        "session.stop": "Sitzung beenden",
        "wellness.title": "Wellness",
        "audio.binaural": "Binaurale Schwebung",
    },
    "sk": {
        "session.start": "Spustiť reláciu",
        "session.stop": "Ukončiť reláciu",
        "wellness.title": "Wellness",
        "audio.binaural": "Binaurálny tón",
    },
}

_CULTURAL = {
    "EU": {
        "region": "EU",
        "language": "en",
        "date_format": "DD/MM/YYYY",
        "time_format": "24h",
        "first_day_of_week": "monday",
        "currency": "EUR",
    },
    "US": {
        "region": "US",
        "language": "en",
        "date_format": "MM/DD/YYYY",
        "time_format": "12h",
        "first_day_of_week": "sunday",
        "currency": "USD",
    },
    "CH": {
        "region": "CH",
        "language": "de",
        "date_format": "DD.MM.YYYY",
        "time_format": "24h",
        "first_day_of_week": "monday",
        "currency": "CHF",
    },
}

_VOICE_GUIDANCE = {
    "en": {
        "session_starting": "Starting your session now",
        "session_complete": "Session complete. Take a moment to notice how you feel.",
        "navigate_dashboard": "Opening dashboard",
    },
    "de": {
        "session_starting": "Sitzung beginnt jetzt",
        "session_complete": "Sitzung beendet. Spüren Sie einen Moment in sich hinein.",
        "navigate_dashboard": "Dashboard wird geöffnet",
    },
}

_ARIA_LABELS = {
    "play_button": "Start session",
    "stop_button": "Stop session",
    "volume_slider": "Volume control, value {value}",
    "session_timer": "Session time: {minutes} minutes {seconds} seconds",
}

_PROFILES_LOCK = RLock()
_PROFILES: dict[str, dict[str, Any]] = {}


class TranslationRequest(BaseModel):
    key: str
    language: str = Field("en")
    fallback: str | None = None
    params: dict[str, Any] | None = None


class TranslationBatchRequest(BaseModel):
    keys: list[str]
    language: str = Field("en")


_ACCESSIBILITY_MODE_PATTERN = "^(standard|low_vision|high_contrast|screen_reader|dyslexia)$"


class AccessibilityProfileRequest(BaseModel):
    mode: str = Field("standard", pattern=_ACCESSIBILITY_MODE_PATTERN)
    preferences: dict[str, Any] = Field(default_factory=dict)


class NarrationRequest(BaseModel):
    text: str
    language: str = Field("en")
    voice: str = Field("default")


_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _format_string(template: str, params: dict[str, Any] | None) -> str:
    if not params:
        return template
    keys = _PLACEHOLDER.findall(template)
    if any(key not in params for key in keys):
        return template
    return _PLACEHOLDER.sub(lambda match: str(params[match.group(1)]), template)


@router.get("/status")
def localization_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the catalogue's size and whether the caller has an accessibility profile.

    ``profiles_active`` used to count every account's profile.
    """
    with _PROFILES_LOCK:
        has_profile = user_id in _PROFILES
    return {
        "available": True,
        "name": "Localization & Accessibility",
        "languages": len(_LANGUAGES),
        "regions": len(_CULTURAL),
        "profile_set": has_profile,
    }


@router.get("/languages")
def list_languages() -> dict[str, Any]:
    return {"languages": [{"code": code, "name": name} for code, name in _LANGUAGES.items()]}


@router.post("/translate")
def get_translation(request: TranslationRequest) -> dict[str, Any]:
    lang_table = _TRANSLATIONS.get(request.language, _TRANSLATIONS["en"])
    raw = lang_table.get(request.key, request.fallback or request.key)
    return {
        "key": request.key,
        "language": request.language,
        "translation": _format_string(raw, request.params),
    }


@router.post("/translate/batch")
def get_translations_batch(request: TranslationBatchRequest) -> dict[str, Any]:
    lang_table = _TRANSLATIONS.get(request.language, _TRANSLATIONS["en"])
    return {
        "language": request.language,
        "translations": {k: lang_table.get(k, k) for k in request.keys},
    }


@router.get("/translate/coverage/{language}")
def get_translation_coverage(language: str) -> dict[str, Any]:
    if language not in _LANGUAGES:
        raise HTTPException(404, "Language not supported")
    en_keys = set(_TRANSLATIONS["en"].keys())
    lang_keys = set(_TRANSLATIONS.get(language, {}).keys())
    covered = len(en_keys & lang_keys)
    total = len(en_keys)
    return {
        "language": language,
        "total_keys": total,
        "covered": covered,
        "coverage_percent": round(100.0 * covered / total, 1) if total else 0.0,
    }


@router.get("/cultural/{region}")
def get_cultural_adaptation(region: str) -> dict[str, Any]:
    adaptation = _CULTURAL.get(region.upper())
    if not adaptation:
        raise HTTPException(404, "Region not supported")
    return adaptation


@router.post("/accessibility/profile")
def create_accessibility_profile(
    request: AccessibilityProfileRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _PROFILES_LOCK:
        profile = {
            "profile_id": f"prof_{user_id}",
            "user_id": user_id,
            "mode": request.mode,
            "preferences": request.preferences,
        }
        _PROFILES[user_id] = profile
    return profile


@router.get("/accessibility/profile/{path_user_id}")
def get_accessibility_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The accessibility profile is private; serve the token user's own.
    del path_user_id
    with _PROFILES_LOCK:
        profile = _PROFILES.get(user_id)
    if not profile:
        raise HTTPException(404, "Profile not found")
    return {
        **profile,
        "color_scheme": "high_contrast" if profile["mode"] == "high_contrast" else "default",
        "shortcuts": {"play_pause": "Space", "stop": "Escape"},
    }


@router.put("/accessibility/profile/{path_user_id}")
def update_accessibility_profile(
    path_user_id: str,
    updates: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    del path_user_id
    with _PROFILES_LOCK:
        profile = _PROFILES.get(user_id)
        if not profile:
            raise HTTPException(404, "Profile not found")
        if "mode" in updates:
            profile["mode"] = updates["mode"]
        if "preferences" in updates:
            profile["preferences"].update(updates["preferences"])
    return {"success": True, "mode": profile["mode"]}


@router.get("/accessibility/aria/{element}")
def get_aria_label(
    element: str,
    value: str | None = Query(None),
    minutes: int | None = Query(None),
    seconds: int | None = Query(None),
) -> dict[str, Any]:
    template = _ARIA_LABELS.get(element)
    if not template:
        raise HTTPException(404, "ARIA element not found")
    params: dict[str, Any] = {}
    if value is not None:
        params["value"] = value
    if minutes is not None:
        params["minutes"] = minutes
    if seconds is not None:
        params["seconds"] = seconds
    return {"element": element, "label": _format_string(template, params)}


@router.get("/voice-guidance/{language}/{key}")
def get_voice_guidance(language: str, key: str) -> dict[str, Any]:
    guidance = _VOICE_GUIDANCE.get(language, _VOICE_GUIDANCE["en"]).get(key)
    if not guidance:
        raise HTTPException(404, "Guidance not found")
    return {"language": language, "key": key, "text": guidance}


@router.post("/voice-guidance/narration")
def generate_narration(request: NarrationRequest) -> dict[str, Any]:
    return {
        "text": request.text,
        "language": request.language,
        "voice": request.voice,
        "duration_estimate_seconds": len(request.text) * 0.06,
        "status": "queued",
    }


@router.post("/user-locale")
def set_user_locale(
    locale: str = Body(...),
    region: str | None = Body(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if locale not in _LANGUAGES:
        raise HTTPException(400, "Locale not supported")
    return {
        "user_id": user_id,
        "locale": locale,
        "region": region or "EU",
        "applied": True,
    }
