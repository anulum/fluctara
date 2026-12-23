# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Requests admitted by a privacy choice
"""Let an erasure cover the requests that a privacy choice had already admitted.

A request checks the choice, then reads, computes and stores. A withdrawal records its
denial and then erases. Without an order between the two, a request admitted just before
the denial could store its values after the erasure had passed, and they would stay.

Every request therefore runs inside :meth:`ChoiceAdmissions.operation`. A check of a choice
enters the account and the purpose there, and they stay entered until the request ends. For
a socket they stay until it waits for the next message (:meth:`ChoiceAdmissions.idle`).
:meth:`ChoiceAdmissions.erase` erases at once, waits until no admitted request is left and
erases what they have stored meanwhile. It admits no new request until then. Each store is
covered, whatever lock it has.

The register belongs to one process. Stores in memory do too. A store in the database that
several server processes share needs its own reservation as well
(:meth:`fluctara.db.persistent.PersistentEngineMixin.reserve`).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Condition

from fluctara.privacy.consent_cleanup import CleanupFailed

DRAIN_SECONDS = 10.0
"""Longest wait of an erasure for admitted requests, in seconds."""

type _Admission = tuple[str, str]


@dataclass(eq=False)
class Operation:
    """What one request, or the message a socket is handling, has entered so far."""

    entered: set[_Admission] = field(default_factory=set)
    running: bool = True


class ChoiceAdmissions:
    """Count the unfinished requests that each account's choices admitted."""

    def __init__(self, drain_seconds: float = DRAIN_SECONDS) -> None:
        """Start without admitted requests or erasures.

        Parameters
        ----------
        drain_seconds : float
            Longest wait of an erasure for the requests admitted before it.
        """
        self._drain_seconds = drain_seconds
        self._changed = Condition()
        self._open: Counter[_Admission] = Counter()
        self._erasing: Counter[_Admission] = Counter()
        # Every thread that serves the request shares the operation, because a worker
        # thread receives a copy of the context and not of the object in it.
        self._operation: ContextVar[Operation | None] = ContextVar(
            "choice_admissions", default=None
        )

    @contextmanager
    def operation(self) -> Iterator[Operation]:
        """Keep the admissions of one request until it has ended.

        Yields
        ------
        Operation
            The running operation, which a socket hands to :meth:`idle`.
        """
        operation = Operation()
        token = self._operation.set(operation)
        try:
            yield operation
        finally:
            self._operation.reset(token)
            self._leave(operation)

    @contextmanager
    def idle(self, operation: Operation) -> Iterator[None]:
        """End the admissions of a handled message while a socket waits for the next one.

        Parameters
        ----------
        operation : Operation
            Operation of the socket. Work beside the waiting reader is not entered.

        Yields
        ------
        None
            Control while the socket waits.
        """
        self._leave(operation)
        try:
            yield
        finally:
            with self._changed:
                operation.running = True

    def _leave(self, operation: Operation) -> None:
        """Take back what the operation entered and wake the waiting erasures."""
        with self._changed:
            self._open.subtract(operation.entered)
            self._open += Counter()  # Drop the entries that reached zero.
            operation.entered.clear()
            operation.running = False
            self._changed.notify_all()

    def admit(self, subject_id: str, purpose_id: str) -> bool:
        """Enter the current request before its choice is checked.

        Enter first and check second: a denial recorded in between is then seen by the
        check, and one recorded later waits for this request.

        Parameters
        ----------
        subject_id : str
            Account whose choice is about to be checked.
        purpose_id : str
            Purpose of the processing.

        Returns
        -------
        bool
            ``False`` while an erasure of the same account and purpose runs. Work outside
            a running :meth:`operation` is not entered and may go on.
        """
        operation = self._operation.get()
        key = (subject_id, purpose_id)
        if operation is None:
            return True
        with self._changed:
            if not operation.running or key in operation.entered:
                return True
            if self._erasing[key]:
                return False
            operation.entered.add(key)
            self._open[key] += 1
        return True

    def erase(
        self, subject_id: str, purpose_id: str, clean: Callable[[], dict[str, int]]
    ) -> dict[str, int]:
        """Erase at once, and again after the requests that were already admitted.

        The first pass also stops the work that a store can interrupt, such as a running
        stream. When admitted requests are left, the second pass follows them and removes
        what they have stored meanwhile. No new request is admitted until the end.

        Parameters
        ----------
        subject_id : str
            Account whose data is erased.
        purpose_id : str
            Purpose whose choice ended.
        clean : Callable[[], dict[str, int]]
            Repeatable erasure that returns the number of removed items by store.

        Returns
        -------
        dict[str, int]
            Items removed by store, both passes together.

        Raises
        ------
        CleanupFailed
            An admitted request was still running after the longest wait, so it may store
            data after the second pass. The caller has to repeat the erasure.
        """
        key = (subject_id, purpose_id)
        operation = self._operation.get()
        with self._changed:
            own = int(operation is not None and key in operation.entered)
            overtaken = self._open[key] > own
            self._erasing[key] += 1
        try:
            removed = Counter(clean())
            if overtaken:
                with self._changed:
                    drained = self._changed.wait_for(
                        lambda: self._open[key] <= own, timeout=self._drain_seconds
                    )
                removed.update(clean())
                if not drained:
                    raise CleanupFailed("an admitted request was still running")
            return dict(removed)
        finally:
            with self._changed:
                self._erasing.subtract((key,))
                self._erasing += Counter()


choice_admissions = ChoiceAdmissions()
"""The register of this server process."""
