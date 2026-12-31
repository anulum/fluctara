# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bridge
"""SCPN live bridge for the UPDE solver and SEC functional.

Wraps Rust physics crate (via fluctara_engine PyO3 module) into a
single stateful bridge that drives real-time phase dynamics.
"""

from __future__ import annotations

import importlib
import importlib.util
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, TypedDict

from fluctara.scpn.kuramoto_compiler import (
    CompiledKuramotoArtifact,
    CompiledKuramotoRefusalError,
    verify_program_sha256,
)
from fluctara.scpn.kuramoto_reference import ReferenceCompiledKuramotoV1
from fluctara.scpn.refusals import SCPNParameterRefusal

if importlib.util.find_spec("fluctara_engine") is not None:
    _engine_mod = importlib.import_module("fluctara_engine")
    RustSECFunctional = _engine_mod.RustSECFunctional
    RustStochasticSCPN = _engine_mod.RustStochasticSCPN
    RustTCBOObserver = _engine_mod.RustTCBOObserver
    RustUPDEStepper = _engine_mod.RustUPDEStepper
    _RustCompiledKuramoto: Any = getattr(_engine_mod, "RustCompiledKuramoto", None)
    _compute_topological_summary: Any = getattr(_engine_mod, "compute_topological_summary", None)
    _HAS_RUST = True
else:
    _RustCompiledKuramoto = None
    _HAS_RUST = False


_SCPN_LAYER_COUNT: Final = 16
DEFAULT_TOPOLOGY_SUBSAMPLE_MAX: Final = 24
MAX_TOPOLOGY_SUBSAMPLE_MAX: Final = 100
DEFAULT_TOPOLOGY_BUDGET_MS: Final = 5.0
MAX_TOPOLOGY_BUDGET_MS: Final = 50.0


class PersistenceBarPayload(TypedDict):
    """One finite Vietoris-Rips persistence bar."""

    birth: float
    death: float
    lifetime: float


class TopologicalSummaryPayload(TypedDict):
    """Time-budgeted Vietoris-Rips H0/H1 persistence barcode and phi_e summary.

    Mathematical topological summary of the phase cloud; does not detect or
    certify consciousness or any biological state. When ``truncated_by_budget``
    is ``True``, H1-derived metrics are withheld as ``None`` and ``h1_bars`` is
    empty so incomplete triangle reductions are never presented as loop data.
    """

    h0_bars: list[PersistenceBarPayload]
    h1_bars: list[PersistenceBarPayload]
    h0_count: int
    h1_count: int | None
    h0_total_lifetime: float
    h1_total_lifetime: float | None
    h1_max_lifetime: float | None
    persistent_entropy_h0: float
    persistent_entropy_h1: float | None
    persistent_entropy_total: float | None
    normalised_entropy_total: float | None
    loop_dominance: float | None
    phi_e: float | None
    point_count: int
    original_point_count: int
    subsampled: bool
    budget_ms: float
    elapsed_ms: float
    within_budget: bool
    truncated_by_budget: bool
    cloud_source: str
    evidence_tier: str
    research_status: str


def _validate_topology_bounds(subsample_max: int, budget_ms: float) -> tuple[int, float]:
    if (
        isinstance(subsample_max, bool)
        or not isinstance(subsample_max, int)
        or subsample_max < 2
        or subsample_max > MAX_TOPOLOGY_SUBSAMPLE_MAX
    ):
        raise SCPNParameterRefusal(
            f"subsample_max must be an integer between 2 and {MAX_TOPOLOGY_SUBSAMPLE_MAX}"
        )
    budget = _number(budget_ms, "budget_ms")
    if not math.isfinite(budget) or budget < 0.1 or budget > MAX_TOPOLOGY_BUDGET_MS:
        raise SCPNParameterRefusal(
            f"budget_ms must be a finite number between 0.1 and {MAX_TOPOLOGY_BUDGET_MS}"
        )
    return subsample_max, budget


