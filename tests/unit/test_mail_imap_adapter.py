# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — IMAP mailbox adapter tests
"""The real IMAP adapter's connection, read-only fetching and message identity.

``imaplib.IMAP4_SSL`` is replaced by a scripted server that records every call, so the
tests check what the adapter asks of a mailbox without a network.
"""

from __future__ import annotations

import imaplib
import ssl
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fluctara.mail import inbound
from fluctara.mail.inbound import (
    IMAPIntakeConfig,
    InboundMailIntakeService,
    RealIMAPMailboxAdapter,
)
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.sqlite_store import SQLiteMailStore
from tests.unit._mail_outbox import record_sent_mail

_DSN = b"""From: MAILER-DAEMON@mx.example
To: bounces@fluctara.com
Subject: Undelivered Mail Returned to Sender
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="B"

--B
Content-Type: text/plain; charset=us-ascii

This is the mail system at host mx.example.

--B
Content-Type: message/delivery-status

Reporting-MTA: dns; mx.example

Final-Recipient: rfc822; one@example.test
Action: failed
Status: 5.1.1

Final-Recipient: rfc822; two@example.test
Action: delayed
Status: 4.4.1

--B--
"""

_PLAIN = b"""From: Customer <customer@example.test>
To: support@fluctara.com, Team <team@fluctara.com>
Cc: audit@fluctara.com
Subject: Help
Content-Type: text/plain; charset=utf-8
Content-Transfer-Encoding: base64

UGxlYXNlIGhlbHAu
"""

_ATTACHMENT = b"""From: customer@example.test
To: support@fluctara.com
Subject: Records
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="M"

--M
Content-Type: application/pdf
Content-Disposition: attachment; filename="records.pdf"

%PDF
--M--
"""


class ScriptedMailbox:
    """A stand-in for ``imaplib.IMAP4_SSL`` that serves scripted responses."""

    instances: list[ScriptedMailbox] = []

    def __init__(self, host: str, port: int, *, ssl_context: ssl.SSLContext, timeout: float):
        """Record the connection parameters."""
        self.host, self.port, self.ssl_context, self.timeout = host, port, ssl_context, timeout
        self.calls: list[tuple[Any, ...]] = []
        self.select_status = "OK"
        self.uidvalidity: list[Any] = [b"42"]
        self.search: tuple[str, list[Any]] = ("OK", [b"3 7 9 11"])
        self.sizes: dict[str, tuple[str, list[Any]]] = {
            uid: ("OK", [f"{uid} (UID {uid} RFC822.SIZE 900)".encode()])
            for uid in ("3", "7", "9", "11")
        }
        self.headers: dict[str, tuple[str, list[Any]]] = {}
        self.messages: dict[str, tuple[str, list[Any]]] = {
            "3": ("OK", [(b"3 (UID 3 BODY[] {1}", _DSN), b")"]),
            "7": ("OK", [(b"7 (UID 7 BODY[] {1}", _PLAIN), b")"]),
            "9": ("NO", [None]),
            "11": ("OK", [(b"11 (UID 11 BODY[] {1}", _ATTACHMENT), b")"]),
        }
        ScriptedMailbox.instances.append(self)

    def __enter__(self) -> ScriptedMailbox:
        """Open the scripted session."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the scripted session."""
        self.calls.append(("logout",))

    def login(self, username: str, password: str) -> tuple[str, list[bytes]]:
        """Accept any credentials."""
        self.calls.append(("login", username, bool(password)))
        return "OK", [b"LOGIN completed"]

    def select(self, mailbox: str, readonly: bool) -> tuple[str, list[bytes]]:
        """Record how the mailbox is opened."""
        self.calls.append(("select", mailbox, readonly))
        return self.select_status, [b"1"]

    def response(self, code: str) -> tuple[str, list[Any]]:
        """Return the scripted untagged response."""
        return code, self.uidvalidity

    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]:
        """Serve UID SEARCH and UID FETCH."""
        self.calls.append(("uid", command, *args))
        if command == "SEARCH":
            return self.search
        if args[1] == "(RFC822.SIZE)":
            return self.sizes[args[0]]
        if args[1] == "(BODY.PEEK[HEADER])":
            return self.headers[args[0]]
        return self.messages[args[0]]


