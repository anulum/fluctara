# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM sessions a test opens are closed when the test ends
"""Hand a test an ORM session that is closed, with its engine, when the test ends.

A session that has run a query holds a pooled connection checked out until it is
closed. Dropping such a session leaves that connection to the garbage collector, and
disposing the engine's pool closes only connections already checked in, so Python
reports the connection as an unclosed database in whichever later test collects it.
:func:`owned_session` records each session it opens; :func:`release_test_sessions`,
run by an autouse fixture after every test, closes them and disposes their engines.
"""

from __future__ import annotations

import threading

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

_OWNED: list[tuple[Session, Engine]] = []
_LOCK = threading.Lock()


def owned_session(engine: Engine) -> Session:
    """Open a session on ``engine`` that is closed, with the engine, when the test ends.

    Parameters
    ----------
    engine
        Engine the session binds to; the test may not use it after the test ends.

    Returns
    -------
    Session
        A new session bound to ``engine``.
    """
    session = sessionmaker(bind=engine)()
    with _LOCK:
        _OWNED.append((session, engine))
    return session


def release_test_sessions() -> int:
    """Close every session :func:`owned_session` opened and dispose its engine.

    Returns
    -------
    int
        Number of sessions released.
    """
    with _LOCK:
        owned = list(_OWNED)
        _OWNED.clear()
    for session, engine in reversed(owned):
        session.close()
        engine.dispose()
    return len(owned)
