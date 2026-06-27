# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mail Core
"""Real-path tests for the durable mail store, policy layer, and sink transport."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from fluctara.mail.delivery import MailDeliveryWorker
from fluctara.mail.policy import MailPolicy, MailPolicyViolation
from fluctara.mail.provider import (
    get_mail_service,
    get_mail_store,
    get_mail_transport,
    reset_mail_provider,
)
from fluctara.mail.service import MailQueueRequest, MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import MailTransportResult, SinkMailTransport, build_mail_transport


class FailingTransport:
    """Transport used to exercise durable failed-attempt handling."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Raise a delivery error after receiving the real outbox row."""
        raise RuntimeError(f"provider unavailable for {message['id']}")


def _store_with_seeded_identity_and_templates(tmp_path: Path) -> SQLiteMailStore:
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    store.upsert_identity(
        {
            "id": "identity-noreply",
            "role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "display_name": "Fluctara",
            "transport": "sink",
            "active": True,
        }
    )
    store.upsert_identity(
        {
            "id": "identity-updates",
            "role": "updates",
            "from_email": "updates@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "display_name": "Fluctara Updates",
            "transport": "sink",
            "active": True,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-verify",
            "key": "account.email_verification",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm your Fluctara account",
            "text_template": "Confirm your account at {verification_url}",
            "html_template": None,
            "required_variables": ["verification_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-marketing",
            "key": "marketing.product_update",
            "message_class": "marketing",
            "locale": "en",
            "subject_template": "Fluctara update",
            "text_template": "New feature: {feature}",
            "html_template": None,
            "required_variables": ["feature"],
            "legal_basis": "explicit_consent",
            "requires_consent": True,
            "requires_unsubscribe": True,
            "approved": True,
            "version": 1,
        }
    )
    return store


def test_service_queues_account_mail_idempotently_and_stores_only_body_hash(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)
    request = MailQueueRequest(
        template_key="account.email_verification",
        message_class="account",
        sender_role="no-reply",
        to_email="new-user@example.test",
        user_id="user-1",
        locale="en",
        variables={"verification_url": "https://app.fluctara.com/verify/token"},
        idempotency_key="verify:user-1:email",
        metadata={"flow": "registration"},
    )

    first = service.queue_template(request)
    second = service.queue_template(request)

    assert first["id"] == second["id"]
    assert first["status"] == "queued"
    assert first["body_hash"] == second["body_hash"]
    assert "https://app.fluctara.com/verify/token" not in str(first)
    assert store.list_outbox(status="queued") == [first]
    store.close()


def test_policy_rejects_unapproved_template_before_outbox_insert(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.set_template_approval("account.email_verification", approved=False)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="approved"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:email",
                metadata={},
            )
        )

    assert store.list_outbox(status="queued") == []
    store.close()


def test_policy_blocks_marketing_without_consent_or_when_suppressed(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)
    request = MailQueueRequest(
        template_key="marketing.product_update",
        message_class="marketing",
        sender_role="updates",
        to_email="user@example.test",
        user_id="user-2",
        locale="en",
        variables={
            "feature": "weekly summary controls",
            "unsubscribe_url": "https://app.fluctara.com/unsubscribe?token=tok",
        },
        idempotency_key="marketing:user-2:feature",
        metadata={"campaign": "feature-update"},
    )

    with pytest.raises(MailPolicyViolation, match="consent"):
        service.queue_template(request)

    store.record_consent(
        user_id="user-2",
        email="user@example.test",
        purpose="marketing",
        granted=True,
        source="settings",
    )
    queued = service.queue_template(request)
    assert queued["class"] == "marketing"

    store.add_suppression(
        email="user@example.test",
        scope="marketing",
        reason="unsubscribe",
        source="user",
    )
    with pytest.raises(MailPolicyViolation, match="suppressed"):
        service.queue_template(
            MailQueueRequest(
                template_key="marketing.product_update",
                message_class="marketing",
                sender_role="updates",
                to_email="user@example.test",
                user_id="user-2",
                locale="en",
                variables={
                    "feature": "another feature",
                    "unsubscribe_url": "https://app.fluctara.com/unsubscribe?token=tok",
                },
                idempotency_key="marketing:user-2:another",
                metadata={"campaign": "feature-update"},
            )
        )
    store.close()


