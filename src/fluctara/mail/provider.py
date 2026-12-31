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
import threading
from collections.abc import Callable

from fluctara.config import mail_db_path
from fluctara.first_use import made_once
from fluctara.mail.inbound import InboundMailIntakeService
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import MailTransport, build_mail_transport

# Overlapping lifespans can enter a provider at the same time. Some providers
# acquire another store while constructing their own service.
_provider_lock = threading.RLock()
_store: SQLiteMailStore | None = None
_inbound_store: SQLiteInboundMailStore | None = None
_service: MailService | None = None
_inbound_service: InboundMailIntakeService | None = None
_transport: MailTransport | None = None


def get_mail_store() -> SQLiteMailStore:
    """Return the process-wide durable mail store."""
    global _store
    with _provider_lock:
        if _store is None:
            _store = SQLiteMailStore(mail_db_path())
        return _store


def get_mail_service() -> MailService:
    """Return the process-wide mail queueing service."""
    global _service
    with _provider_lock:
        if _service is None:
            _service = MailService(get_mail_store())
        return _service


def get_inbound_mail_store() -> SQLiteInboundMailStore:
    """Return the process-wide inbound mail metadata store."""
    global _inbound_store
    with _provider_lock:
        if _inbound_store is None:
            _inbound_store = SQLiteInboundMailStore(mail_db_path())
        return _inbound_store


def get_inbound_mail_service() -> InboundMailIntakeService:
    """Return the process-wide inbound mail intake service."""
    global _inbound_service
    with _provider_lock:
        if _inbound_service is None:
            _inbound_service = InboundMailIntakeService(get_inbound_mail_store(), get_mail_store())
        return _inbound_service


@made_once
def get_mail_transport() -> MailTransport:
    """Return the configured mail transport with real-send gate enforcement."""
    global _transport
    with _provider_lock:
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
    close_store : bool
        Whether to close the existing SQLite connection before dropping it.
    """
    global _store, _inbound_store, _service, _inbound_service, _transport
    with _provider_lock:
        old_store, old_inbound = _store, _inbound_store
        _store = None
        _inbound_store = None
        _service = None
        _inbound_service = None
        _transport = None
        if close_store and old_store is not None:
            old_store.close()
        if close_store and old_inbound is not None:
            old_inbound.close()


def _real_send_allowed() -> bool:
    return os.environ.get("FLUCTARA_MAIL_ALLOW_REAL_SEND", "").strip().lower() == "true"


def service_mail_cleanup() -> Callable[[], None]:
    """Remember which mail providers the embedding process already owns."""
    with _provider_lock:
        outbox, inbound = _store, _inbound_store
        service, intake = _service, _inbound_service

    def release() -> None:
        """Unbind services before retiring their queues on the final shutdown."""
        global _store, _service, _inbound_service, _inbound_store
        with _provider_lock:
            if intake is None:
                _inbound_service = None
            if service is None:
                _service = None
            if inbound is None:
                old_inbound, _inbound_store = _inbound_store, None
                if old_inbound is not None:
                    old_inbound.close()
            if outbox is None:
                old_outbox, _store = _store, None
                if old_outbox is not None:
                    old_outbox.close()

    return release
