# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pure-Python Reference Solver for Compiled Kuramoto-Sakaguchi-PRC Programs
"""Pure-Python reference solver matching ``fluctara_physics::CompiledKuramotoV1``.

Provides a deterministic, dependency-minimal reference verifier and graceful
fallback engine for ``fluctara.compiled-kuramoto-program.v1`` artefacts when the
compiled ``fluctara_engine`` extension is absent. Uses the same 128-bit
``Pcg64Mcg`` generator, Marsaglia polar normal sampler, circular conduction-delay
history ring, CSR Sakaguchi edge algebra, Type-I/Type-II Phase Response Curves,
and bounded STDP plasticity rule as the Rust/WASM kernel.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from fluctara.scpn.kuramoto_compiler import (
    _VALID_OSCILLATOR_ROLES,
    COMPILED_KURAMOTO_SCHEMA_V1,
    MAX_COUPLING_RAD_S,
    MAX_DELAY_S,
    MAX_OMEGA_RAD_S,
    CompiledKuramotoRefusalError,
    _bounded_float,
    _finite_number,
    _non_negative_int,
    _validate_record_id,
    _validate_sha256_hex,
    _wrap_tau,
    verify_program_sha256,
)


@dataclass
class _PyPcg64Mcg:
    """Bit-identical Python twin of ``DeterministicPcg64Mcg`` in ``compiled_kuramoto.rs``."""

    state: int
    spare_normal: float | None = field(default=None)

    _MASK64: Final = (1 << 64) - 1
    _MASK128: Final = (1 << 128) - 1
    _MULTIPLIER: Final = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645

    @classmethod
    def _splitmix64(cls, x: int) -> int:
        x = (x + 0x9E37_79B9_7F4A_7C15) & cls._MASK64
        x = ((x ^ (x >> 30)) * 0xBF58_476D_1CE4_E5B9) & cls._MASK64
        x = ((x ^ (x >> 27)) * 0x94D0_49BB_1331_11EB) & cls._MASK64
        return (x ^ (x >> 31)) & cls._MASK64

    @classmethod
    def from_seed(cls, seed: int) -> _PyPcg64Mcg:
        lo = cls._splitmix64(seed & cls._MASK64)
        hi = cls._splitmix64((seed + 0x9E37_79B9_7F4A_7C15) & cls._MASK64)
        return cls(state=((hi << 64) | lo | 1) & cls._MASK128)

    def next_u64(self) -> int:
        self.state = (self.state * self._MULTIPLIER) & self._MASK128
        xsl = ((self.state >> 64) ^ self.state) & self._MASK64
        rot = (self.state >> 122) & 63
        return ((xsl >> rot) | ((xsl << ((64 - rot) & 63)) & self._MASK64)) & self._MASK64

    def next_f64(self) -> float:
        return float(self.next_u64() >> 11) * (1.0 / float(1 << 53))

    def next_normal(self) -> float:
        if self.spare_normal is not None:
            val = self.spare_normal
            self.spare_normal = None
            return val
        while True:
            u = 2.0 * self.next_f64() - 1.0
            v = 2.0 * self.next_f64() - 1.0
            s = u * u + v * v
            if 1.0e-300 < s < 1.0:
                scale = math.sqrt((-2.0 * math.log(s)) / s)
                self.spare_normal = v * scale
                return u * scale


class ReferenceCompiledKuramotoV1:
    """Pure-Python reference solver matching ``fluctara_physics::CompiledKuramotoV1``."""

    def __init__(self, program: Mapping[str, Any]) -> None:
        """Validate the program and initialise the reference solver.

        Parameters
        ----------
        program : Mapping[str, Any]
            Validated ``fluctara.compiled-kuramoto-program.v1`` mapping whose
            ``program_sha256`` matches its canonical JSON digest.

        Raises
        ------
        CompiledKuramotoRefusalError
            The program schema or oscillator configuration is invalid.
        """
        if program.get("schema") != COMPILED_KURAMOTO_SCHEMA_V1:
            raise CompiledKuramotoRefusalError(
                "schema must be fluctara.compiled-kuramoto-program.v1"
            )
        if not verify_program_sha256(program):
            raise CompiledKuramotoRefusalError("program_sha256 verification failed")
        p_sha = program.get("passport_sha256")
        if p_sha is not None:
            _validate_sha256_hex(p_sha, "passport_sha256")
        iaf_rec = program.get("iaf_source_record_id")
        if iaf_rec is not None:
            _validate_record_id(iaf_rec, "iaf_source_record_id")
        breath_rec = program.get("breath_resonance_source_record_id")
        if breath_rec is not None:
            _validate_record_id(breath_rec, "breath_resonance_source_record_id")
        if bool(program.get("calibrated")):
            if p_sha is None or iaf_rec is None or breath_rec is None:
                raise CompiledKuramotoRefusalError(
                    "calibrated programs require passport_sha256 and source record identifiers"
                )
        elif p_sha is not None or iaf_rec is not None or breath_rec is not None:
            raise CompiledKuramotoRefusalError(
                "uncalibrated programs must not carry passport attestation fields"
            )
        self._program: dict[str, Any] = json.loads(json.dumps(program))
        self._init_runtime_state()

    def _init_runtime_state(self) -> None:
        self._n = len(self._program["node_names"])
        raw_roles = self._program.get("node_roles", [])
        if not isinstance(raw_roles, list):
            raise CompiledKuramotoRefusalError("node_roles must be a list of role labels or null")
        self._node_roles: list[str | None] = []
        if raw_roles:
            if len(raw_roles) != self._n:
                raise CompiledKuramotoRefusalError("node_roles length must match node_names length")
            seen_roles: set[str] = set()
            for entry in raw_roles:
                if entry is None:
                    self._node_roles.append(None)
                elif isinstance(entry, str) and entry in _VALID_OSCILLATOR_ROLES:
                    if entry in seen_roles:
                        raise CompiledKuramotoRefusalError(
                            "node_roles must not assign the same role to multiple oscillators"
                        )
                    seen_roles.add(entry)
                    self._node_roles.append(entry)
                else:
                    raise CompiledKuramotoRefusalError("unsupported oscillator role label")
        self._dt = float(self._program["dt_s"])
        self._sqrt_dt = math.sqrt(self._dt)
        self._omega = [float(x) for x in self._program["omega_rad_s"]]
        self._sigma = [float(x) for x in self._program["sigma"]]
        self._prc_kinds = [str(x) for x in self._program["prc_kinds"]]
        self._theta = [_wrap_tau(float(x)) for x in self._program["initial_phases_rad"]]

        max_steps = max(
            (math.ceil(float(e["delay_s"]) / self._dt) for e in self._program["edges"]),
            default=0,
        )
        self._history_len = max(2, max_steps + 3)
        self._hist_head = 0
        self._hist_sin = [0.0] * (self._n * self._history_len)
        self._hist_cos = [1.0] * (self._n * self._history_len)

        sorted_edges = sorted(self._program["edges"], key=lambda e: (int(e["dst"]), int(e["src"])))
        self._edges: list[dict[str, Any]] = []
        for edge in sorted_edges:
            k = float(edge["coupling_rad_s"])
            a0 = float(edge.get("phase_offset_rad", 0.0))
            gamma = a0 + float(self._program.get("plasticity_beta_rad", 0.0))
            exact = float(edge["delay_s"]) / self._dt
            k_int = math.floor(exact)
            self._edges.append(
                {
                    "src": int(edge["src"]),
                    "dst": int(edge["dst"]),
                    "k": k,
                    "cos_a0": math.cos(a0),
                    "sin_a0": math.sin(a0),
                    "a": k * math.cos(a0),
                    "b": k * math.sin(a0),
                    "k0": k_int,
                    "frac": exact - k_int,
                    "zero": float(edge["delay_s"]) == 0.0,
                    "plastic": bool(edge.get("plastic", False)),
                    "cos_g": math.cos(gamma),
                    "sin_g": math.sin(gamma),
                }
            )

        self._stim_phases = [
            _wrap_tau(float(c["initial_phase_rad"])) for c in self._program["stimulus_channels"]
        ]
        self._stim_omegas = [float(c["omega_rad_s"]) for c in self._program["stimulus_channels"]]
        self._stim_drives = [float(c["drive"]) for c in self._program["stimulus_channels"]]
        self._stim_links = sorted(
            self._program["stimulus_links"],
            key=lambda item: (int(item["osc_idx"]), int(item["stim_idx"])),
        )
        self._obs_count = int(self._program.get("observation_channel_count", 0))
        self._obs_slots: list[dict[str, float]] = [
            {"s": 0.0, "c": 1.0, "q": 0.0, "w": 0.0, "ph": 0.0, "lat": 0.0}
            for _ in range(self._obs_count)
        ]
        self._obs_links = sorted(
            self._program.get("observation_links", []),
            key=lambda item: (int(item["osc_idx"]), int(item["obs_idx"])),
        )
        self._meta_cap = int(self._program["metastability_window"])
        self._meta_ring: list[float] = []
        self._t_s = 0.0
        self._step_count = 0
        self._rng = _PyPcg64Mcg.from_seed(int(self._program["seed"]))
        self._seed_history()
        self._push_meta(self._subset_order(self._program["target_indices"])[0])

    def _seed_history(self) -> None:
        length = self._history_len
        self._hist_head = 0
        for j in range(self._n):
            th0 = self._theta[j]
            w = self._omega[j]
            for back in range(length):
                slot = (length - (back % length)) % length
                ang = _wrap_tau(th0 - back * w * self._dt)
                self._hist_sin[j * length + slot] = math.sin(ang)
                self._hist_cos[j * length + slot] = math.cos(ang)

    def _push_meta(self, val: float) -> None:
        if len(self._meta_ring) < self._meta_cap:
            self._meta_ring.append(val)
        else:
            idx = self._step_count % self._meta_cap
            self._meta_ring[idx] = val

    def _subset_order(self, indices: Sequence[int]) -> tuple[float, float]:
        if not indices:
            return 0.0, 0.0
        ss = sum(math.sin(self._theta[i]) for i in indices) / len(indices)
        cc = sum(math.cos(self._theta[i]) for i in indices) / len(indices)
        return min(1.0, math.sqrt(ss * ss + cc * cc)), math.atan2(ss, cc)

    def set_observations(
        self, observations: Sequence[tuple[int, float, float, float, float]]
    ) -> None:
        """Attach runtime sensor observations across declared observation slots.

        Parameters
        ----------
        observations : Sequence[tuple[int, float, float, float, float]]
            Tuples ``(obs_idx, phase_rad, omega_rad_s, quality, latency_s)``.

        Raises
        ------
        CompiledKuramotoRefusalError
            The observations do not satisfy the compiled program contract.
        """
        parsed: list[tuple[int, float, float, float, float]] = []
        for obs_idx, ph, om, q, lat in observations:
            if self._obs_count == 0:
                raise CompiledKuramotoRefusalError(
                    "observation obs_idx exceeds declared observation_channel_count"
                )
            idx = _non_negative_int(obs_idx, "obs_idx", self._obs_count - 1)
            parsed.append(
                (
                    idx,
                    _finite_number(ph, "phase_rad"),
                    _bounded_float(om, "omega_rad_s", -MAX_OMEGA_RAD_S, MAX_OMEGA_RAD_S),
                    _bounded_float(q, "quality", 0.0, 1.0),
                    _bounded_float(lat, "latency_s", 0.0, MAX_DELAY_S),
                )
            )
        for idx, ph, om, q, lat in parsed:
            proj = _wrap_tau(ph + om * lat)
            self._obs_slots[idx] = {
                "s": math.sin(proj),
                "c": math.cos(proj),
                "q": q,
                "w": om,
                "ph": ph,
                "lat": lat,
            }

    def reset(self) -> None:
        """Reset reference solver state back to ``t = 0``."""
        self._init_runtime_state()

    def _history_pair(
        self,
        edge: Mapping[str, Any],
        node_s: list[float],
        node_c: list[float],
        *,
        corrector: bool,
    ) -> tuple[float, float]:
        j = int(edge["src"])
        if edge["zero"]:
            return node_s[j], node_c[j]
        length = self._history_len
        k0 = int(edge["k0"])
        frac = float(edge["frac"])
        base = j * length
        if corrector and k0 == 0:
            s_prev = self._hist_sin[base + self._hist_head]
            c_prev = self._hist_cos[base + self._hist_head]
            return (1.0 - frac) * node_s[j] + frac * s_prev, (1.0 - frac) * node_c[
                j
            ] + frac * c_prev
        shift = k0 - 1 if corrector else k0
        s0 = (self._hist_head + length - shift) % length
        if frac == 0.0:
            return self._hist_sin[base + s0], self._hist_cos[base + s0]
        s1 = (self._hist_head + length - (shift + 1)) % length
        return (
            (1.0 - frac) * self._hist_sin[base + s0] + frac * self._hist_sin[base + s1],
            (1.0 - frac) * self._hist_cos[base + s0] + frac * self._hist_cos[base + s1],
        )

    def _drift(
        self,
        node_s: list[float],
        node_c: list[float],
        stim_s: list[float],
        stim_c: list[float],
        *,
        corrector: bool,
    ) -> list[float]:
        out = list(self._omega)
        for edge in self._edges:
            i = edge["dst"]
            si, ci = node_s[i], node_c[i]
            sj, cj = self._history_pair(edge, node_s, node_c, corrector=corrector)
            sin_d = sj * ci - cj * si
            cos_d = cj * ci + sj * si
            out[i] += edge["a"] * sin_d - edge["b"] * cos_d

        for link in self._stim_links:
            i = int(link["osc_idx"])
            m = int(link["stim_idx"])
            drive = self._stim_drives[m]
            if drive > 0.0:
                si, ci = node_s[i], node_c[i]
                prc = (1.0 - ci) if self._prc_kinds[i] == "type_i" else -si
                off = float(link.get("phase_offset_rad", 0.0))
                cos_stim = stim_c[m] * math.cos(off) + stim_s[m] * math.sin(off)
                out[i] += 2.0 * drive * float(link["gain_rad_s"]) * prc * cos_stim

        for link in self._obs_links:
            i = int(link["osc_idx"])
            slot = self._obs_slots[int(link["obs_idx"])]
            if slot["q"] > 0.0:
                si, ci = node_s[i], node_c[i]
                sin_obs = slot["s"] * ci - slot["c"] * si
                out[i] += float(link["weight_rad_s"]) * slot["q"] * sin_obs
        return out

    def step(self, n_steps: int = 1) -> dict[str, Any]:
        """Advance the pure-Python reference solver by ``n_steps``.

        Parameters
        ----------
        n_steps : int
            Positive step count in ``[1, 100_000]``.

        Returns
        -------
        dict[str, Any]
            Updated observable snapshot dictionary.

        Raises
        ------
        CompiledKuramotoRefusalError
            The requested step count is outside the permitted range.
        """
        steps = _non_negative_int(n_steps, "n_steps", 100_000)
        if steps < 1:
            raise CompiledKuramotoRefusalError("n_steps must be between 1 and 100000")
        dt = self._dt
        length = self._history_len
        for _ in range(steps):
            cur_s = [math.sin(th) for th in self._theta]
            cur_c = [math.cos(th) for th in self._theta]
            st_s = [math.sin(p) for p in self._stim_phases]
            st_c = [math.cos(p) for p in self._stim_phases]
            f_pred = self._drift(cur_s, cur_c, st_s, st_c, corrector=False)

            dw = [
                (self._sigma[i] * self._sqrt_dt * self._rng.next_normal())
                if self._sigma[i] > 0.0
                else 0.0
                for i in range(self._n)
            ]
            pred_th = [_wrap_tau(self._theta[i] + f_pred[i] * dt + dw[i]) for i in range(self._n)]
            pred_s = [math.sin(th) for th in pred_th]
            pred_c = [math.cos(th) for th in pred_th]

            self._stim_phases = [
                _wrap_tau(self._stim_phases[m] + self._stim_omegas[m] * dt)
                for m in range(len(self._stim_phases))
            ]
            st_s2 = [math.sin(p) for p in self._stim_phases]
            st_c2 = [math.cos(p) for p in self._stim_phases]
            for slot in self._obs_slots:
                if slot["q"] > 0.0 and slot["w"] != 0.0:
                    slot["ph"] = _wrap_tau(slot["ph"] + slot["w"] * dt)
                    proj = _wrap_tau(slot["ph"] + slot["w"] * slot["lat"])
                    slot["s"] = math.sin(proj)
                    slot["c"] = math.cos(proj)

            f_corr = self._drift(pred_s, pred_c, st_s2, st_c2, corrector=True)
            next_head = (self._hist_head + 1) % length
            for i in range(self._n):
                nxt = _wrap_tau(self._theta[i] + 0.5 * (f_pred[i] + f_corr[i]) * dt + dw[i])
                self._theta[i] = nxt
                s_val, c_val = math.sin(nxt), math.cos(nxt)
                cur_s[i] = s_val
                cur_c[i] = c_val
                self._hist_sin[i * length + next_head] = s_val
                self._hist_cos[i * length + next_head] = c_val
            self._hist_head = next_head

            if (
                self._program.get("plasticity_enabled")
                and float(self._program["plasticity_eta"]) > 0.0
            ):
                eta = float(self._program["plasticity_eta"])
                decay = float(self._program["plasticity_decay"])
                for edge in self._edges:
                    if not edge["plastic"]:
                        continue
                    i = edge["dst"]
                    sj, cj = self._history_pair(edge, cur_s, cur_c, corrector=False)
                    sin_d = sj * cur_c[i] - cj * cur_s[i]
                    cos_d = cj * cur_c[i] + sj * cur_s[i]
                    cos_p = edge["cos_g"] * cos_d + edge["sin_g"] * sin_d
                    new_k = max(
                        0.0,
                        min(MAX_COUPLING_RAD_S, edge["k"] + eta * (cos_p - decay * edge["k"]) * dt),
                    )
                    edge["k"] = new_k
                    edge["a"] = new_k * edge["cos_a0"]
                    edge["b"] = new_k * edge["sin_a0"]

            self._step_count += 1
            self._t_s = self._step_count * dt
            self._push_meta(self._subset_order(self._program["target_indices"])[0])
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        """Return the current observable snapshot dictionary.

        Returns
        -------
        dict[str, Any]
            Snapshot matching ``RustCompiledKuramoto.snapshot()``.
        """
        r_glob, psi_glob = self._subset_order(range(self._n))
        r_targ, psi_targ = self._subset_order(self._program["target_indices"])
        r_clus, _ = self._subset_order(self._program["cluster_indices"])
        if len(self._meta_ring) < 2:
            meta = 0.0
        else:
            mean_m = sum(self._meta_ring) / len(self._meta_ring)
            meta = sum((v - mean_m) ** 2 for v in self._meta_ring) / len(self._meta_ring)
        mean_k = sum(e["k"] for e in self._edges) / len(self._edges) if self._edges else 0.0
        active_obs = sum(1 for s in self._obs_slots if s["q"] > 0.0)
        rec_omegas: list[float] = []
        if self._program["objective"] == "phase_synchronisation":
            for m, base in enumerate(self._stim_omegas):
                trim = 1.5 * r_targ * math.sin(psi_targ + (math.pi / 2.0) - self._stim_phases[m])
                lo, hi = 0.5 * abs(base), 1.5 * abs(base)
                rec_omegas.append(
                    max(lo, min(hi, base + trim))
                    if base >= 0.0
                    else max(-hi, min(-lo, base + trim))
                )
        else:
            demand = max(0.0, min(1.0, r_clus / 0.20))
            m_len = len(self._stim_omegas)
            for m, base in enumerate(self._stim_omegas):
                target_psi = (
                    _wrap_tau(self._stim_phases[0] + math.tau * m / m_len) if m_len else 0.0
                )
                rec_omegas.append(base + 0.5 * demand * math.sin(target_psi - self._stim_phases[m]))

        return {
            "model_name": str(self._program["model_name"]),
            "model_version": str(self._program["model_version"]),
            "program_sha256": str(self._program["program_sha256"]),
            "calibrated": bool(self._program["calibrated"]),
            "illustrative": bool(self._program["illustrative"]),
            "theta": list(self._theta),
            "stimulus_phases": list(self._stim_phases),
            "t_s": self._t_s,
            "step_count": self._step_count,
            "r_global": r_glob,
            "psi_global": psi_glob,
            "r_target": r_targ,
            "r_cluster": r_clus,
            "metastability": meta,
            "mean_coupling_k": mean_k,
            "active_observations": active_obs,
            "recommended_carrier_omegas": rec_omegas,
        }

    def node_index_for_role(self, role: str) -> int | None:
        """Return the unique oscillator index declaring ``role``, or ``None`` if absent.

        Parameters
        ----------
        role : str
            Canonical closed-loop oscillator role (``"slow_oscillation"``, ``"theta"``,
            ``"gamma"``, or ``"respiratory"``).

        Returns
        -------
        int | None
            Zero-based oscillator index when declared, else ``None``.
        """
        for idx, entry in enumerate(self._node_roles):
            if entry == role:
                return idx
        return None