def test_policy_rejects_class_mismatch_and_required_mail_from_updates_identity(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="class"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="security",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:security",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="sender"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="updates",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:updates",
                metadata={},
            )
        )
    store.close()


def test_policy_blocks_optional_mail_that_requires_unsubscribe_without_link(
    tmp_path: Path,
) -> None:
    """Optional templates marked for unsubscribe must receive an unsubscribe URL."""
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.record_consent(
        user_id="user-2",
        email="user@example.test",
        purpose="marketing",
        granted=True,
        source="settings",
    )

    with pytest.raises(MailPolicyViolation, match="unsubscribe"):
        MailService(store).queue_template(
            MailQueueRequest(
                template_key="marketing.product_update",
                message_class="marketing",
                sender_role="updates",
                to_email="user@example.test",
                user_id="user-2",
                locale="en",
                variables={"feature": "weekly summary controls"},
                idempotency_key="marketing:user-2:missing-unsubscribe",
                metadata={"campaign": "feature-update"},
            )
        )
    store.close()


def test_sink_worker_delivers_queued_mail_without_real_network_send(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:email",
            metadata={},
        )
    )
    worker = MailDeliveryWorker(store, SinkMailTransport())

    delivered = worker.deliver_next()

    assert delivered is not None
    assert delivered["id"] == queued["id"]
    persisted = store.get_outbox(queued["id"])
    assert persisted is not None
    assert persisted["status"] == "sent"
    assert str(persisted["provider_message_id"]).startswith("sink:")
    events = store.list_events(queued["id"])
    assert [event["event_type"] for event in events] == ["queued", "sink_delivered"]
    store.close()


def test_transport_factory_defaults_to_sink_and_blocks_smtp_without_real_send_flag() -> None:
    assert isinstance(build_mail_transport("sink", allow_real_send=False), SinkMailTransport)
    assert isinstance(build_mail_transport("", allow_real_send=False), SinkMailTransport)

    with pytest.raises(RuntimeError, match="real-send"):
        build_mail_transport("smtp", allow_real_send=False)

    with pytest.raises(NotImplementedError, match="readiness"):
        build_mail_transport("smtp", allow_real_send=True)

    with pytest.raises(ValueError, match="unknown"):
        build_mail_transport("webhouse", allow_real_send=False)


def test_provider_uses_configured_mail_db_and_sink_transport(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    reset_mail_provider(close_store=True)
    mail_db = tmp_path / "configured-mail.db"
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)

    store = get_mail_store()
    service = get_mail_service()
    transport = get_mail_transport()

    assert store.path == str(mail_db)
    assert isinstance(service, MailService)
    assert isinstance(transport, SinkMailTransport)
    assert get_mail_store() is store
    assert get_mail_service() is service
    assert get_mail_transport() is transport
    reset_mail_provider(close_store=True)


def test_policy_blocks_unknown_sender_unknown_template_missing_variables_and_marketing_marker(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="sender"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="missing",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:missing-sender",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="template"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.missing",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={},
                idempotency_key="verify:user-1:missing-template",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="variables"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={},
                idempotency_key="verify:user-1:missing-variable",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="marketing content"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={
                    "verification_url": "https://app.fluctara.com/verify/token",
                    "contains_marketing": True,
                },
                idempotency_key="verify:user-1:marketing-marker",
                metadata={},
            )
        )
    store.close()