@pytest.fixture
def mailbox(monkeypatch: pytest.MonkeyPatch) -> Callable[[], ScriptedMailbox]:
    """Replace the IMAP client and return the latest scripted session."""
    ScriptedMailbox.instances = []
    monkeypatch.setattr(imaplib, "IMAP4_SSL", ScriptedMailbox)
    return lambda: ScriptedMailbox.instances[-1]


def _fetch(limit: int = 25, ingested: frozenset[str] = frozenset(), **config: Any) -> list[Any]:
    """Fetch through the real adapter with the scripted server."""
    return RealIMAPMailboxAdapter().fetch_messages(
        IMAPIntakeConfig(mailbox_role="support", **config),
        username="support@fluctara.com",
        password="secret",
        limit=limit,
        is_ingested=lambda provider_id: provider_id in ingested,
    )


def test_connection_verifies_certificates_and_times_out(
    mailbox: Callable[[], ScriptedMailbox],
) -> None:
    """The TLS context verifies the server certificate and host name; sockets time out."""
    _fetch()
    session = mailbox()
    assert (session.host, session.port) == ("mail.webhouse.sk", 993)
    assert session.ssl_context.verify_mode is ssl.CERT_REQUIRED
    assert session.ssl_context.check_hostname is True
    assert session.timeout == inbound.IMAP_TIMEOUT_SECONDS


def test_mailbox_is_read_only_and_bodies_are_peeked(mailbox: Callable[[], ScriptedMailbox]) -> None:
    """INBOX is examined read-only and every fetch uses BODY.PEEK so no flag changes."""
    _fetch()
    calls = mailbox().calls
    assert calls[0] == ("login", "support@fluctara.com", True)
    assert calls[1] == ("select", "INBOX", True)
    assert calls[2] == ("uid", "SEARCH", "ALL")
    fetches = {call[3] for call in calls if call[:2] == ("uid", "FETCH")}
    assert fetches == {"(RFC822.SIZE)", "(BODY.PEEK[])"}


def test_messages_are_identified_by_uidvalidity_and_uid_and_parsed(
    mailbox: Callable[[], ScriptedMailbox],
) -> None:
    """Fetched messages carry their IMAP identity, recipients, text and attachment count."""
    messages = _fetch()
    assert [message.provider_message_id for message in messages] == [
        "imap:42:3",
        "imap:42:7",
        "imap:42:11",
    ]
    dsn, plain, attachment = messages
    assert "Final-Recipient: rfc822; one@example.test" in dsn.text_body
    assert dsn.text_body.startswith("This is the mail system")
    assert plain.text_body.strip() == "Please help."
    assert list(plain.recipients) == [
        "support@fluctara.com",
        "Team <team@fluctara.com>",
        "audit@fluctara.com",
    ]
    assert plain.mailbox_role == "support" and plain.subject == "Help"
    assert attachment.attachment_count == 1 and attachment.text_body == ""


def test_ingested_messages_are_skipped_and_the_limit_counts_new_ones(
    mailbox: Callable[[], ScriptedMailbox],
) -> None:
    """Already-ingested UIDs are not fetched; the limit stops after enough new messages."""
    messages = _fetch(limit=1, ingested=frozenset({"imap:42:3"}))
    assert [message.provider_message_id for message in messages] == ["imap:42:7"]
    fetched = [call[2:] for call in mailbox().calls if call[:2] == ("uid", "FETCH")]
    assert fetched == [("7", "(RFC822.SIZE)"), ("7", "(BODY.PEEK[])")]


