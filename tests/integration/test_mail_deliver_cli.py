# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Delivery CLI Tests
"""Integration tests for the gated outbox drain CLI command."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from fluctara.cli import main
from fluctara.mail.provider import get_mail_service, get_mail_store, reset_mail_provider
from fluctara.mail.service import MailQueueRequest
from fluctara.mail.sqlite_store import SQLiteMailStore


@pytest.fixture(autouse=True)
def _isolated_mail_provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[None]:
    reset_mail_provider(close_store=True)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)
    monkeypatch.delenv("FLUCTARA_MAIL_TRANSPORT", raising=False)
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(tmp_path / "mail.db"))
    yield
    reset_mail_provider(close_store=True)


def _seed_identity_and_template(store: SQLiteMailStore) -> None:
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


def _queue(count: int) -> None:
    store = get_mail_store()
    _seed_identity_and_template(store)
    service = get_mail_service()
    for index in range(count):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email=f"user-{index}@example.test",
                user_id=f"user-{index}",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key=f"verify:user-{index}:cli",
                metadata={},
            )
        )


def test_mail_deliver_drains_queued_rows_through_sink(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _queue(2)

    ret = main(["ops", "mail-deliver"])

    assert ret == 0
    assert "delivered=2 retried=0 dead_lettered=0" in capsys.readouterr().out
    assert len(get_mail_store().list_outbox(status="sent")) == 2


def test_mail_deliver_reports_empty_queue(capsys: pytest.CaptureFixture[str]) -> None:
    get_mail_store()  # initialise the configured store without queueing

    ret = main(["ops", "mail-deliver"])

    assert ret == 0
    assert "delivered=0 retried=0 dead_lettered=0" in capsys.readouterr().out


def test_mail_deliver_respects_limit_and_leaves_rows_queued(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _queue(3)

    ret = main(["ops", "mail-deliver", "--limit", "2"])

    assert ret == 0
    assert "delivered=2" in capsys.readouterr().out
    assert len(get_mail_store().list_outbox(status="queued")) == 1


def test_mail_deliver_refuses_smtp_without_real_send_gate(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "smtp")
    _queue(1)
    reset_mail_provider()  # rebuild the transport under the smtp configuration

    ret = main(["ops", "mail-deliver"])

    assert ret == 1
    assert "real-send gate" in capsys.readouterr().err
    assert len(get_mail_store().list_outbox(status="queued")) == 1