def evaluate_point_cloud_topology(
    cloud: Sequence[Sequence[float]],
    *,
    subsample_max: int = DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
    budget_ms: float = DEFAULT_TOPOLOGY_BUDGET_MS,
) -> TopologicalSummaryPayload:
    """Compute a time-budgeted Vietoris-Rips H0/H1 barcode and ``phi_e`` summary.

    Parameters
    ----------
    cloud : Sequence[Sequence[float]]
        Sequence of finite Euclidean coordinate vectors.
    subsample_max : int
        Maximum point count after uniform subsampling, in ``[2, 100]``.
    budget_ms : float
        Wall-clock computation budget in milliseconds, in ``[0.1, 50.0]``.

    Returns
    -------
    TopologicalSummaryPayload
        Exact Vietoris-Rips H0/H1 persistence bars, persistent entropy,
        scale-invariant ``phi_e`` proxy, timing budget telemetry, and explicit
        ``mathematics`` / ``contested_research`` evidence metadata.

    Raises
    ------
    RuntimeError
        If the compiled Rust topology kernel is unavailable.
    SCPNParameterRefusal
        The point cloud coordinates fail validation.

    Notes
    -----
    ``ValueError`` — If ``subsample_max``, ``budget_ms``, or any coordinate is
    invalid.
    """
    cap, budget = _validate_topology_bounds(subsample_max, budget_ms)
    if not _HAS_RUST or _compute_topological_summary is None:
        raise RuntimeError("Compiled Vietoris-Rips topology kernel is unavailable")
    points: list[list[float]] = []
    for row in cloud:
        coords: list[float] = []
        for coord in row:
            val = _number(coord, "coordinate")
            if not math.isfinite(val):
                raise SCPNParameterRefusal("cloud coordinates must be finite numbers")
            coords.append(val)
        points.append(coords)
    result: TopologicalSummaryPayload = _compute_topological_summary(points, cap, budget)
    return result


class AudioMapping(TypedDict):
    """Audio-control values derived from the current SCPN phase state."""

    entrainment_intensity: float
    beat_hz: float
    brainwave_band: str
    spatial_angle_deg: float
    theurgic_mode: bool


def _require_rust() -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


@dataclass
class UPDESnapshot:
    """Observable state returned after advancing the UPDE solver.

    Attributes
    ----------
    theta : list[float]
        Phase of each SCPN layer, in radians.
    t : float
        Cumulative solver time, in seconds.
    r_global : float
        Kuramoto order parameter in the closed interval [0, 1].
    step_count : int
        Cumulative number of integration steps.
    """

    theta: list[float]
    t: float
    r_global: float
    step_count: int


@dataclass
class SECSnapshot:
    """Observable values from the SEC functional.

    Attributes
    ----------
    v : float
        Current SEC functional value.
    v_normalised : float
        Functional value normalised to the closed interval [0, 1].
    r_global : float
        Kuramoto order parameter in the closed interval [0, 1].
    dv_dt : float
        Estimated temporal derivative of the functional.
    coherence_score : float
        Coherence score in the closed interval [0, 1].
    """

    v: float
    v_normalised: float
    r_global: float
    dv_dt: float
    coherence_score: float


def classify_brainwave_band(frequency_hz: float) -> str:
    """Classify a non-negative frequency using conventional EEG bands.

    Parameters
    ----------
    frequency_hz : float
        Frequency in hertz. Values must be finite and non-negative.

    Returns
    -------
    str
        One of ``delta``, ``theta``, ``alpha``, ``beta``, or ``gamma``.

    Raises
    ------
    SCPNParameterRefusal
        The frequency is invalid for band classification.

    Notes
    -----
    ``ValueError`` — If the frequency is negative or non-finite.
    """
    if not math.isfinite(frequency_hz) or frequency_hz < 0.0:
        raise SCPNParameterRefusal("frequency_hz must be finite and non-negative")
    if frequency_hz < 4.0:
        return "delta"
    if frequency_hz < 8.0:
        return "theta"
    if frequency_hz < 13.0:
        return "alpha"
    if frequency_hz < 30.0:
        return "beta"
    return "gamma"


