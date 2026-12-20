# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Policy
"""Policy checks for compliant queued mail."""

from __future__ import annotations

from collections.abc import Mapping

from fluctara.mail.models import (
    OPTIONAL_MESSAGE_CLASSES,
    REQUIRED_MESSAGE_CLASSES,
    MailQueueRequest,
)


class MailPolicyViolation(ValueError):
    """Raised when a mail request violates delivery policy."""


class MailPolicy:
    """Validate mail requests before they can be persisted for delivery."""

    def validate(
        self,
        *,
        request: MailQueueRequest,
        identity: Mapping[str, object] | None,
        template: Mapping[str, object] | None,
        consent_granted: bool,
        suppressed: bool,
    ) -> None:
        """Validate class, identity, template, consent, and suppression rules.

        Parameters
        ----------
        request : MailQueueRequest
            Queue request supplied by the domain service.
        identity : Mapping[str, object] | None
            Sender identity row selected by ``request.sender_role``.
        template : Mapping[str, object] | None
            Template row selected by ``request.template_key`` and locale.
        consent_granted : bool
            Whether the recipient has active consent for the message class.
        suppressed : bool
            Whether the recipient is suppressed for this optional purpose.

        Raises
        ------
        MailPolicyViolation
            If the request is unsafe or non-compliant.
        """
        if identity is None or not bool(identity.get("active")):
            raise MailPolicyViolation("unknown or inactive sender identity")
        if template is None:
            raise MailPolicyViolation("unknown mail template")
        if not bool(template.get("approved")):
            raise MailPolicyViolation("mail template must be approved before delivery")

        template_class = str(template["class"])
        if template_class != request.message_class:
            raise MailPolicyViolation("template class does not match requested message class")

        required_variables = _string_list(template.get("required_variables"))
        missing = sorted(name for name in required_variables if name not in request.variables)
        if missing:
            raise MailPolicyViolation(f"missing required template variables: {', '.join(missing)}")

        sender_role = str(identity["role"])
        if request.message_class in REQUIRED_MESSAGE_CLASSES and sender_role == "updates":
            raise MailPolicyViolation("required account/security mail cannot use marketing sender")

        if request.message_class in REQUIRED_MESSAGE_CLASSES and _contains_marketing_marker(
            request
        ):
            raise MailPolicyViolation(
                "required account/security mail cannot contain marketing content"
            )

        if bool(template.get("requires_unsubscribe")) and not request.variables.get(
            "unsubscribe_url"
        ):
            raise MailPolicyViolation(
                "templates requiring unsubscribe must include an unsubscribe URL"
            )

        requires_consent = bool(template.get("requires_consent"))
        if request.message_class in OPTIONAL_MESSAGE_CLASSES or requires_consent:
            if suppressed:
                raise MailPolicyViolation("recipient is suppressed for this mail purpose")
            if not consent_granted:
                raise MailPolicyViolation("recipient consent is required for this mail purpose")


def _string_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def _contains_marketing_marker(request: MailQueueRequest) -> bool:
    explicit = request.metadata.get("contains_marketing") or request.variables.get(
        "contains_marketing"
    )
    if isinstance(explicit, bool):
        return explicit
    return False
