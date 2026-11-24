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

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.i18n.suite import (
    AccessibilityProfile,
    I18nAccessibilitySuite,
    I18nValidationError,
)

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])
_T = TypeVar("_T")


def _suite(db: Session = Depends(get_db)) -> I18nAccessibilitySuite:
    """Request-scoped ORM-backed i18n & accessibility suite."""
    return I18nAccessibilitySuite(db=db)


def _guard(call: Callable[[], _T]) -> _T:
    """Run a suite call and translate authorised domain refusals into HTTP 400."""
    try:
        return call()
    except I18nValidationError as exc:
        raise HTTPException(400, exc.detail) from exc


class TranslationRequest(BaseModel):
    """Request payload for storing a translation entry."""

    key: str
    locale: str
    value: str
    context: str = ""


class BatchTranslationRequest(BaseModel):
    """Request payload for batch translation lookup in a single locale."""

    keys: list[str]
    locale: str
    fallback: str = "en"


class ProfileRequest(BaseModel):
    """Request payload for updating the caller's accessibility profile."""

    settings: dict[str, Any]


class AuditRequest(BaseModel):
    """Request payload for executing a WCAG conformance audit."""

    target_level: str = "AA"
    components: list[str] | None = None


class ContrastRequest(BaseModel):
    """Request payload for computing WCAG contrast between two hex colours."""

    foreground: str
    background: str


@router.get("/languages")
def list_languages(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Return the static catalogue of supported interface languages."""
    return {"languages": suite.list_languages()}


@router.get("/languages/{code}")
def get_language(code: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Return language metadata for a supported language ``code``."""
    lang = suite.get_language(code)
    if not lang:
        raise HTTPException(404, "Language not found")
    return lang


@router.post("/translations")
def set_translation(
    req: TranslationRequest, suite: I18nAccessibilitySuite = Depends(_suite)
) -> Any:
    """Create or overwrite a persisted translation entry."""
    return asdict(suite.set_translation(req.key, req.locale, req.value, req.context))


# Static segment BEFORE the dynamic {key} route — registered later, this
# handler was unreachable (".../coverage" matched {key}="coverage"); same
# static-before-dynamic ordering the compat module uses for /languages/rtl.
@router.get("/translations/{locale}/coverage")
def translation_coverage(locale: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Report translation coverage for ``locale`` relative to English keys."""
    return suite.get_translation_coverage(locale)


@router.get("/translations/{locale}/{key}")
def get_translation(
    locale: str, key: str, fallback: str = "en", suite: I18nAccessibilitySuite = Depends(_suite)
) -> Any:
    """Look up a single translation ``key`` in ``locale`` with optional fallback."""
    return suite.get_translation(key, locale, fallback)


@router.post("/translations/batch")
def batch_get(req: BatchTranslationRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Resolve a batch of translation keys for a single locale."""
    return {"translations": suite.batch_get_translations(req.keys, req.locale, req.fallback)}


@router.get("/translations/{locale}")
def list_translations(locale: str, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """List all stored translation entries for ``locale``."""
    return {"translations": suite.list_translations(locale)}


@router.post("/profiles")
def set_profile(
    req: ProfileRequest,
    user_id: str = Depends(get_current_user_id),
    suite: I18nAccessibilitySuite = Depends(_suite),
) -> Any:
    """Validate and merge accessibility preferences onto the caller's profile."""
    return asdict(_guard(lambda: suite.set_profile(user_id, req.settings)))


@router.get("/profiles")
def get_profile(
    user_id: str = Depends(get_current_user_id),
    suite: I18nAccessibilitySuite = Depends(_suite),
) -> Any:
    """Return the caller's persisted accessibility profile or default values if unset."""
    p = suite.get_profile(user_id)
    if not p:
        # The caller's own preferences, simply not set yet — return the default
        # accessibility profile rather than a 404 so clients need not treat an
        # unset profile as an error.
        return asdict(AccessibilityProfile(profile_id="", user_id=user_id))
    return p


@router.post("/audit")
def run_audit(req: AuditRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Execute and persist a deterministic WCAG conformance audit."""
    return asdict(_guard(lambda: suite.run_audit(req.target_level, req.components)))


@router.get("/audits")
def list_audits(
    limit: int = Query(20, ge=1, le=200),
    suite: I18nAccessibilitySuite = Depends(_suite),
) -> Any:
    """Return recent persisted WCAG audit entries up to ``limit``."""
    return {"audits": suite.list_audits(limit)}


@router.get("/aria")
def aria_config(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Return the default ARIA capability configuration descriptor."""
    return suite.get_aria_config()


@router.get("/color-blind-modes")
def color_blind_modes(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """List supported colour-vision simulation and compensation modes."""
    return {"modes": suite.get_color_blind_modes()}


@router.get("/contrast-modes")
def contrast_modes(suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """List supported visual contrast modes and minimum contrast ratios."""
    return {"modes": suite.get_contrast_modes()}


@router.post("/contrast-check")
def check_contrast(req: ContrastRequest, suite: I18nAccessibilitySuite = Depends(_suite)) -> Any:
    """Compute WCAG 2.1 contrast ratio and AA/AAA flags for foreground and background colours."""
    return suite.compute_contrast_ratio(req.foreground, req.background)
