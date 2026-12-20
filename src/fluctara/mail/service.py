# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Service
"""Application service for policy-gated durable mail queueing."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from string import Formatter
from typing import Any, cast

from fluctara.mail.models import MailQueueRequest
from fluctara.mail.policy import MailPolicy, MailPolicyViolation
from fluctara.mail.sqlite_store import SQLiteMailStore


class MailService:
    """Render templates and persist outbox rows after policy validation."""

    def __init__(self, store: SQLiteMailStore, policy: MailPolicy | None = None) -> None:
        """Bind the outbox to the policy used to admit messages."""
        self._store = store
        self._policy = policy or MailPolicy()

    def queue_template(self, request: MailQueueRequest) -> dict[str, Any]:
        """Queue a message through the durable outbox after policy checks.

        Parameters
        ----------
        request : MailQueueRequest
            Fully specified queue request from an auth, billing, or account
            lifecycle event.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row. Duplicate idempotency keys return the
            previously persisted row.
        """
        identity = self._store.get_identity(request.sender_role)
        template = self._store.get_template(request.template_key, request.locale)
        consent_granted = self._store.has_consent(
            user_id=request.user_id,
            email=request.to_email,
            purpose=request.message_class,
        )
        suppressed = self._store.is_suppressed(
            email=request.to_email,
            scope=request.message_class,
        )
        self._policy.validate(
            request=request,
            identity=identity,
            template=template,
            consent_granted=consent_granted,
            suppressed=suppressed,
        )
        identity_row = cast(Mapping[str, object], identity)
        template_row = cast(Mapping[str, object], template)

        subject = _render_template(str(template_row["subject_template"]), request.variables)
        text_body = _render_template(str(template_row["text_template"]), request.variables)
        html_template = template_row.get("html_template")
        html_body = (
            _render_template(str(html_template), request.variables)
            if html_template is not None
            else None
        )
        return self._store.enqueue_message(
            {
                "id": f"mail-{uuid.uuid4().hex}",
                "user_id": request.user_id,
                "to_email": request.to_email,
                "sender_role": request.sender_role,
                "from_email": identity_row["from_email"],
                "reply_to_email": identity_row["reply_to_email"],
                "template_key": request.template_key,
                "template_version": cast(int, template_row["version"]),
                "class": request.message_class,
                "locale": str(template_row["locale"]),
                "subject": subject,
                "text_body": text_body,
                "html_body": html_body,
                "body_hash": hashlib.sha256(text_body.encode()).hexdigest(),
                "metadata": dict(request.metadata),
                "idempotency_key": request.idempotency_key,
            }
        )


def _render_template(template: str, variables: Mapping[str, object]) -> str:
    required = {
        field_name
        for _, field_name, _, _ in Formatter().parse(template)
        if field_name is not None and field_name
    }
    missing = sorted(name for name in required if name not in variables)
    if missing:
        raise MailPolicyViolation(f"missing render variables: {', '.join(missing)}")
    return template.format(**variables)


__all__ = ["MailQueueRequest", "MailService"]
