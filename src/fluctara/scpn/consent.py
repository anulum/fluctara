# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent lifetime of compiled SCPN programmes
"""Coordinate programme installation and withdrawal within the solver process."""

from __future__ import annotations

import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara.scpn.bridge import CompiledKuramotoBridge, SCPNBridge
    from fluctara.scpn.calibration_access import CompileChoices

_ANCHORS = (
    "iaf_hz",
    "smr_hz",
    "gamma_hz",
    "respiratory_resonance_hz",
    "resting_heart_rate_hz",
    "left_ear_sl_gain",
    "right_ear_sl_gain",
    "cluster_focus_hz",
)


def carries_calibration(values: Mapping[str, object]) -> bool:
    """Check for supplied personal anchors, including zeroes awaiting validation.

    Parameters
    ----------
    values : Mapping[str, object]
        Caller fields of a REST or socket compile request.

    Returns
    -------
    bool
        Whether any anchor has a value other than null.
    """
    return any(values.get(name) is not None for name in _ANCHORS)


class ProgrammeWithdrawn(Exception):
    """Withdrawal invalidated an in-flight compile or solver operation."""

    def __init__(self, changed_purpose: str | None = None, reason: str = "choice_changed") -> None:
        """Distinguish a journal revision from a local removal of the running bridge."""
        super().__init__()
        self.changed_purpose = changed_purpose
        self.reason = reason


@dataclass(eq=False)
class ProgrammeState:
    """One open socket or HTTP compilation, scoped to a single account."""

    bridge: CompiledKuramotoBridge | SCPNBridge | None = None
    revision: int = 0
    choices: CompileChoices | None = None

    def verify(self, revision: int) -> None:
        """Drop a stale programme without removing any replacement installed in the meantime."""
        choices = self.choices
        if choices is not None:
            try:
                choices.verify()
            except ProgrammeWithdrawn:
                with _lock:
                    if self.choices is choices:
                        self.revision += 1
                        self.bridge = None
                        self.choices = None
                raise
        if self.revision != revision:
            raise ProgrammeWithdrawn

    @contextmanager
    def publishing(self, revision: int) -> Iterator[None]:
        """Serialise installation against a concurrent withdrawal.

        Parameters
        ----------
        revision : int
            Revision captured before checking consent and starting solver work.

        Yields
        ------
        None
            A short synchronous section for publishing the completed programme.

        Raises
        ------
        ProgrammeWithdrawn
            If the account withdrew consent while the solver was running.
        """
        with _lock:
            if self.revision != revision:
                raise ProgrammeWithdrawn
            yield


_lock = threading.Lock()
_active: dict[str, set[ProgrammeState]] = {}


@contextmanager
def track_programme(user_id: str) -> Iterator[ProgrammeState]:
    """Register a socket or pending HTTP compile for the duration of its lifetime.

    Parameters
    ----------
    user_id : str
        Authenticated solver owner.

    Yields
    ------
    ProgrammeState
        Revocable state unique to this connection or request.
    """
    state = ProgrammeState()
    with _lock:
        _active.setdefault(user_id, set()).add(state)
    try:
        yield state
    finally:
        with _lock:
            _active[user_id].remove(state)
            if not _active[user_id]:
                del _active[user_id]


def forget_programmes(user_id: str) -> int:
    """Invalidate pending installs and remove compiled bridges from open sockets.

    Parameters
    ----------
    user_id : str
        Account withdrawing consent or undergoing erasure.

    Returns
    -------
    int
        Number of installed socket programmes discarded. UPDE simulations stay live.
    """
    from fluctara.scpn.bridge import CompiledKuramotoBridge

    removed = 0
    with _lock:
        for state in _active.get(user_id, ()):
            state.revision += 1
            if isinstance(state.bridge, CompiledKuramotoBridge):
                state.bridge = None
                state.choices = None
                removed += 1
    return removed
