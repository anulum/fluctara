# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Provider
"""Process-wide provider for configured mail store, service, and transport."""

from __future__ import annotations

import os

from fluctara.config import mail_db_path
from fluctara.mail.inbound import InboundMailIntakeService
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import MailTransport, build_mail_transport

_store: SQLiteMailStore | None = None
_inbound_store: SQLiteInboundMailStore | None = None
_service: MailService | None = None
_inbound_service: InboundMailIntakeService | None = None
_transport: MailTransport | None = None


def get_mail_store() -> SQLiteMailStore:
    """Return the process-wide durable mail store."""
    global _store
    if _store is None:
        _store = SQLiteMailStore(mail_db_path())
    return _store


def get_mail_service() -> MailService:
    """Return the process-wide mail queueing service."""
    global _service
    if _service is None:
        _service = MailService(get_mail_store())
    return _service


def get_inbound_mail_store() -> SQLiteInboundMailStore:
    """Return the process-wide inbound mail metadata store."""
    global _inbound_store
    if _inbound_store is None:
        _inbound_store = SQLiteInboundMailStore(mail_db_path())
    return _inbound_store


def get_inbound_mail_service() -> InboundMailIntakeService:
    """Return the process-wide inbound mail intake service."""
    global _inbound_service
    if _inbound_service is None:
        _inbound_service = InboundMailIntakeService(get_inbound_mail_store(), get_mail_store())
    return _inbound_service


def get_mail_transport() -> MailTransport:
    """Return the configured mail transport with real-send gate enforcement."""
    global _transport
    if _transport is None:
        _transport = build_mail_transport(
            os.environ.get("FLUCTARA_MAIL_TRANSPORT", "sink"),
            allow_real_send=_real_send_allowed(),
        )
    return _transport


def reset_mail_provider(*, close_store: bool = False) -> None:
    """Drop cached mail providers so tests and reloads can rebuild them.

    Parameters
    ----------
    close_store:
        Whether to close the existing SQLite connection before dropping it.
    """
    global _store, _inbound_store, _service, _inbound_service, _transport
    if close_store and _store is not None:
        _store.close()
    if close_store and _inbound_store is not None:
        _inbound_store.close()
    _store = None
    _inbound_store = None
    _service = None
    _inbound_service = None
    _transport = None


def _real_send_allowed() -> bool:
    return os.environ.get("FLUCTARA_MAIL_ALLOW_REAL_SEND", "").strip().lower() == "true"
