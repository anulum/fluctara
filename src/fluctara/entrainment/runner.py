# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment Protocol Runner
"""Entrainment protocol runner — thin wrapper around the Rust ProtocolRunner."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import _BrainwaveBand, _ProtocolSnapshot, _ProtocolSummary, _ProtocolTarget

if TYPE_CHECKING:
    from fluctara_engine import (
        RustProtocolRunner,
        py_brainwave_bands,
        py_classify_frequency,
        py_list_protocols,
    )
else:
    try:
        from fluctara_engine import (
            RustProtocolRunner,
            py_brainwave_bands,
            py_classify_frequency,
            py_list_protocols,
        )
    except ImportError:
        RustProtocolRunner = None
        py_brainwave_bands = None
        py_classify_frequency = None
        py_list_protocols = None

_HAS_RUST = RustProtocolRunner is not None


def _require_rust(name: str) -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            f"{name} requires the Rust engine. "
            "Install with: pip install -e '.[dev]' after maturin develop."
        )


class UnknownProtocolError(ValueError):
    """The requested protocol id is not in the catalogue.

    Its text is a caller-safe sentence naming the requested id and the known ids
    as plain words (the native lookup's own message prints a Rust list).
    """


class ProtocolRunner:
    """Caller-driven protocol state facade backed by the compiled Rust runner.

    Tracks catalogue phase progression, elapsed timers and interpolated frequency
    parameters in memory without reading a wall clock or driving an audio device.
    """

    def __init__(self, protocol_id: str = "instant_calm"):
        """Initialise an idle runner for a built-in catalogue protocol.

        Parameters
        ----------
        protocol_id : str
            Catalogue identifier returned by :func:`list_protocols`. Defaults to
            ``"instant_calm"``.

        Raises
        ------
        UnknownProtocolError
            If ``protocol_id`` is not present in the native protocol catalogue.

        Notes
        -----
        ``RuntimeError`` — If the compiled ``fluctara_engine`` extension is not
        installed.
        """
        _require_rust("ProtocolRunner")
        known = [str(protocol["id"]) for protocol in py_list_protocols()]
        if protocol_id not in known:
            raise UnknownProtocolError(
                f"Unknown protocol: {protocol_id}. Available: {', '.join(known)}"
            )
        self._runner = RustProtocolRunner(protocol_id)

    @property
    def state(self) -> str:
        """Return progression state: ``"idle"``, ``"running"``, ``"paused"`` or ``"completed"``."""
        return self._runner.state

    @property
    def progress(self) -> float:
        """Return elapsed time over total duration, clamped to ``[0.0, 1.0]`` for finite ticks."""
        return self._runner.progress

    @property
    def protocol_id(self) -> str:
        """Return the selected catalogue protocol identifier."""
        return self._runner.protocol_id

    @property
    def name(self) -> str:
        """Return the human-readable title of the selected catalogue protocol."""
        return self._runner.name

    @property
    def category(self) -> str:
        """Return the lowercase descriptive category label of the selected protocol."""
        return self._runner.category

    @property
    def phase_count(self) -> int:
        """Return the number of phases defined in the selected protocol."""
        return self._runner.phases

    @property
    def duration_s(self) -> float:
        """Return the sum of all phase durations in seconds."""
        return self._runner.duration_s

    def start(self) -> None:
        """Transition ``"idle"`` to ``"running"`` with zeroed timers; leave other states intact."""
        self._runner.start()

    def pause(self) -> None:
        """Transition ``"running"`` to ``"paused"`` keeping timers; leave other states intact."""
        self._runner.pause()

    def resume(self) -> None:
        """Transition ``"paused"`` to ``"running"``; leave other states unchanged."""
        self._runner.resume()

    def stop(self) -> None:
        """Reset any state to ``"idle"`` with zeroed timers and cursor while keeping protocol."""
        self._runner.stop()

    def tick(self, dt_s: float) -> None:
        """Advance elapsed timers and consumed phases by ``dt_s`` seconds when ``"running"``.

        Parameters
        ----------
        dt_s : float
            Caller-supplied elapsed delta in seconds. Ignored unless :attr:`state` is
            ``"running"``. The native runner expects a finite non-negative delta and
            performs no input validation or clamping; a negative delta moves timers
            backward, and a delta spanning the remaining phases transitions to
            ``"completed"`` while retaining residual overshoot in the phase timer.
        """
        self._runner.tick(dt_s)

    def current_phase_name(self) -> str | None:
        """Return active phase name, ``None`` while ``"idle"`` or final phase when completed."""
        return self._runner.current_phase_name()

    def current_target(self) -> _ProtocolTarget | None:
        """Return the current phase's catalogue target, not interpolated.

        ``None`` while idle; a completed run reports its last phase. During a transition
        and after completion this can differ from the frequencies :meth:`snapshot` reports.
        """
        return self._runner.current_target()

    def snapshot(self) -> _ProtocolSnapshot | None:
        """Return the interpolated beat and carrier parameters of the current moment.

        ``None`` while idle. These are catalogue parameters, not measured or delivered
        audio.
        """
        return self._runner.snapshot()


def list_protocols() -> list[_ProtocolSummary]:
    """Return a summary of every protocol in the native catalogue, in catalogue order.

    Returns
    -------
    list[_ProtocolSummary]
        Catalogue entries with ``id``, ``name``, ``category``, ``phases`` and
        ``duration_s`` fields.

    Notes
    -----
    ``RuntimeError`` — If the compiled ``fluctara_engine`` extension is not
    installed.
    """
    _require_rust("list_protocols")
    return py_list_protocols()


def brainwave_bands() -> list[_BrainwaveBand]:
    """Return the six nominal brainwave bands from delta upward.

    Returns
    -------
    list[_BrainwaveBand]
        Nominal band definitions with ``name``, ``lo_hz``, ``hi_hz`` and
        ``center_hz`` fields. Nominal ``"smr"`` spans ``12.0``–``15.0`` Hz and
        overlaps ``"alpha"``; see :func:`classify_frequency` for disjoint
        classification intervals.

    Notes
    -----
    ``RuntimeError`` — If the compiled ``fluctara_engine`` extension is not
    installed.
    """
    _require_rust("brainwave_bands")
    return py_brainwave_bands()


def classify_frequency(hz: float) -> str | None:
    """Classify a frequency in hertz into its disjoint brainwave band label.

    Parameters
    ----------
    hz : float
        Frequency in hertz. Classified intervals are ``[0.5, 4.0)`` ``"delta"``,
        ``[4.0, 8.0)`` ``"theta"``, ``[8.0, 13.0)`` ``"alpha"``, ``[13.0, 15.0)``
        ``"smr"``, ``[15.0, 30.0)`` ``"beta"`` and ``[30.0, 100.0]`` ``"gamma"``.
        Alpha takes precedence below ``13.0`` Hz over the overlapping nominal
        ``12.0``–``15.0`` Hz SMR range.

    Returns
    -------
    str | None
        Lowercase band name, or ``None`` outside ``[0.5, 100.0]`` Hz (including
        ``NaN`` and either infinity).

    Notes
    -----
    ``RuntimeError`` — If the compiled ``fluctara_engine`` extension is not
    installed.
    """
    _require_rust("classify_frequency")
    return py_classify_frequency(hz)
