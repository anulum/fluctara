# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail API
"""Authenticated mail preference and consent API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.mail.preferences import (
    MailPreferenceService,
    MailPreferenceUpdate,
    OptionalMailPurpose,
)
from fluctara.mail.provider import get_mail_store
from fluctara.mail.unsubscribe import MailUnsubscribeLinkService
from fluctara.platform.models import User
from fluctara.platform.user_store_provider import get_user_store

router = APIRouter(prefix="/api/v1/mail", tags=["mail"])


class OptionalMailConsents(BaseModel):
    """Effective consent state for optional mail purposes."""

    digest: bool
    research: bool
    marketing: bool


class MailPreferencesResponse(BaseModel):
    """Mail preference state returned to an authenticated account."""

    user_id: str
    security_enabled: bool
    account_enabled: bool
    billing_enabled: bool
    product_notice_enabled: bool
    digest_enabled: bool
    research_enabled: bool
    marketing_enabled: bool
    preferred_locale: str
    updated_at: str | None
    consents: OptionalMailConsents


class MailPreferencesPatch(BaseModel):
    """Optional mail preferences that users are allowed to change."""

    model_config = ConfigDict(extra="forbid")

    digest_enabled: bool | None = None
    research_enabled: bool | None = None
    marketing_enabled: bool | None = None
    preferred_locale: str | None = Field(default=None, min_length=2, max_length=16)

    def to_update(self) -> MailPreferenceUpdate:
        """Convert the API request to the mail-domain update object."""
        return MailPreferenceUpdate(
            digest_enabled=self.digest_enabled,
            research_enabled=self.research_enabled,
            marketing_enabled=self.marketing_enabled,
            preferred_locale=self.preferred_locale,
        )


class MailUnsubscribeRequest(BaseModel):
    """Optional mail purpose the authenticated user wants to unsubscribe from."""

    model_config = ConfigDict(extra="forbid")

    purpose: OptionalMailPurpose


class MailUnsubscribeResponse(BaseModel):
    """Result of an authenticated optional-mail unsubscribe request."""

    unsubscribed: bool
    purpose: OptionalMailPurpose
    preferences: MailPreferencesResponse


class MailUnsubscribeConfirmRequest(BaseModel):
    """Public unsubscribe token submitted from an email footer link."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=32, max_length=512)


class PublicMailUnsubscribeResponse(BaseModel):
    """Public unsubscribe confirmation response without recipient PII."""

    unsubscribed: bool
    purpose: OptionalMailPurpose


def _mail_preference_service() -> MailPreferenceService:
    """Build the process-wide mail preference service from provider stores."""
    return MailPreferenceService(get_mail_store())


def _mail_unsubscribe_link_service() -> MailUnsubscribeLinkService:
    """Build the public unsubscribe-link service from provider stores."""
    return MailUnsubscribeLinkService(get_mail_store())


def _current_user(user_id: str) -> User:
    """Return the authenticated account row or raise an HTTP 404."""
    user = get_user_store().get_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.get(
    "/preferences",
    response_model=MailPreferencesResponse,
    summary="Get mail preferences",
)
def get_mail_preferences(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return required-mail flags and optional-mail consent state."""
    user = _current_user(user_id)
    return _mail_preference_service().get_preferences(user_id=user.id, email=user.email)


@router.patch(
    "/preferences",
    response_model=MailPreferencesResponse,
    summary="Update optional mail preferences",
)
def update_mail_preferences(
    request: MailPreferencesPatch,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Persist optional-mail preferences for the authenticated account.

    Required account, security, billing, and product-notice mail stays enabled
    and is intentionally absent from the request model.
    """
    user = _current_user(user_id)
    return _mail_preference_service().update_preferences(
        user_id=user.id,
        email=user.email,
        update=request.to_update(),
    )


@router.get(
    "/unsubscribe/confirm",
    response_model=PublicMailUnsubscribeResponse,
    summary="Confirm public optional-mail unsubscribe link",
)
def confirm_mail_unsubscribe_link(
    token: str = Query(min_length=32, max_length=512),
) -> Any:
    """Consume a public one-click optional-mail unsubscribe token."""
    return _confirm_public_unsubscribe_token(token)


@router.post(
    "/unsubscribe/confirm",
    response_model=PublicMailUnsubscribeResponse,
    summary="Confirm public optional-mail unsubscribe token",
)
def confirm_mail_unsubscribe_token(request: MailUnsubscribeConfirmRequest) -> Any:
    """Consume a public optional-mail unsubscribe token from a JSON body."""
    return _confirm_public_unsubscribe_token(request.token)


@router.post(
    "/unsubscribe",
    response_model=MailUnsubscribeResponse,
    summary="Unsubscribe from optional mail",
)
def unsubscribe_mail_purpose(
    request: MailUnsubscribeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Withdraw optional-mail consent and suppress the selected purpose."""
    user = _current_user(user_id)
    preferences = _mail_preference_service().unsubscribe(
        user_id=user.id,
        email=user.email,
        purpose=request.purpose,
        source="authenticated_unsubscribe",
    )
    return {
        "unsubscribed": True,
        "purpose": request.purpose,
        "preferences": preferences,
    }


def _confirm_public_unsubscribe_token(token: str) -> dict[str, object]:
    result = _mail_unsubscribe_link_service().consume_token(token)
    if result is None:
        raise HTTPException(status_code=400, detail="Invalid or expired unsubscribe link")
    return {"unsubscribed": True, "purpose": result.purpose}