@pytest.mark.parametrize("search", [("NO", [None]), ("OK", []), ("OK", [b""])])
def test_an_empty_or_failed_search_fetches_nothing(
    monkeypatch: pytest.MonkeyPatch, search: tuple[str, list[Any]]
) -> None:
    """A mailbox without messages, or a refused search, yields no messages."""

    class Empty(ScriptedMailbox):
        """A session whose search returns ``search``."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            """Script the search response."""
            super().__init__(*args, **kwargs)
            self.search = search

    monkeypatch.setattr(imaplib, "IMAP4_SSL", Empty)
    assert _fetch() == []


@pytest.mark.parametrize(
    ("status", "uidvalidity", "message"),
    [
        ("NO", [b"42"], "could not be opened read-only"),
        ("OK", [], "did not report UIDVALIDITY"),
        ("OK", [b"not-a-number"], "did not report UIDVALIDITY"),
        ("OK", [None], "did not report UIDVALIDITY"),
    ],
)
def test_a_mailbox_without_a_stable_identity_is_refused(
    monkeypatch: pytest.MonkeyPatch, status: str, uidvalidity: list[Any], message: str
) -> None:
    """Polling stops when INBOX cannot be examined or its UIDVALIDITY is unknown."""

    class Broken(ScriptedMailbox):
        """A session with a scripted select status and UIDVALIDITY."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            """Script the select and UIDVALIDITY responses."""
            super().__init__(*args, **kwargs)
            self.select_status = status
            self.uidvalidity = uidvalidity

    monkeypatch.setattr(imaplib, "IMAP4_SSL", Broken)
    with pytest.raises(RuntimeError, match=message):
        _fetch()


@pytest.mark.parametrize(
    "size",
    [
        ("OK", [b"7 (UID 7 RFC822.SIZE 10485761)"]),
        ("OK", [(b"7 (UID 7 RFC822.SIZE 99999999 BODY[] {1}", b"x"), b")"]),
        ("OK", [b"7 (UID 7)"]),
        ("NO", [None]),
    ],
    ids=["over-10-MiB", "over-10-MiB-in-a-tuple", "size-not-reported", "size-refused"],
)
def test_large_or_unmeasured_messages_are_read_from_their_header_only(
    monkeypatch: pytest.MonkeyPatch, size: tuple[str, list[Any]], tmp_path: Path
) -> None:
    """A message over 10 MiB, or of unknown size, is not downloaded whole and is held back."""

    class Large(ScriptedMailbox):
        """A session whose only message is large or of unreported size."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            """Script one message with a header-only response."""
            super().__init__(*args, **kwargs)
            self.search = ("OK", [b"7"])
            self.sizes = {"7": size}
            header = _PLAIN.split(b"\n\n", 1)[0] + b"\n\n"
            self.headers = {"7": ("OK", [(b"7 (UID 7 BODY[HEADER] {1}", header), b")"])}

    monkeypatch.setattr(imaplib, "IMAP4_SSL", Large)
    (message,) = _fetch()
    session = ScriptedMailbox.instances[-1]
    assert ("uid", "FETCH", "7", "(BODY.PEEK[])") not in session.calls
    assert message.body_withheld and message.text_body == "" and message.subject == "Help"
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    event = InboundMailIntakeService(inbound_store, mail_store).ingest(message).event
    assert event["classification"] == "blocked_attachment"
    assert event["metadata"]["body_withheld"] is True
    assert event["metadata"].get("size_bytes") == message.size_bytes
    inbound_store.close()
    mail_store.close()


def test_real_polling_requires_tls() -> None:
    """The adapter refuses a configuration without TLS before connecting."""
    with pytest.raises(RuntimeError, match="TLS verification is required for real polling"):
        _fetch(tls=False)


def test_fetch_payload_ignores_responses_without_message_bytes() -> None:
    """Only a ``(header, bytes)`` pair carries a message."""
    assert inbound._first_message_payload([b")", ("x",), (b"h", "text")]) is None
    assert inbound._first_message_payload([(b"h", b"body")]) == b"body"


def test_polling_a_bounce_mailbox_suppresses_only_permanent_failures(
    mailbox: Callable[[], ScriptedMailbox], tmp_path: Path
) -> None:
    """End to end: a Postfix-style report suppresses the failed recipient, not the delayed one."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    for number, address in enumerate(("one@example.test", "two@example.test")):
        record_sent_mail(mail_store, address, key=f"sent-{number}")
    config = IMAPIntakeConfig(mailbox_role="bounces")
    adapter = RealIMAPMailboxAdapter()
    messages = adapter.fetch_messages(
        config,
        username="bounces@fluctara.com",
        password="secret",
        limit=1,
        is_ingested=lambda provider_id: service.is_ingested("bounces", provider_id),
    )
    result = service.ingest(messages[0])
    assert result.event["classification"] == "bounce"
    assert mail_store.is_suppressed(email="one@example.test", scope="marketing")
    assert not mail_store.is_suppressed(email="two@example.test", scope="marketing")
    assert service.is_ingested(" Bounces ", "imap:42:3")
    again = adapter.fetch_messages(
        config,
        username="bounces@fluctara.com",
        password="secret",
        limit=1,
        is_ingested=lambda provider_id: service.is_ingested("bounces", provider_id),
    )
    assert [message.provider_message_id for message in again] == ["imap:42:7"]
    inbound_store.close()
    mail_store.close()
