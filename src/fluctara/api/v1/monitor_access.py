# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric processing in the two continuous monitors
"""Keep one permission decision valid through the last use of an account's readings."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from fastapi import HTTPException, Response

from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, ProcessingAction, notice_version_for
from fluctara.privacy.rights import GrantStatus

if TYPE_CHECKING:
    from fluctara.intelligence.continuous_monitor_compat import MonitorSessions

_PURPOSE = "PUR-BIOMETRIC"


def prevent_monitor_storage(response: Response) -> None:
    """Keep personal readings out of browser and intermediary caches."""
    response.headers["Cache-Control"] = "private, no-store"


def changed_monitor_choice() -> HTTPException:
    """Keep internal journal sequences out of HTTP responses."""
    return HTTPException(
        403,
        detail={
            "code": "privacy_choice_required",
            "purpose": _PURPOSE,
            "reason": "choice_changed",
            "registry_version": PURPOSE_REGISTRY_VERSION,
            "notice_version": notice_version_for(_PURPOSE),
        },
    )


@contextmanager
def monitor_access[Monitor: MonitorSessions](
    owner: str,
    service_for_request: Callable[[], Monitor],
    *,
    collect: Callable[[str], None] | None = None,
    counts_only: bool = False,
) -> Iterator[Monitor]:
    """Admit an operation on one account, then confirm its decision before committing.

    Capture the last denial before the collection check. Renewing an existing grant
    is different from granting again after withdrawal. A counts-only call may discard
    stale data but never returns readings. Collection always needs permission.
    """
    store = get_rights_store()
    notice = notice_version_for(_PURPOSE)
    choice = store.write_choice(owner, _PURPOSE, notice)
    status, restriction, denial = choice
    if collect is not None:
        collect(owner)
    service = service_for_request()
    processing = ProcessingAction.COLLECT if collect is not None else ProcessingAction.USE

    from fluctara.intelligence.continuous_monitor_compat import MonitorChoiceChanged

    def check_choice() -> None:
        require_processing_allowed(owner, _PURPOSE, processing, store)
        if store.write_choice(owner, _PURPOSE, notice) != choice:
            raise MonitorChoiceChanged

    try:
        with service.account(owner, denial):
            blocked = status is not GrantStatus.GRANTED or restriction is not None
            if collect is None and (counts_only or (blocked and not service.has_readings(owner))):
                yield service
                return
            check_choice()
            yield service
            check_choice()
    except MonitorChoiceChanged:
        raise changed_monitor_choice() from None
