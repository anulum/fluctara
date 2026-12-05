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

try:
    from fluctara_engine import (
        RustProtocolRunner,
        py_brainwave_bands,
        py_classify_frequency,
        py_list_protocols,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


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
    """Protocol runner facade — wraps Rust ProtocolRunner."""

    def __init__(self, protocol_id: str = "instant_calm"):
        _require_rust("ProtocolRunner")
        known = [str(protocol["id"]) for protocol in py_list_protocols()]
        if protocol_id not in known:
            raise UnknownProtocolError(
                f"Unknown protocol: {protocol_id}. Available: {', '.join(known)}"
            )
        self._runner = RustProtocolRunner(protocol_id)

    @property
    def state(self) -> str:
        return self._runner.state

    @property
    def progress(self) -> float:
        return self._runner.progress

    @property
    def protocol_id(self) -> str:
        return self._runner.protocol_id

    @property
    def name(self) -> str:
        return self._runner.name

    @property
    def category(self) -> str:
        return self._runner.category

    @property
    def phase_count(self) -> int:
        return self._runner.phases

    @property
    def duration_s(self) -> float:
        return self._runner.duration_s

    def start(self) -> None:
        self._runner.start()

    def pause(self) -> None:
        self._runner.pause()

    def resume(self) -> None:
        self._runner.resume()

    def stop(self) -> None:
        self._runner.stop()

    def tick(self, dt_s: float) -> None:
        self._runner.tick(dt_s)

    def current_phase_name(self) -> str | None:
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
    """Return a summary of every protocol in the native catalogue, in catalogue order."""
    _require_rust("list_protocols")
    return py_list_protocols()


def brainwave_bands() -> list[_BrainwaveBand]:
    """Return every brainwave band, from delta upward, with its low, high and centre frequency."""
    _require_rust("brainwave_bands")
    return py_brainwave_bands()


def classify_frequency(hz: float) -> str | None:
    _require_rust("classify_frequency")
    return py_classify_frequency(hz)
