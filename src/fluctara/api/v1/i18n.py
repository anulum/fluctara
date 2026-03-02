# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for i18n & accessibility (translations, profiles, WCAG, contrast)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.i18n.engine import I18nEngine

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])

_engine: I18nEngine | None = None


def _lazy() -> I18nEngine:
    global _engine
    if _engine is None:
        _engine = I18nEngine()
    return _engine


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
    settings: dict


class AuditRequest(BaseModel):
    target_level: str = "AA"
    components: list[str] | None = None


class ContrastRequest(BaseModel):
    foreground: str
    background: str


@router.get("/languages")
def list_languages():
    return {"languages": _lazy().list_languages()}


@router.get("/languages/{code}")
def get_language(code: str):
    lang = _lazy().get_language(code)
    if not lang:
        raise HTTPException(404, "Language not found")
    return lang


@router.post("/translations")
def set_translation(req: TranslationRequest):
    return asdict(_lazy().set_translation(req.key, req.locale, req.value, req.context))


@router.get("/translations/{locale}/{key}")
def get_translation(locale: str, key: str, fallback: str = "en"):
    return _lazy().get_translation(key, locale, fallback)


@router.post("/translations/batch")
def batch_get(req: BatchTranslationRequest):
    return {"translations": _lazy().batch_get_translations(req.keys, req.locale, req.fallback)}


@router.get("/translations/{locale}")
def list_translations(locale: str):
    return {"translations": _lazy().list_translations(locale)}


@router.get("/translations/{locale}/coverage")
def translation_coverage(locale: str):
    return _lazy().get_translation_coverage(locale)


@router.post("/profiles/{user_id}")
def set_profile(user_id: str, req: ProfileRequest):
    return asdict(_lazy().set_profile(user_id, req.settings))


@router.get("/profiles/{user_id}")
def get_profile(user_id: str):
    p = _lazy().get_profile(user_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.post("/audit")
def run_audit(req: AuditRequest):
    return asdict(_lazy().run_audit(req.target_level, req.components))


@router.get("/audits")
def list_audits(limit: int = 20):
    return {"audits": _lazy().list_audits(limit)}


@router.get("/aria")
def aria_config():
    return _lazy().get_aria_config()


@router.get("/color-blind-modes")
def color_blind_modes():
    return {"modes": _lazy().get_color_blind_modes()}


@router.get("/contrast-modes")
def contrast_modes():
    return {"modes": _lazy().get_contrast_modes()}


@router.post("/contrast-check")
def check_contrast(req: ContrastRequest):
    return _lazy().compute_contrast_ratio(req.foreground, req.background)