def test_service_rejects_undeclared_render_variable_and_uses_locale_fallback(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.upsert_template(
        {
            "id": "tmpl-fallback",
            "key": "account.render_guard",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm {undeclared_variable}",
            "html_template": None,
            "required_variables": [],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )

    with pytest.raises(MailPolicyViolation, match="render variables"):
        MailService(store).queue_template(
            MailQueueRequest(
                template_key="account.render_guard",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="sk",
                variables={},
                idempotency_key="verify:user-1:render-guard",
                metadata={},
            )
        )
    assert store.get_template("missing", "sk") is None
    store.close()


def test_policy_ignores_non_boolean_marketing_marker_on_required_mail(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)

    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={
                "verification_url": "https://app.fluctara.com/verify/token",
                "contains_marketing": "false",
            },
            idempotency_key="verify:user-1:non-bool-marker",
            metadata={},
        )
    )

    assert queued["status"] == "queued"
    store.close()


def test_policy_treats_malformed_required_variable_metadata_as_empty() -> None:
    MailPolicy().validate(
        request=MailQueueRequest(
            template_key="account.metadata_guard",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={},
            idempotency_key="metadata-guard",
            metadata={},
        ),
        identity={"role": "no-reply", "active": True},
        template={
            "key": "account.metadata_guard",
            "class": "account",
            "approved": True,
            "required_variables": object(),
            "requires_consent": False,
        },
        consent_granted=False,
        suppressed=False,
    )


def test_store_exposes_path_memory_store_and_preference_tables(tmp_path: Path) -> None:
    file_store = _store_with_seeded_identity_and_templates(tmp_path)
    assert file_store.path == str(tmp_path / "mail.db")
    assert file_store.get_outbox("missing") is None
    assert file_store.list_outbox() == []
    file_store.record_consent(
        user_id="user-3",
        email="User@Example.Test",
        purpose="marketing",
        granted=False,
        source="settings",
    )
    assert not file_store.has_consent(
        user_id="user-3",
        email="user@example.test",
        purpose="marketing",
    )
    file_store.close()

    memory_store = SQLiteMailStore(":memory:")
    assert memory_store.path == ":memory:"
    memory_store.close()


def test_store_accepts_single_variable_names_and_falls_back_on_invalid_priority(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.upsert_template(
        {
            "id": "tmpl-single-variable",
            "key": "account.single_variable",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm {verification_url}",
            "html_template": None,
            "required_variables": "verification_url",
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-malformed-variable-list",
            "key": "account.malformed_variables",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm",
            "html_template": None,
            "required_variables": object(),
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    queued = store.enqueue_message(
        {
            "id": "mail-direct-priority",
            "user_id": "user-1",
            "to_email": "USER@EXAMPLE.TEST",
            "sender_role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "template_key": "account.single_variable",
            "template_version": 1,
            "class": "account",
            "locale": "en",
            "subject": "Confirm",
            "body_hash": "hash",
            "metadata": {},
            "idempotency_key": "direct:invalid-priority",
            "priority": object(),
        }
    )

    template = store.get_template("account.single_variable", "en")
    malformed = store.get_template("account.malformed_variables", "en")
    assert template is not None
    assert malformed is not None
    assert template["required_variables"] == ["verification_url"]
    assert malformed["required_variables"] == []
    assert queued["priority"] == 100
    assert queued["to_email"] == "user@example.test"
    store.close()


def test_worker_returns_none_for_empty_queue_and_marks_failed_attempt(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    worker = MailDeliveryWorker(store, SinkMailTransport())
    assert worker.deliver_next() is None

    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:failure-path",
            metadata={},
        )
    )
    failing_worker = MailDeliveryWorker(store, FailingTransport())

    with pytest.raises(RuntimeError, match="provider unavailable"):
        failing_worker.deliver_next()

    failed = store.get_outbox(queued["id"])
    assert failed is not None
    assert failed["status"] == "failed"
    assert failed["attempts"] == 1
    assert "provider unavailable" in str(failed["last_error"])
    store.close()