def _number(value: object, name: str) -> float:
    """Return ``value`` as a float, refusing anything that is not a JSON number.

    Socket clients send raw JSON, so a string, list or boolean can arrive where a
    number belongs; Python's own error text for those must not reach the caller.
    An integer too large for a float reads as infinite, so the finiteness check
    that follows refuses it with the field's sentence.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SCPNParameterRefusal(f"{name} must be a number")
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _require_positive_finite(value: object, name: str) -> float:
    number = _number(value, name)
    if not math.isfinite(number) or number <= 0.0:
        raise SCPNParameterRefusal(f"{name} must be finite and greater than zero")
    return number


def _require_non_negative_finite(value: object, name: str) -> float:
    number = _number(value, name)
    if not math.isfinite(number) or number < 0.0:
        raise SCPNParameterRefusal(f"{name} must be finite and non-negative")
    return number


def _finite_phases(values: object) -> list[float] | None:
    """Return 16 finite phases as floats, or ``None`` when ``values`` is not that."""
    if not isinstance(values, (list, tuple)) or len(values) != _SCPN_LAYER_COUNT:
        return None
    phases: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            phase = float(value)
        except OverflowError:
            return None
        if not math.isfinite(phase):
            return None
        phases.append(phase)
    return phases


def _require_positive_integer(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SCPNParameterRefusal(f"{name} must be a positive integer")


MAX_STEPS = 100_000
"""Most steps of one call: a call holds a thread of the server until it returns."""


def _require_steps(n_steps: int) -> None:
    _require_positive_integer(n_steps, "n_steps")
    if n_steps > MAX_STEPS:
        raise SCPNParameterRefusal(f"n_steps must be between 1 and {MAX_STEPS}")


class SCPNBridge:
    """Stateful bridge for compiled UPDE evolution and SEC evaluation."""

    def __init__(
        self,
        dt: float = 0.01,
        field_pressure: float = 0.1,
        noise_amplitude: float = 0.05,
        initial_theta: list[float] | None = None,
    ) -> None:
        """Initialise the compiled UPDE solver and field parameters.

        Parameters
        ----------
        dt : float
            Positive UPDE integration interval, in seconds.
        field_pressure : float
            Finite external field-pressure coefficient.
        noise_amplitude : float
            Non-negative stochastic-noise amplitude.
        initial_theta : list[float] | None
            Optional reproducible 16-layer phase state, in radians. A fresh random
            state is created when omitted.

        Raises
        ------
        SCPNParameterRefusal
            The field parameters are non-finite or outside their allowed ranges.
        """
        _require_rust()
        step_dt = _require_positive_finite(dt, "dt")
        pressure = _number(field_pressure, "field_pressure")
        if not math.isfinite(pressure):
            raise SCPNParameterRefusal("field_pressure must be finite")
        noise = _require_non_negative_finite(noise_amplitude, "noise_amplitude")
        phases = None if initial_theta is None else _finite_phases(initial_theta)
        if initial_theta is not None and phases is None:
            raise SCPNParameterRefusal("initial_theta must contain 16 finite phase values")
        self._stepper = RustUPDEStepper(step_dt, pressure, noise)
        self._sec = RustSECFunctional()
        self._tcbo: Any = RustTCBOObserver(
            n=_SCPN_LAYER_COUNT,
            window_size=DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
            embed_dim=2,
            tau_delay=1,
            subsample_max=DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
        )
        state = (
            RustUPDEStepper.random_state()
            if phases is None
            else RustUPDEStepper.create_state(phases)
        )
        self._theta: list[float] = state["theta"]
        self._t: float = state["t"]
        self._r_global: float = state["r_global"]
        self._step_count: int = state["step_count"]
        self._prev_theta: list[float] | None = None
        self._tcbo.push(self._theta)

    @property
    def theta(self) -> list[float]:
        """Return a copy of the current 16-layer phase state."""
        return list(self._theta)

    @property
    def r_global(self) -> float:
        """Return the current Kuramoto order parameter."""
        return self._r_global

    @property
    def step_count(self) -> int:
        """Return the cumulative number of completed integration steps."""
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        """Advance the compiled UPDE solver.

        Parameters
        ----------
        n_steps : int
            Number of integration steps, at most :data:`MAX_STEPS`.

        Returns
        -------
        UPDESnapshot
            Cumulative state after the requested steps.

        Notes
        -----
        ``ValueError`` — If ``n_steps`` is no whole number from 1 to :data:`MAX_STEPS`.
        """
        _require_steps(n_steps)
        self._prev_theta = list(self._theta)
        result = self._stepper.run(self._theta, n_steps)
        self._theta = result["theta"]
        self._t += result["t"]
        self._r_global = result["r_global"]
        self._step_count += result["step_count"]
        self._tcbo.push(self._theta)
        return UPDESnapshot(
            theta=list(self._theta),
            t=self._t,
            r_global=self._r_global,
            step_count=self._step_count,
        )

    def evaluate_sec(self, dt: float = 0.01) -> SECSnapshot:
        """Evaluate the compiled SEC functional on the current state.

        Parameters
        ----------
        dt : float
            Positive SEC derivative interval, in seconds.

        Returns
        -------
        SECSnapshot
            Current functional and coherence values.

        Notes
        -----
        ``ValueError`` — If ``dt`` is non-finite or not greater than zero.
        """
        sec_dt = _require_positive_finite(dt, "dt")
        result = self._sec.evaluate(self._theta, self._prev_theta, sec_dt)
        return SECSnapshot(
            v=result["v"],
            v_normalised=result["v_normalised"],
            r_global=result["r_global"],
            dv_dt=result["dv_dt"],
            coherence_score=result["coherence_score"],
        )

    def audio_mapping(self) -> AudioMapping:
        """Map current UPDE state to audio parameters.

        Returns
        -------
        AudioMapping
            Beat frequency, entrainment intensity, spatial angle, EEG band,
            and high-coherence mode derived from the current phase state.
        """
        r = self._r_global
        # Layer 2 phase velocity -> beat frequency (0.5-40 Hz). Phases are wrapped into
        # [0, 2π), so the step is taken on the circle: a raw difference across the
        # wrap read as ~2π and pinned the beat at 40 Hz for one step.
        if self._prev_theta is not None:
            step = self._theta[1] - self._prev_theta[1]
            dphi = abs(math.remainder(step, math.tau))
            beat_hz = max(0.5, min(40.0, dphi * 10.0))
        else:
            beat_hz = 10.0

        # Layer 7 phase -> spatial rotation
        spatial_angle = math.degrees(self._theta[6])

        return {
            "entrainment_intensity": r,
            "beat_hz": beat_hz,
            "brainwave_band": classify_brainwave_band(beat_hz),
            "spatial_angle_deg": spatial_angle % 360.0,
            "theurgic_mode": r > 0.95,
        }

    def topology_summary(
        self,
        *,
        subsample_max: int = DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
        budget_ms: float = DEFAULT_TOPOLOGY_BUDGET_MS,
    ) -> TopologicalSummaryPayload:
        """Return a time-budgeted Vietoris-Rips H0/H1 barcode and ``phi_e`` summary.

        Parameters
        ----------
        subsample_max : int
            Maximum evaluated point count after uniform strided subsampling, in ``[2, 100]``.
        budget_ms : float
            Wall-clock computation budget in milliseconds, in ``[0.1, 50.0]``.

        Notes
        -----
        Each :meth:`step` call pushes one post-step phase vector into the observer buffer,
        so the delay-embedding time step equals the caller's ``n_steps`` stride. Buffered
        phases are embedded on the unit circle ``(cos θ, sin θ)`` before delay embedding
        to eliminate ``2π`` wrap discontinuities.

        Returns
        -------
        TopologicalSummaryPayload
            H0/H1 persistence bars, persistent entropy, scale-invariant ``phi_e``
            proxy, budget telemetry, and explicit research evidence metadata.
        """
        cap, budget = _validate_topology_bounds(subsample_max, budget_ms)
        result: TopologicalSummaryPayload = self._tcbo.topology_summary(cap, budget)
        return result

    def reset(self) -> None:
        """Reset the bridge to a fresh random 16-layer state."""
        state = RustUPDEStepper.random_state()
        self._theta = state["theta"]
        self._t = state["t"]
        self._r_global = state["r_global"]
        self._step_count = state["step_count"]
        self._prev_theta = None
        self._tcbo.reset()
        self._tcbo.push(self._theta)


class StochasticSCPNBridge:
    """Bridge for the compiled bit-stream stochastic SCPN engine.

    Bipolar stochastic streams represent values within the closed interval
    ``[-1.0, 1.0]``. Off-diagonal couplings with ``|K_ij| > 1.0`` are
    automatically rescaled by ``max_{i != j} |K_ij|`` before bitstream encoding
    and restored on decode, with the applied scale factor exposed on
    :attr:`last_coupling_scale`. Because the decoded sum is multiplied back by
    ``coupling_scale``, decoded coupling approximation noise scales
    proportionally with ``coupling_scale`` (increase ``bit_len`` to hold
    absolute phase noise constant at large ``|K_ij|``).
    """

    def __init__(
        self,
        num_oscillators: int = 16,
        bit_len: int = 1024,
        dt: float = 0.01,
        *,
        seed: int | None = None,
    ) -> None:
        """Set the oscillator count, stochastic bit length and integration step.

        Parameters
        ----------
        num_oscillators : int
            Positive number of phase oscillators.
        bit_len : int
            Positive stochastic bit-stream length.
        dt : float
            Positive integration interval, in seconds.
        seed : int | None
            Optional non-zero unsigned 64-bit xorshift64 seed for deterministic
            replay. Zero seeds are refused because xorshift64 locks at zero.

        Raises
        ------
        SCPNParameterRefusal
            The seed or simulation parameters are invalid.
        """
        _require_rust()
        _require_positive_integer(num_oscillators, "num_oscillators")
        _require_positive_integer(bit_len, "bit_len")
        _require_positive_finite(dt, "dt")
        if seed is not None:
            if isinstance(seed, bool) or not isinstance(seed, int) or seed <= 0 or seed >= 2**64:
                raise SCPNParameterRefusal("seed must be a non-zero unsigned 64-bit integer")
            self._engine = RustStochasticSCPN(num_oscillators, bit_len, dt, seed)
        else:
            self._engine = RustStochasticSCPN(num_oscillators, bit_len, dt)
        self._step_count = 0
        self._dt = dt

    @property
    def last_coupling_scale(self) -> float:
        """Return the explicit coupling rescale factor (``>= 1.0``) from the latest step."""
        return float(self._engine.last_coupling_scale)

    def set_phases(self, phases: list[float]) -> None:
        """Replace oscillator phases with finite radians matching ``num_oscillators``."""
        self._engine.set_phases([float(p) for p in phases])

    def set_omegas(self, omegas: list[float]) -> None:
        """Replace natural angular frequencies with finite values matching ``num_oscillators``."""
        self._engine.set_omegas([float(w) for w in omegas])

    def set_coupling_matrix(self, matrix: list[list[float]]) -> float:
        """Set the ``N x N`` coupling matrix and return its active rescale factor (``>= 1.0``)."""
        return float(self._engine.set_coupling_matrix([[float(v) for v in row] for row in matrix]))

    @property
    def theta(self) -> list[float]:
        """Return a copy of the stochastic oscillator phases."""
        return list(self._engine.phases)

    @property
    def r_global(self) -> float:
        """Return the Kuramoto order parameter of the oscillator phases."""
        phases = self._engine.phases
        n = len(phases)
        sum_cos = sum(math.cos(p) for p in phases)
        sum_sin = sum(math.sin(p) for p in phases)
        return math.sqrt(sum_cos**2 + sum_sin**2) / n

    @property
    def step_count(self) -> int:
        """Return the cumulative number of stochastic integration steps."""
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        """Advance the compiled stochastic SCPN engine.

        Parameters
        ----------
        n_steps : int
            Positive number of stochastic integration steps.

        Returns
        -------
        UPDESnapshot
            Cumulative stochastic state after the requested steps.

        Notes
        -----
        ``ValueError`` — If ``n_steps`` is not a positive integer.
        """
        _require_positive_integer(n_steps, "n_steps")
        for _ in range(n_steps):
            self._engine.step()
            self._step_count += 1

        return UPDESnapshot(
            theta=self.theta,
            t=self._step_count * self._dt,
            r_global=self.r_global,
            step_count=self._step_count,
        )


class CompiledKuramotoBridge:
    """Stateful bridge for data-compiled Kuramoto-Sakaguchi-PRC programs.

    Uses ``fluctara_engine.RustCompiledKuramoto`` when the compiled extension is
    installed (failing closed if an outdated binary lacks the class) and
    :class:`ReferenceCompiledKuramotoV1` when ``fluctara_engine`` is absent.
    """

    def __init__(self, artifact: CompiledKuramotoArtifact) -> None:
        """Load the verified artifact into the compiled solver.

        Parameters
        ----------
        artifact : CompiledKuramotoArtifact
            Validated :class:`CompiledKuramotoArtifact` emitted by
            :class:`KuramotoProtocolCompiler`.

        Raises
        ------
        CompiledKuramotoRefusalError
            The compiled program failed integrity or parameter checks.
        RuntimeError
            The installed engine lacks the compiled Kuramoto implementation.
        """
        if not verify_program_sha256(artifact.payload):
            raise CompiledKuramotoRefusalError("program_sha256 verification failed")
        self._artifact = artifact
        self._prev_theta: list[float] | None = None
        if _HAS_RUST:
            if _RustCompiledKuramoto is None:
                raise RuntimeError(
                    "fluctara_engine.RustCompiledKuramoto unavailable; rebuild with: "
                    "maturin develop --release --locked "
                    "-m fluctara-rs/crates/fluctara-python/Cargo.toml"
                )
            self._rust_solver: Any = _RustCompiledKuramoto(artifact.to_json())
            self._py_solver: ReferenceCompiledKuramotoV1 | None = None
            self._sec: Any = (
                RustSECFunctional()
                if len(artifact.payload["node_names"]) == _SCPN_LAYER_COUNT
                else None
            )
            self._tcbo: Any = RustTCBOObserver(
                n=len(artifact.payload["node_names"]),
                window_size=DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
                embed_dim=2,
                tau_delay=1,
                subsample_max=DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
            )
            self._has_rust = True
            self._tcbo.push(self.theta)
        else:
            self._rust_solver = None
            self._py_solver = ReferenceCompiledKuramotoV1(artifact.payload)
            self._sec = None
            self._tcbo = None
            self._has_rust = False

    @property
    def has_rust(self) -> bool:
        """Return whether execution runs on the compiled Rust kernel."""
        return self._has_rust

    @property
    def backend_name(self) -> str:
        """Return the descriptive identifier of the active solver backend."""
        return (
            "rust-compiled-kuramoto-v1"
            if self._has_rust
            else "python-reference-compiled-kuramoto-v1"
        )

    @property
    def artifact(self) -> CompiledKuramotoArtifact:
        """Return the immutable compiled program artefact."""
        return self._artifact

    @property
    def theta(self) -> list[float]:
        """Return a copy of the current oscillator phases, in radians."""
        snap = self.snapshot()
        return list(snap["theta"])

    @property
    def r_global(self) -> float:
        """Return the current global Kuramoto order parameter."""
        return float(self.snapshot()["r_global"])

    @property
    def step_count(self) -> int:
        """Return the cumulative number of completed integration steps."""
        return int(self.snapshot()["step_count"])

    def _enrich_snapshot(self, raw: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(raw)
        enriched["t"] = float(raw["t_s"])
        return enriched

    def snapshot(self) -> dict[str, Any]:
        """Return the current observable snapshot with model and program provenance."""
        if self._rust_solver is not None:
            raw: dict[str, Any] = self._rust_solver.snapshot()
        else:
            assert self._py_solver is not None
            raw = self._py_solver.snapshot()
        return self._enrich_snapshot(raw)

    def step(self, n_steps: int = 1) -> dict[str, Any]:
        """Advance the compiled Kuramoto-Sakaguchi-PRC solver by ``n_steps``."""
        _require_steps(n_steps)
        self._prev_theta = self.theta
        if self._rust_solver is not None:
            raw: dict[str, Any] = self._rust_solver.step(n_steps)
            self._tcbo.push(list(raw["theta"]))
        else:
            assert self._py_solver is not None
            raw = self._py_solver.step(n_steps)
        return self._enrich_snapshot(raw)

    def set_observations(
        self, observations: Sequence[tuple[int, float, float, float, float]]
    ) -> None:
        """Attach or detach live sensor observations on declared projection channels."""
        if self._rust_solver is not None:
            try:
                self._rust_solver.set_observations(list(observations))
            except ValueError as exc:
                raise CompiledKuramotoRefusalError(str(exc)) from exc
        else:
            assert self._py_solver is not None
            self._py_solver.set_observations(observations)

    def audio_mapping(self) -> AudioMapping:
        """Derive entrainment audio parameters from the current compiled oscillator state."""
        snap = self.snapshot()
        omegas: list[float] = list(snap["recommended_carrier_omegas"])
        beat_hz = max(0.5, min(80.0, abs(omegas[0]) / math.tau)) if omegas else 10.0
        phases: list[float] = list(snap["theta"])
        spatial_idx = min(6, len(phases) - 1)
        spatial_deg = math.degrees(phases[spatial_idx]) % 360.0
        r_glob = float(snap["r_global"])
        r_targ = float(snap["r_target"])
        return {
            "entrainment_intensity": r_targ,
            "beat_hz": beat_hz,
            "brainwave_band": classify_brainwave_band(beat_hz),
            "spatial_angle_deg": spatial_deg,
            "theurgic_mode": r_glob > 0.95,
        }

    def evaluate_sec(self, dt: float = 0.01) -> SECSnapshot:
        """Evaluate the 16-layer SEC functional when available."""
        sec_dt = _require_positive_finite(dt, "dt")
        if self._sec is None:
            raise RuntimeError("SEC functional requires the 16-node Rust engine")
        result: dict[str, Any] = self._sec.evaluate(self.theta, self._prev_theta, sec_dt)
        return SECSnapshot(
            v=float(result["v"]),
            v_normalised=float(result["v_normalised"]),
            r_global=float(result["r_global"]),
            dv_dt=float(result["dv_dt"]),
            coherence_score=float(result["coherence_score"]),
        )

    def topology_summary(
        self,
        *,
        subsample_max: int = DEFAULT_TOPOLOGY_SUBSAMPLE_MAX,
        budget_ms: float = DEFAULT_TOPOLOGY_BUDGET_MS,
    ) -> TopologicalSummaryPayload:
        """Return a time-budgeted Vietoris-Rips H0/H1 barcode and ``phi_e`` summary."""
        cap, budget = _validate_topology_bounds(subsample_max, budget_ms)
        if self._tcbo is None:
            raise RuntimeError("Compiled Vietoris-Rips topology kernel is unavailable")
        result: TopologicalSummaryPayload = self._tcbo.topology_summary(cap, budget)
        return result

    def reset(self) -> None:
        """Reset solver state, delay rings, metastability history, and RNG to `t = 0`."""
        self._prev_theta = None
        if self._rust_solver is not None:
            self._rust_solver.reset()
            self._tcbo.reset()
            self._tcbo.push(self.theta)
        else:
            assert self._py_solver is not None
            self._py_solver.reset()
