# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — I18n
"""REST endpoints for i18n & accessibility (translations, profiles, WCAG, contrast)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.i18n.suite import AccessibilityProfile, I18nAccessibilitySuite

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])

_inmem: I18nAccessibilitySuite | None = None


def _get_inmem() -> I18nAccessibilitySuite:
    global _inmem
    if _inmem is None:
        _inmem = I18nAccessibilitySuite()
    return _inmem


class TranslationRequest(BaseModel):
    key: str
    locale: str
    value: str
    context: str = ""


class BatchTranslationRequest(BaseModel):
    keys: list[str]
    locale: str
    fallback: str = "en"


class ProfileRequest(BaseModel):
    settings: dict[str, Any]


class AuditRequest(BaseModel):
    target_level: str = "AA"
    components: list[str] | None = None


class ContrastRequest(BaseModel):
    foreground: str
    background: str


@router.get("/languages")
def list_languages() -> Any:
    return {"languages": _get_inmem().list_languages()}


@router.get("/languages/{code}")
def get_language(code: str) -> Any:
    lang = _get_inmem().get_language(code)
    if not lang:
        raise HTTPException(404, "Language not found")
    return lang


@router.post("/translations")
def set_translation(req: TranslationRequest) -> Any:
    return asdict(_get_inmem().set_translation(req.key, req.locale, req.value, req.context))


# Static segment BEFORE the dynamic {key} route — registered later, this
# handler was unreachable (".../coverage" matched {key}="coverage"); same
# static-before-dynamic ordering the compat module uses for /languages/rtl.
@router.get("/translations/{locale}/coverage")
def translation_coverage(locale: str) -> Any:
    return _get_inmem().get_translation_coverage(locale)


@router.get("/translations/{locale}/{key}")
def get_translation(locale: str, key: str, fallback: str = "en") -> Any:
    return _get_inmem().get_translation(key, locale, fallback)


@router.post("/translations/batch")
def batch_get(req: BatchTranslationRequest) -> Any:
    return {"translations": _get_inmem().batch_get_translations(req.keys, req.locale, req.fallback)}


@router.get("/translations/{locale}")
def list_translations(locale: str) -> Any:
    return {"translations": _get_inmem().list_translations(locale)}


@router.post("/profiles")
def set_profile(req: ProfileRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    return asdict(_get_inmem().set_profile(user_id, req.settings))


@router.get("/profiles")
def get_profile(user_id: str = Depends(get_current_user_id)) -> Any:
    p = _get_inmem().get_profile(user_id)
    if not p:
        # The caller's own preferences, simply not set yet — return the default
        # accessibility profile rather than a 404 so clients need not treat an
        # unset profile as an error.
        return asdict(AccessibilityProfile(profile_id="", user_id=user_id))
    return p


@router.post("/audit")
def run_audit(req: AuditRequest) -> Any:
    return asdict(_get_inmem().run_audit(req.target_level, req.components))


@router.get("/audits")
def list_audits(limit: int = 20) -> Any:
    return {"audits": _get_inmem().list_audits(limit)}


@router.get("/aria")
def aria_config() -> Any:
    return _get_inmem().get_aria_config()


@router.get("/color-blind-modes")
def color_blind_modes() -> Any:
    return {"modes": _get_inmem().get_color_blind_modes()}


@router.get("/contrast-modes")
def contrast_modes() -> Any:
    return {"modes": _get_inmem().get_contrast_modes()}


@router.post("/contrast-check")
def check_contrast(req: ContrastRequest) -> Any:
    return _get_inmem().compute_contrast_ratio(req.foreground, req.background)
