# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Concurrent biometric decisions
"""Commit a biometric decision through another connection while a score is returning."""

from __future__ import annotations

import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import CodeType

from fluctara.api.v1.privacy import get_rights_store
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import RightsJobStore


def change_elsewhere(subject: str, renew: bool) -> None:
    """Withdraw and optionally grant again without running the local cleanup callbacks."""
    writer = RightsJobStore(get_rights_store().path)
    try:
        for granted in (False, True) if renew else (False,):
            writer.record_grant(
                subject,
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=granted,
                decision_code="test.remote",
            )
    finally:
        writer.close()


def change_after_score[Reply](
    score: CodeType, request: Callable[[], Reply], *, subject: str, renew: bool
) -> tuple[Reply, object]:
    """Commit on a second worker between a real computation and the caller's next check.

    Parameters
    ----------
    score : CodeType
        Method whose return marks the end of the calculation.
    request : Callable[[], Reply]
        Send one HTTP request or socket command.
    subject : str
        Account whose decision changes.
    renew : bool
        Whether to grant again immediately after withdrawal.

    Returns
    -------
    tuple[Reply, object]
        The server response and the computed value before the change.
    """
    values: list[object] = []
    monitor = sys.monitoring
    tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
    with ThreadPoolExecutor(max_workers=1) as writer:

        def commit(_code: CodeType, _offset: int, value: object) -> None:
            """Hold this return until the other worker has finished writing."""
            values.append(value)
            writer.submit(change_elsewhere, subject, renew).result(timeout=120)

        monitor.use_tool_id(tool, "biometric decision after scoring")
        try:
            monitor.register_callback(tool, monitor.events.PY_RETURN, commit)
            monitor.set_local_events(tool, score, monitor.events.PY_RETURN)
            reply = request()
        finally:
            monitor.clear_tool_id(tool)
            monitor.free_tool_id(tool)
    assert len(values) == 1, "expected exactly one completed calculation"
    return reply, values[0]
