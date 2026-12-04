# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session orchestrators by account
"""One session orchestrator per account, wired with the subsystems this build has.

A session is one person's: its telemetry carries their scores and their device, and aborting
it stops their session. The REST routes and the WebSocket handler used to share a single
process-wide orchestrator, so any signed-in caller could read another account's telemetry,
see their session in ``status`` and abort it — and only one session could exist at a time for
the whole deployment.

Each account now has its own orchestrator, created on first use and bounded like the other
live signal state. Both surfaces resolve the same instance for one account, so a session
started over the socket is the session the REST status describes.

An orchestrator the registry drops (idle expiry, the account cap, :func:`discard`,
:func:`reset`) ends its session without recording it first, so its device stops: a session
left running when its tab closed would otherwise keep a synthetic generator or a hardware
adapter streaming into an orchestrator nothing can reach. Dropped sessions were never recorded,
and still are not.
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from fluctara.logging import get_logger
from fluctara.platform.account_state import AccountState
from fluctara.sessions.orchestrator import SessionOrchestrator

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = get_logger(__name__)

#: A session without these cannot tell whether entrainment is safe to keep running.
_SAFETY_CRITICAL_SUBSYSTEMS = frozenset({"evs", "bio", "coordinator"})


def _warn_subsystem(name: str, exc: BaseException) -> None:
    """Record a subsystem initialisation failure without the exception text."""
    logger.warning(
        "session_subsystem_init_failed",
        subsystem=name,
        error_type=type(exc).__name__,
    )


def _subsystems(account_id: str) -> tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]:
    """Return constructed subsystems and the names that could not be built.

    Each site catches only the exceptions its callee raises. ``evs``, ``bio`` and
    ``coordinator`` are safety-critical: their names come back in the second tuple and
    :meth:`SessionOrchestrator.start` refuses the session. Optional names come back in
    the third tuple and stay visible on the session status. The orchestrator is stored
    either way, still idle.
    """
    kwargs: dict[str, Any] = {}
    safety: list[str] = []
    optional: list[str] = []

    def _fail(name: str, exc: BaseException) -> None:
        _warn_subsystem(name, exc)
        if name in _SAFETY_CRITICAL_SUBSYSTEMS:
            safety.append(name)
        else:
            optional.append(name)

    try:
        from fluctara.evs.scorer import EVSScorer

        kwargs["evs"] = EVSScorer()
    except (ImportError, RuntimeError) as exc:
        # EVSScorer raises RuntimeError when the Rust extension is absent.
        _fail("evs", exc)

    try:
        from fluctara.biometrics.processing import BiometricsAnalyzer

        kwargs["bio"] = BiometricsAnalyzer()
    except (ImportError, RuntimeError) as exc:
        # BiometricsAnalyzer raises RuntimeError when the Rust extension is absent.
        _fail("bio", exc)

    try:
        from fluctara.closedloop.provider import get_coordinator

        # The account's own coordinator, so /closedloop/status reflects this account's
        # orchestrated session and no one else's. A configured state mirror can raise
        # sqlite3.Error or OSError while opening its database.
        kwargs["coordinator"] = get_coordinator(account_id)
    except (ImportError, sqlite3.Error, OSError) as exc:
        _fail("coordinator", exc)

    try:
        from fluctara.intelligence.recommender import ProtocolRecommender

        kwargs["recommender"] = ProtocolRecommender()
    except ImportError as exc:
        _fail("recommender", exc)

    try:
        from fluctara.devices.orchestrator import DeviceOrchestrator

        kwargs["device_manager"] = DeviceOrchestrator()
    except ImportError as exc:
        _fail("device_manager", exc)

    try:
        from fluctara.coherencehealing.simulator import CoherenceHealingSimulator

        kwargs["lazarus"] = CoherenceHealingSimulator()
    except ImportError as exc:
        # The simulator module raises ImportError when the Rust binding is stale.
        _fail("lazarus", exc)

    try:
        from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer

        kwargs["vibrana"] = SacredGeometryVisualizer()
    except ImportError as exc:
        _fail("vibrana", exc)

    try:
        from fluctara.atlas.body_atlas import BodyAtlas

        kwargs["atlas"] = BodyAtlas()
    except ImportError as exc:
        _fail("atlas", exc)

    try:
        from fluctara.temporal.analyzer import TemporalAnalyzer

        kwargs["temporal"] = TemporalAnalyzer()
    except ImportError as exc:
        _fail("temporal", exc)

    try:
        from fluctara.voiceai.suite import VoiceAI

        kwargs["voiceai"] = VoiceAI()
    except ImportError as exc:
        _fail("voiceai", exc)

    try:
        from fluctara.spaceweather.provider import SpaceWeatherProvider

        kwargs["spaceweather"] = SpaceWeatherProvider()
    except ImportError as exc:
        _fail("spaceweather", exc)

    try:
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

        kwargs["cgm"] = CGMReportBuilder()
    except ImportError as exc:
        _fail("cgm", exc)

    return kwargs, tuple(safety), tuple(optional)


def _build(account_id: str) -> SessionOrchestrator:
    """Build an orchestrator for one account and wire it to this build's subsystems."""
    kwargs, safety, optional = _subsystems(account_id)
    orchestrator = SessionOrchestrator(account_id=account_id)
    orchestrator.configure(**kwargs)
    orchestrator.note_init_failures(safety=safety, optional=optional)
    return orchestrator


def _end_dropped_session(orchestrator: SessionOrchestrator) -> None:
    """Stop the device and engines of an orchestrator the registry no longer holds."""
    orchestrator.end_without_record()


_orchestrators: AccountState[SessionOrchestrator] = AccountState(
    SessionOrchestrator, on_evict=_end_dropped_session
)


def orchestrator_for(account_id: str) -> SessionOrchestrator:
    """Return the account's orchestrator, building and wiring it on first use."""
    return _orchestrators.get(account_id, lambda: _build(account_id))


def discard(account_id: str) -> None:
    """Forget the account's orchestrator, if it holds one, ending its session."""
    _orchestrators.discard(account_id)


def forget_orchestrator(user_id: str, db: Session) -> int:
    """End ``user_id``'s session without recording it and drop the orchestrator.

    The orchestrator holds the session's device samples, telemetry, EVS scores and baseline
    powers, and its own EVS and HRV engines. The ``PUR-BIOMETRIC`` withdrawal calls this
    through :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. It lives in
    process memory, so ``db`` is not needed, and none is created just to forget it. The REST
    routes and the socket resolve the orchestrator for every request and message, so the next
    one starts from a new, idle orchestrator. Returns 1 when the account held one and 0
    otherwise.
    """
    del db
    orchestrator = _orchestrators.pop(user_id)
    if orchestrator is None:
        return 0
    orchestrator.end_without_record()
    return 1


def reset() -> None:
    """Drop every account's orchestrator, ending each session; used by tests for isolation."""
    _orchestrators.clear()
