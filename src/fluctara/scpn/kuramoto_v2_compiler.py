# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stuart-Landau Multi-Organ Connectome Compiler (v2)
"""Compile SHA-256-attested four-organ Stuart-Landau oscillator programs (v2).

This module extends Fluctara's 16-node cortico-thalamo-autonomic prior
(``neuro_autonomic_connectome_prior_v1.json``) into a validated 20-node
four-organ complex Stuart-Landau program (``fluctara.compiled-kuramoto-program.v2``)
adding Gastric ICC (``0.05 Hz``, Rebollo et al. 2018), Pupil/LC-NE arousal
(illustrative infraslow default ``0.15 Hz``), Carotid baroreceptor afferent
(``0.10 Hz``), and Cortical Slow Oscillation (``0.85 Hz``, Steriade et al. 1993)
nodes alongside dual-timescale delay rings (fast ``<= 1.0 s`` and slow
``<= 20.0 s``), ``n:m`` harmonic phase, RSA phase-to-frequency, and PAC
phase-to-amplitude couplings.

All generated specifications and simulated trajectories are mathematical
oscillator hypotheses over structural priors and illustrative autonomic delay
defaults; they do not measure biological tissue or establish clinical or
therapeutic efficacy.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from fluctara.scpn.kuramoto_compiler import (
    CONNECTOME_PRIOR_V1_SHA256,
)

COMPILED_KURAMOTO_V2_MODEL_NAME: Final = "fluctara.compiled-kuramoto-stuart-landau"
COMPILED_KURAMOTO_V2_MODEL_VERSION: Final = "2.0.0"
COMPILED_KURAMOTO_SCHEMA_V2: Final = "fluctara.compiled-kuramoto-program.v2"

MIN_DT_S_V2: Final = 1.0e-4
MAX_DT_S_V2: Final = 0.050
DEFAULT_SLOW_DECIMATION: Final = 50
MAX_SLOW_DECIMATION: Final = 500
MAX_FAST_DELAY_S: Final = 1.0
MAX_SLOW_DELAY_S: Final = 20.0
MIN_MU_V2: Final = 0.01
MAX_MU_V2: Final = 4.0
MAX_NOISE_SIGMA_V2: Final = 20.0
MAX_UINT64: Final = (1 << 64) - 1

CouplingModeV2Literal = Literal[
    "phase_harmonic",
    "rsa_phase_to_frequency",
    "pac_phase_to_amplitude",
]
DelayRingLiteral = Literal["fast", "slow"]
OscillatorRoleV2Literal = Literal[
    "slow_oscillation",
    "theta",
    "gamma",
    "respiratory",
    "cardiac",
    "gastric",
    "pupil",
]

_PRIOR_V1_PATH: Final = (
    Path(__file__).resolve().parent / "data/neuro_autonomic_connectome_prior_v1.json"
)

_V1_NODE_ROLES: Final[dict[str, OscillatorRoleV2Literal]] = {
    "auditory_belt_assoc": "gamma",
    "hippocampal_theta": "theta",
    "cardiac_sa_pacemaker": "cardiac",
    "respiratory_pacer": "respiratory",
}


class KuramotoV2RefusalError(ValueError):
    """Caller-safe validation refusal for invalid Stuart-Landau v2 compiler inputs."""


def _validate_positive_hz(value: float, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or not (lo <= value <= hi):
        raise KuramotoV2RefusalError(f"{name} must be finite in [{lo}, {hi}] Hz")
    return float(value)


def _validate_bounded_float(value: float, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or not (lo <= value <= hi):
        raise KuramotoV2RefusalError(f"{name} must be finite in [{lo}, {hi}]")
    return float(value)


def _validate_int_range(value: int, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (lo <= value <= hi):
        raise KuramotoV2RefusalError(f"{name} must be an integer in [{lo}, {hi}]")
    return int(value)


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _load_verified_prior_v1(prior_path: Path = _PRIOR_V1_PATH) -> tuple[dict[str, Any], str]:
    raw = prior_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != CONNECTOME_PRIOR_V1_SHA256:
        raise KuramotoV2RefusalError("connectome prior v1 integrity check failed")
    parsed: dict[str, Any] = json.loads(raw.decode("utf-8"))
    return parsed, digest


@dataclass(frozen=True)
class FourOrganCompileConfig:
    """Validated compilation parameters for the 20-node four-organ Stuart-Landau connectome.

    Attributes
    ----------
    dt_s : float
        Fast integration time step in seconds (default ``0.001`` s).
    slow_decimation : int
        Stride in fast steps between slow autonomic delay-ring samples (default ``50``,
        giving ``50 ms`` slow cadence at ``1 ms`` ``dt_s``).
    seed : int
        Deterministic unsigned 64-bit PRNG seed.
    iaf_hz : float
        Individual Alpha Frequency anchor in Hz (``[6.0, 14.0]``).
    breath_hz : float
        Respiratory pacemaker frequency in Hz (``[0.05, 0.40]``; default ``0.10`` Hz
        resonance breathing per Lehrer & Gevirtz 2014).
    heart_hz : float
        Resting cardiac sinoatrial pacemaker frequency in Hz (``[0.50, 2.50]``).
    gastric_hz : float
        Gastric Interstitial Cells of Cajal slow-wave frequency in Hz (``[0.03, 0.08]``;
        default ``0.05`` Hz = 3 cycles/min per Rebollo et al. 2018, *eLife* 7:e33321).
    pupil_hz : float
        Pupil / locus coeruleus-noradrenergic fluctuation frequency in Hz (``[0.05, 0.50]``;
        illustrative computational default ``0.15`` Hz).
    slow_osc_hz : float
        Cortical slow oscillation frequency in Hz (``[0.40, 2.00]``; default ``0.85`` Hz
        within the ``< 1 Hz`` neocortical slow-oscillation band of Steriade, Nuñez &
        Amzica 1993, *J. Neurosci.* 13:3252–3265).
    default_mu : float
        Baseline Stuart-Landau Hopf bifurcation parameter ``mu_i`` (limit-cycle radius
        ``sqrt(mu_i)``).
    noise_sigma : float
        Baseline isotropic complex Wiener diffusion amplitude (``s^-1/2``).
    gastric_delay_s : float
        Illustrative computational visceral delay default from Gastric ICC to anterior
        insula / NTS on the slow delay ring in seconds (``[0.5, 20.0]``; illustrative
        half-cycle default ``10.0`` s, not a measured human conduction constant).
    include_rsa : bool
        Whether to attach the ``respiratory_pacer -> cardiac_sa_pacemaker`` phase-to-frequency
        RSA coupling edge.
    include_pac : bool
        Whether to attach cross-frequency ``theta -> gamma`` and ``gastric -> insula``
        phase-to-amplitude PAC coupling edges (with illustrative autonomic slow delays
        ``4.5`` s baroreceptor-to-NTS and ``1.5`` s pupil-to-LC defaults).
    include_harmonic_2_1 : bool
        Whether to attach a ``2:1`` harmonic phase edge from ``hippocampal_theta`` to
        ``auditory_a1_left``.
    """

    dt_s: float = 0.001
    slow_decimation: int = DEFAULT_SLOW_DECIMATION
    seed: int = 42
    iaf_hz: float = 10.0
    breath_hz: float = 0.10
    heart_hz: float = 1.00
    gastric_hz: float = 0.05
    pupil_hz: float = 0.15
    slow_osc_hz: float = 0.85
    default_mu: float = 1.0
    noise_sigma: float = 0.05
    gastric_delay_s: float = 10.0
    include_rsa: bool = True
    include_pac: bool = True
    include_harmonic_2_1: bool = True

    def validated(self) -> FourOrganCompileConfig:
        """Validate every parameter against physical and ring-capacity bounds."""
        dt = _validate_bounded_float(self.dt_s, "dt_s", MIN_DT_S_V2, MAX_DT_S_V2)
        dec = _validate_int_range(self.slow_decimation, "slow_decimation", 1, MAX_SLOW_DECIMATION)
        seed = _validate_int_range(self.seed, "seed", 0, MAX_UINT64)
        iaf = _validate_positive_hz(self.iaf_hz, "iaf_hz", 6.0, 14.0)
        breath = _validate_positive_hz(self.breath_hz, "breath_hz", 0.05, 0.40)
        heart = _validate_positive_hz(self.heart_hz, "heart_hz", 0.50, 2.50)
        gastric = _validate_positive_hz(self.gastric_hz, "gastric_hz", 0.03, 0.08)
        pupil = _validate_positive_hz(self.pupil_hz, "pupil_hz", 0.05, 0.50)
        slow_osc = _validate_positive_hz(self.slow_osc_hz, "slow_osc_hz", 0.40, 2.00)
        mu = _validate_bounded_float(self.default_mu, "default_mu", MIN_MU_V2, MAX_MU_V2)
        sigma = _validate_bounded_float(self.noise_sigma, "noise_sigma", 0.0, MAX_NOISE_SIGMA_V2)
        g_delay = _validate_bounded_float(
            self.gastric_delay_s, "gastric_delay_s", 0.5, MAX_SLOW_DELAY_S
        )
        slow_dt = dt * dec
        if math.ceil(g_delay / slow_dt) + 2 > 512:
            raise KuramotoV2RefusalError(
                "gastric_delay_s exceeds slow delay ring capacity for given dt_s/slow_decimation"
            )
        # Match Rust MAX_SLOW_RING_PHASE_STEP_RAD = 2*pi*0.05 (>= 20 slow samples per cycle,
        # <= 1.23% linear chord interpolation error) across all slow-ring sources, including
        # incoming phase-harmonic pull on baroreceptor_carotid_afferent (K = 0.45 rad/s).
        slow_sources = [gastric, breath + 0.45 / math.tau]
        if self.include_pac:
            slow_sources.append(pupil)
        if max(slow_sources) * slow_dt > 0.05 + 1.0e-12:
            raise KuramotoV2RefusalError(
                "slow delay ring cadence exceeds fidelity bound "
                "(max slow source freq * slow_dt <= 0.05)"
            )
        return FourOrganCompileConfig(
            dt_s=dt,
            slow_decimation=dec,
            seed=seed,
            iaf_hz=iaf,
            breath_hz=breath,
            heart_hz=heart,
            gastric_hz=gastric,
            pupil_hz=pupil,
            slow_osc_hz=slow_osc,
            default_mu=mu,
            noise_sigma=sigma,
            gastric_delay_s=g_delay,
            include_rsa=bool(self.include_rsa),
            include_pac=bool(self.include_pac),
            include_harmonic_2_1=bool(self.include_harmonic_2_1),
        )


class KuramotoV2Compiler:
    """Compile validated 20-node four-organ ``CompiledKuramotoProgramV2`` artefacts."""

    def __init__(self, prior_path: Path | None = None) -> None:
        """Select the structural prior for four-organ compilation.

        Parameters
        ----------
        prior_path : Path | None
            Optional filesystem path to the SHA-256-verified base connectome prior JSON
            (defaults to the packaged ``neuro_autonomic_connectome_prior_v1.json``).
        """
        self._prior_path = prior_path if prior_path is not None else _PRIOR_V1_PATH

    def compile_four_organ_20node(
        self,
        config: FourOrganCompileConfig | None = None,
    ) -> dict[str, Any]:
        """Compile a SHA-256-attested 20-node four-organ Stuart-Landau program dictionary.

        Parameters
        ----------
        config : FourOrganCompileConfig | None
            Optional :class:`FourOrganCompileConfig`; defaults combine literature-anchored
            reference rhythms (``IAF = 10 Hz``, ``breath = 0.10 Hz`` Lehrer & Gevirtz 2014,
            ``heart = 1.0 Hz``, ``gastric = 0.05 Hz`` Rebollo et al. 2018,
            ``slow_osc = 0.85 Hz`` Steriade et al. 1993) with illustrative computational
            defaults (``pupil = 0.15 Hz`` and autonomic delays ``4.5 s``, ``10.0 s``,
            ``1.5 s``).

        Returns
        -------
        dict[str, Any]
            Validated ``fluctara.compiled-kuramoto-program.v2`` dictionary with
            deterministic ``prior_sha256`` and ``program_sha256`` fields.
        """
        cfg = (config or FourOrganCompileConfig()).validated()
        prior, prior_sha256 = _load_verified_prior_v1(self._prior_path)

        band_hz: dict[str, float] = {
            "alpha": cfg.iaf_hz,
            "theta": 0.6 * cfg.iaf_hz,
            "gamma": 4.0 * cfg.iaf_hz,
            "smr": 1.35 * cfg.iaf_hz,
            "cardiac": cfg.heart_hz,
            "respiratory": cfg.breath_hz,
        }

        node_ids: list[str] = []
        node_roles: list[OscillatorRoleV2Literal | None] = []
        omega_rad_s: list[float] = []

        for node in prior["nodes"]:
            node_id = str(node["id"])
            node_ids.append(node_id)
            node_roles.append(_V1_NODE_ROLES.get(node_id))
            anchor = str(node["band_anchor"])
            omega_rad_s.append(math.tau * band_hz[anchor])

        # Nodes 16..19: four-organ visceral, pupillary, baroreflex, and cortical slow-wave nodes.
        extra_nodes: tuple[tuple[str, OscillatorRoleV2Literal | None, float], ...] = (
            ("gastric_icc_pacemaker", "gastric", cfg.gastric_hz),
            ("pupil_lc_ne_arousal", "pupil", cfg.pupil_hz),
            ("baroreceptor_carotid_afferent", None, cfg.breath_hz),
            ("cortical_slow_oscillation", "slow_oscillation", cfg.slow_osc_hz),
        )
        for node_id, role, freq_hz in extra_nodes:
            node_ids.append(node_id)
            node_roles.append(role)
            omega_rad_s.append(math.tau * freq_hz)

        n_nodes = len(node_ids)
        r0 = math.sqrt(cfg.default_mu)
        initial_re = [r0 * math.cos(0.31 * i) for i in range(n_nodes)]
        initial_im = [r0 * math.sin(0.31 * i) for i in range(n_nodes)]
        mu = [cfg.default_mu] * n_nodes
        noise_sigma = [cfg.noise_sigma] * n_nodes

        edges: list[dict[str, Any]] = []
        axon_vel_mm_s = float(prior["default_axon_velocity_m_s"]) * 1000.0
        for tract in prior["symmetric_cortical_tracts"]:
            u = int(tract["u"])
            v = int(tract["v"])
            weight = float(tract["weight"])
            delay_s = min(
                MAX_FAST_DELAY_S,
                max(0.001, float(tract["tract_length_mm"]) / axon_vel_mm_s),
            )
            for src, dst in ((u, v), (v, u)):
                edges.append(
                    {
                        "source": src,
                        "target": dst,
                        "coupling": round(0.8 * weight, 6),
                        "delay_s": round(delay_s, 6),
                        "frustration_rad": 0.05,
                        "mode": "phase_harmonic",
                        "n_order": 1,
                        "m_order": 1,
                        "delay_ring": "fast",
                    }
                )

        # Autonomic slow-ring pathways (cardiac/respiratory/baroreflex/gastric/pupil).
        # Indices: 2=auditory_belt_assoc, 3=visual_v1, 5=thalamocortical, 6=hippocampal_theta,
        # 7=prefrontal_dlpf, 10=anterior_insula_salience, 12=locus_coeruleus_arousal,
        # 13=vagal_nts_nucleus, 14=cardiac_sa_pacemaker, 15=respiratory_pacer,
        # 16=gastric_icc_pacemaker, 17=pupil_lc_ne_arousal,
        # 18=baroreceptor_carotid_afferent, 19=cortical_slow_oscillation.
        edges.extend(
            [
                {
                    "source": 14,
                    "target": 18,
                    "coupling": 0.45,
                    "delay_s": 0.15,
                    "frustration_rad": 0.0,
                    "mode": "phase_harmonic",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "fast",
                },
                {
                    "source": 18,
                    "target": 13,
                    "coupling": 0.55,
                    "delay_s": 4.5,
                    "frustration_rad": 0.0,
                    "mode": "phase_harmonic",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "slow",
                },
                {
                    "source": 16,
                    "target": 13,
                    "coupling": 0.35,
                    "delay_s": cfg.gastric_delay_s,
                    "frustration_rad": 0.0,
                    "mode": "phase_harmonic",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "slow",
                },
                {
                    "source": 17,
                    "target": 3,
                    "coupling": 0.25,
                    "delay_s": 0.12,
                    "frustration_rad": 0.0,
                    "mode": "pac_phase_to_amplitude",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "fast",
                },
                {
                    "source": 19,
                    "target": 5,
                    "coupling": 0.40,
                    "delay_s": 0.015,
                    "frustration_rad": 0.0,
                    "mode": "pac_phase_to_amplitude",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "fast",
                },
                {
                    "source": 19,
                    "target": 7,
                    "coupling": 0.30,
                    "delay_s": 0.020,
                    "frustration_rad": 0.0,
                    "mode": "phase_harmonic",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "fast",
                },
            ]
        )

        if cfg.include_rsa:
            edges.append(
                {
                    "source": 15,
                    "target": 14,
                    "coupling": round(math.tau * 0.10, 6),
                    "delay_s": 0.5,
                    "frustration_rad": 0.0,
                    "mode": "rsa_phase_to_frequency",
                    "n_order": 1,
                    "m_order": 1,
                    "delay_ring": "slow",
                }
            )

        if cfg.include_pac:
            edges.extend(
                [
                    {
                        "source": 6,
                        "target": 2,
                        "coupling": 0.45,
                        "delay_s": 0.012,
                        "frustration_rad": 0.0,
                        "mode": "pac_phase_to_amplitude",
                        "n_order": 1,
                        "m_order": 1,
                        "delay_ring": "fast",
                    },
                    {
                        "source": 16,
                        "target": 10,
                        "coupling": 0.35,
                        "delay_s": cfg.gastric_delay_s,
                        "frustration_rad": 0.0,
                        "mode": "pac_phase_to_amplitude",
                        "n_order": 1,
                        "m_order": 1,
                        "delay_ring": "slow",
                    },
                    {
                        "source": 17,
                        "target": 12,
                        "coupling": 0.30,
                        "delay_s": 1.5,
                        "frustration_rad": 0.0,
                        "mode": "pac_phase_to_amplitude",
                        "n_order": 1,
                        "m_order": 1,
                        "delay_ring": "slow",
                    },
                ]
            )

        if cfg.include_harmonic_2_1:
            edges.append(
                {
                    "source": 6,
                    "target": 0,
                    "coupling": 0.40,
                    "delay_s": 0.010,
                    "frustration_rad": 0.0,
                    "mode": "phase_harmonic",
                    "n_order": 2,
                    "m_order": 1,
                    "delay_ring": "fast",
                }
            )

        body: dict[str, Any] = {
            "schema": COMPILED_KURAMOTO_SCHEMA_V2,
            "model_version": COMPILED_KURAMOTO_V2_MODEL_VERSION,
            "dt_s": cfg.dt_s,
            "slow_decimation": cfg.slow_decimation,
            "seed": cfg.seed,
            "node_ids": node_ids,
            "node_roles": node_roles,
            "omega_rad_s": omega_rad_s,
            "mu": mu,
            "noise_sigma": noise_sigma,
            "initial_re": initial_re,
            "initial_im": initial_im,
            "edges": edges,
            "target_indices": [0, 1, 2, 5, 6, 10, 14, 15, 16, 17],
            "prior_sha256": prior_sha256,
        }
        program_sha256 = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
        body["program_sha256"] = program_sha256
        return body

    @staticmethod
    def to_json(program: dict[str, Any]) -> str:
        """Serialise a compiled v2 program dictionary into canonical JSON."""
        return _canonical_json(program)
