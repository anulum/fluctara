# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — I18n
"""REST endpoints for i18n & accessibility (translations, profiles, WCAG, contrast).

Persistence
-----------
Translations, accessibility profiles and WCAG audit results are ORM-backed
(``GenericStore``, engine ``"i18n"``): every route resolves a request-scoped
``I18nAccessibilitySuite`` behind ``Depends(get_db)``, so this state survives
restarts. The former module-global in-memory suite is gone. The language,
ARIA, colour-blind and contrast catalogues are stateless reference data.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.i18n.suite import AccessibilityProfile, I18nAccessibilitySuite

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])


def _suite(db: Session = Depends(get_db)) -> I18nAccessibilitySuite:
    """Request-scoped ORM-backed i18n & accessibility suite."""
    return I18nAccessibilitySuite(db=db)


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
def list_languages(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"languages": suite.list_languages()}


@router.get("/languages/{code}")
def get_language(code: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    lang = suite.get_language(code)
    if not lang:
        raise HTTPException(404, "Language not found")
    return lang


@router.post("/translations")
def set_translation(
    req: TranslationRequest, suite: I18nAccessibilitySuite = Depends(_suite)
) -> Any:
    return asdict(suite.set_translation(req.key, req.locale, req.value, req.context))


# Static segment BEFORE the dynamic {key} route — registered later, this
# handler was unreachable (".../coverage" matched {key}="coverage"); same
# static-before-dynamic ordering the compat module uses for /languages/rtl.
@router.get("/translations/{locale}/coverage")
def translation_coverage(locale: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return suite.get_translation_coverage(locale)


@router.get("/translations/{locale}/{key}")
def get_translation(
    locale: str, key: str, fallback: str = "en", suite: I18nAccessibilitySuite = Depends(_suite)
) -> Any:
    return suite.get_translation(key, locale, fallback)


@router.post("/translations/batch")
def batch_get(req: BatchTranslationRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"translations": suite.batch_get_translations(req.keys, req.locale, req.fallback)}


@router.get("/translations/{locale}")
def list_translations(locale: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"translations": suite.list_translations(locale)}


@router.post("/profiles")
def set_profile(
    req: ProfileRequest,
    user_id: str = Depends(get_current_user_id),
    suite: I18nAccessibilitySuite = Depends(_suite),
) -> Any:
    return asdict(suite.set_profile(user_id, req.settings))


@router.get("/profiles")
def get_profile(
    user_id: str = Depends(get_current_user_id),
    suite: I18nAccessibilitySuite = Depends(_suite),
) -> Any:
    p = suite.get_profile(user_id)
    if not p:
        # The caller's own preferences, simply not set yet — return the default
        # accessibility profile rather than a 404 so clients need not treat an
        # unset profile as an error.
        return asdict(AccessibilityProfile(profile_id="", user_id=user_id))
    return p


@router.post("/audit")
def run_audit(req: AuditRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return asdict(suite.run_audit(req.target_level, req.components))


@router.get("/audits")
def list_audits(limit: int = 20, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"audits": suite.list_audits(limit)}


@router.get("/aria")
def aria_config(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return suite.get_aria_config()


@router.get("/color-blind-modes")
def color_blind_modes(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"modes": suite.get_color_blind_modes()}


@router.get("/contrast-modes")
def contrast_modes(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return {"modes": suite.get_contrast_modes()}


@router.post("/contrast-check")
def check_contrast(req: ContrastRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    return suite.compute_contrast_ratio(req.foreground, req.background)
