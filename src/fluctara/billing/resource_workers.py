# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Process-owned resource dispatch guard
"""Keep native workers distinguishable from abandoned database admissions.

The guard file belongs beside the local SQLite database and must not be removed
or replaced while any worker can be running. Kernel locks disappear on process
exit, independently of Python cleanup. This is not a distributed lock service.
"""

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


class ResourceWorkersBusy(RuntimeError):
    """A live dispatch or reconciliation owns the incompatible kernel lock."""


@dataclass(frozen=True)
class ResourceWorkerGuard:
    """One held kernel lease, explicitly passable to an owned child process.

    Attributes
    ----------
    identity : str
        Named device/inode identity persisted with admitted native work.
    descriptor : int
        Live descriptor; pass through ``subprocess.Popen(pass_fds=...)`` only to
        an owned child. The parent context owns closing its copy.
    """

    identity: str
    descriptor: int


@contextmanager
def inheritable_resource_worker_guard(
    path: str, *, exclusive: bool = False
) -> Iterator[ResourceWorkerGuard]:
    """Hold a named lease that remains live in an explicitly inheriting worker child.

    Parameters
    ----------
    path : str
        File-backed local resource database; the guard belongs beside it.
    exclusive : bool
        False for shared native-work custody, True for an exclusive worker/recovery
        lease. Acquisition is nonblocking and named inode identity is verified.

    Yields
    ------
    ResourceWorkerGuard
        Identity and live descriptor. A child inheriting the open file description
        keeps the kernel lock after parent death, until the child also closes it.

    Raises
    ------
    ResourceWorkersBusy
        Storage is volatile, an incompatible worker is live, or named custody changed.

    Notes
    -----
    ``OSError`` — The guard cannot be safely opened on its configured filesystem.
    """
    if path == ":memory:":
        raise ResourceWorkersBusy("Volatile storage cannot supply inheritable worker custody")
    database = Path(path).resolve()
    lock_path = database.with_name(database.name + ".resource-workers.lock")
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        identity = verify_inherited_resource_guard(path, descriptor, exclusive=exclusive)
        yield ResourceWorkerGuard(identity, descriptor)
    finally:
        os.close(descriptor)


def verify_inherited_resource_guard(path: str, descriptor: int, *, exclusive: bool = False) -> str:
    """Hold and verify an inherited named kernel descriptor before native execution.

    This does not close the descriptor. The worker must keep it live for its entire
    operation. Reacquiring the same open file description preserves a parent's
    lease; an incompatible independent open refuses instead of waiting.

    Parameters
    ----------
    path : str
        File to open or verify.
    descriptor : int
        Inherited file descriptor whose lock is checked.
    exclusive : bool
        Whether the inherited guard must hold an exclusive lock.

    Returns
    -------
    str
        Actual device/inode identity for persisted worker fencing.

    Raises
    ------
    ResourceWorkersBusy
        Custody is volatile, the descriptor is invalid, a conflicting lock exists,
        or the named path no longer identifies the open descriptor.

    Notes
    -----
    ``OSError`` — The OS cannot inspect the supplied descriptor or guard path.
    """
    if path == ":memory:" or type(descriptor) is not int or descriptor < 0:
        raise ResourceWorkersBusy("Invalid inherited resource worker custody")
    database = Path(path).resolve()
    lock_path = database.with_name(database.name + ".resource-workers.lock")
    mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
    try:
        fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise ResourceWorkersBusy("Resource workers or recovery are still active") from exc
    held, named = os.fstat(descriptor), lock_path.stat()
    if (held.st_dev, held.st_ino) != (named.st_dev, named.st_ino):
        raise ResourceWorkersBusy("Resource worker guard identity changed")
    return f"{held.st_dev}:{held.st_ino}"


@contextmanager
def resource_worker_guard(path: str, *, exclusive: bool = False) -> Iterator[str]:
    """Hold shared native-work ownership or exclusive local quiescence.

    The yielded device/inode identity must match persisted worker custody before
    abandoned work can be reconciled. Volatile in-memory stores have no durable
    quiescence proof and cannot enter exclusive recovery. Every native dispatcher
    sharing a file database must follow this protocol. Nonblocking acquisition
    never waits behind long native computation.
    """
    if path == ":memory:":
        if exclusive:
            raise ResourceWorkersBusy("Volatile storage cannot prove worker quiescence")
        yield "volatile"
        return
    with inheritable_resource_worker_guard(path, exclusive=exclusive) as guard:
        yield guard.identity
