# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Lazarus Engine

from __future__ import annotations

import importlib.util
import math
import sys
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import fluctara.coherencehealing.simulator as simulator_mod
from fluctara.coherencehealing.simulator import (
    CALIBRATION,
    K_BASE,
    K_DECAY,
    CoherenceHealingSimulator,
    HealingTarget,
    build_coupling_matrix,
    lcg_initial_phases,
)
from fluctara.scpn.parameters import build_knm_matrix

# SCPN calibration anchors as documented (docs/manual/theory/scpn.md): one-based layer labels.
DOCUMENTED_ANCHORS = {(1, 2): 0.302, (2, 3): 0.201, (3, 4): 0.252, (4, 5): 0.154}


def _eng() -> Any:
    return CoherenceHealingSimulator()


def test_coupling_matrix_is_symmetric_16x16() -> None:
    eng = _eng()
    k = eng.coupling_matrix
    assert k.shape == (16, 16)
    assert np.allclose(k, k.T)  # SCPN Knm is symmetric
    assert np.all(np.diag(k) == 0.0)  # no self-coupling


def test_calibration_anchors_sit_on_their_layer_pairs() -> None:
    """Layer Ln↔Lm's anchor is the zero-based entry (n-1, m-1) in both directions.

    Checked through the public builder and the simulator's matrix. One-based keys used
    to put L1↔L2 = 0.302 on L2↔L3 and every other anchor one layer higher.
    """
    for k in (build_coupling_matrix(), CoherenceHealingSimulator().coupling_matrix):
        for (low, high), value in DOCUMENTED_ANCHORS.items():
            assert k[low - 1, high - 1] == value
            assert k[high - 1, low - 1] == value


def test_layer_pair_above_the_last_anchor_keeps_the_decay_baseline() -> None:
    """L5↔L6 carries no anchor: its coupling is the distance-one decay value, not 0.154."""
    k = build_coupling_matrix()
    assert k[4, 5] == pytest.approx(K_BASE * math.exp(-K_DECAY))
    assert k[0, 1] != pytest.approx(K_BASE * math.exp(-K_DECAY))


def test_calibration_anchors_agree_with_the_canonical_parameters() -> None:
    """The healing model and the canonical SCPN matrix hold the same four anchors."""
    canonical = build_knm_matrix()
    k = build_coupling_matrix()
    assert len(CALIBRATION) == 4
    for i, j in CALIBRATION:
        assert k[i, j] == canonical[i][j]


def test_theurgic_mode_accelerates_healing() -> None:
    # The 16-layer Kuramoto system converges under its SCPN coupling; drive it
    # until Phi crosses the theurgic threshold and confirm the 1.75x healing
    # acceleration engages (the crown-jewel dynamic). Both the Python floor and
    # the Rust engine reach Phi > 0.99 from random phases within this budget.
    eng = _eng()
    session = eng.create_session(HealingTarget.WOUND_HEALING)
    result: dict[str, object] = {}
    for _ in range(3000):
        result = eng.update(0.01, 0.9)
        if session.theurgic_mode:
            break
    assert session.phi >= 0.95
    assert result["theurgic_mode"] is True
    # Beyond the non-theurgic ceiling (1 + 0.8*phi <= 1.8) once the multiplier hits.
    assert session.alpha_heal > 1.8


def test_update_advances_phi_toward_synchronisation() -> None:
    # A frozen engine — the Rust-path bug where _evolve_phases never stepped —
    # would leave Phi pinned at its initial value across every update. Driving
    # the loop must move Phi up toward coherence, on both the Rust and Python
    # paths.
    eng = _eng()
    session = eng.create_session(HealingTarget.IMMUNE_BOOST)
    eng.update(0.01, 0.9)
    phi_early = session.phi
    for _ in range(500):
        eng.update(0.01, 0.9)
    assert session.phi > phi_early


def test_create_session() -> None:
    eng = _eng()
    session = eng.create_session(HealingTarget.STRESS_REDUCTION)
    assert session.session_id is not None
    assert session.target == HealingTarget.STRESS_REDUCTION


def test_update_evolves_phases() -> None:
    eng = _eng()
    session = eng.create_session(HealingTarget.IMMUNE_BOOST)
    eng.update(0.01, 0.5)
    assert session.phi >= 0.0


def test_multiple_updates() -> None:
    eng = _eng()
    session = eng.create_session(HealingTarget.CELLULAR_REGENERATION)
    for _ in range(100):
        eng.update(0.01, 0.7)
    assert session.adaptation_count >= 0


def test_end_session() -> None:
    """Ending returns the actual simulation's summary and removes its live session state."""
    eng = _eng()
    session = eng.create_session(HealingTarget.WOUND_HEALING)
    for _ in range(50):
        eng.update(0.01, 0.6)
    summary = eng.end_session()
    assert summary["session_id"] == session.session_id
    assert summary["target"] == HealingTarget.WOUND_HEALING.value
    assert summary["duration_s"] >= 0.0
    assert math.isfinite(summary["final_phi"])
    assert summary["adaptation_count"] == session.adaptation_count
    assert eng.session is None
    assert eng.end_session() == {"error": "no session"}


def test_all_healing_targets() -> None:
    eng = _eng()
    for target in HealingTarget:
        session = eng.create_session(target)
        assert session.target == target
        eng.update(0.01, 0.5)
        eng.end_session()


def test_high_coherence_boosts_healing() -> None:
    eng = _eng()
    eng.create_session(HealingTarget.LONGEVITY)
    for _ in range(200):
        eng.update(0.01, 0.95)
    session = eng.session
    assert session is not None
    assert session.alpha_heal > 0


class TestLazarusOwnerScoping:
    """A session and its phase state are keyed by owner; a foreign or absent id
    folds into the same empty result the store returns for a missing owner, while
    ``owner=None`` keeps the single-session semantics the direct callers rely on."""

    def test_owner_session_visible_to_owner_only(self) -> None:
        eng = _eng()
        session = eng.create_session(HealingTarget.LONGEVITY, owner="alice")
        assert eng.session_of("alice") is session
        assert eng.session_of("mallory") is None
        # An owned session is not exposed through the default (owner=None) slot.
        assert eng.session_of(None) is None
        assert eng.session is None

    def test_default_slot_unchanged_for_direct_callers(self) -> None:
        eng = _eng()
        session = eng.create_session(HealingTarget.STRESS_REDUCTION)
        assert eng.session is session
        assert eng.session_of(None) is session
        # The unscoped session is invisible to a scoped caller (fail closed).
        assert eng.session_of("alice") is None

    def test_two_owners_have_independent_sessions(self) -> None:
        eng = _eng()
        eng.create_session(HealingTarget.IMMUNE_BOOST, owner="alice")
        eng.create_session(HealingTarget.COGNITIVE_ENHANCEMENT, owner="mallory")
        for _ in range(30):
            eng.update(0.01, 0.9, owner="alice")
        a = eng.session_of("alice")
        m = eng.session_of("mallory")
        assert a is not None and m is not None
        assert a.session_id != m.session_id
        assert a.target == HealingTarget.IMMUNE_BOOST
        # mallory's session was never updated, so its phi/markers stayed pristine.
        assert m.phi == 0.0
        assert m.epigenetic_markers == {}
        assert a.phi >= 0.0

    def test_update_foreign_folds_to_no_active_session(self) -> None:
        eng = _eng()
        eng.create_session(HealingTarget.WOUND_HEALING, owner="alice")
        before = eng.session_of("alice")
        assert before is not None and before.phi == 0.0
        result = eng.update(0.01, 0.9, owner="mallory")
        assert result == {"error": "no active session"}
        # alice's session is untouched by mallory's update.
        assert eng.session_of("alice").phi == 0.0

    def test_end_session_foreign_folds_to_no_session(self) -> None:
        eng = _eng()
        eng.create_session(HealingTarget.EMOTIONAL_BALANCE, owner="alice")
        result = eng.end_session(owner="mallory")
        assert result == {"error": "no session"}
        # alice's session survives a foreign stop.
        assert eng.session_of("alice") is not None

    def test_end_session_owner_scoped_removes_only_owner(self) -> None:
        eng = _eng()
        eng.create_session(HealingTarget.IMMUNE_BOOST, owner="alice")
        eng.create_session(HealingTarget.LONGEVITY, owner="mallory")
        summary = eng.end_session(owner="alice")
        assert summary["target"] == "immune_boost"
        assert eng.session_of("alice") is None
        # mallory's session is unaffected by alice ending hers.
        assert eng.session_of("mallory") is not None


class TestPersistencePrimitives:
    """The pure hooks persistence composes with — no database here."""

    def test_create_session_stamps_a_wall_clock_start(self) -> None:
        import time

        eng = _eng()
        before = time.time()
        session = eng.create_session(HealingTarget.LONGEVITY, owner="alice")
        assert before <= session.started_at_wall <= time.time()

    def test_phases_of_returns_the_owners_live_vector(self) -> None:
        eng = _eng()
        eng.create_session(HealingTarget.WOUND_HEALING, owner="alice")
        phases = eng.phases_of("alice")
        assert phases is not None
        assert phases.shape == (16,)
        # A foreign / absent owner has no vector.
        assert eng.phases_of("mallory") is None

    def test_restore_session_reseats_a_session_and_its_phases(self) -> None:
        source = _eng()
        original = source.create_session(HealingTarget.IMMUNE_BOOST, owner="alice")
        vector = source.phases_of("alice")
        assert vector is not None

        # A fresh engine (a "restarted" process) knows nothing until restored.
        fresh = _eng()
        assert fresh.session_of("alice") is None
        fresh.restore_session("alice", original, vector.copy())

        assert fresh.session_of("alice") is original
        restored_vector = fresh.phases_of("alice")
        assert restored_vector is not None
        assert np.array_equal(restored_vector, vector)

    def test_restored_session_continues_via_the_python_phase_law(self) -> None:
        # A hydrated session still evolves: an update advances from the restored
        # vector rather than erroring.
        source = _eng()
        original = source.create_session(HealingTarget.COGNITIVE_ENHANCEMENT, owner="alice")
        vector = source.phases_of("alice")
        assert vector is not None

        fresh = _eng()
        fresh.restore_session("alice", original, vector.copy())
        result = fresh.update(0.05, 0.5, owner="alice")
        assert "phi" in result
        assert "error" not in result

    def test_restore_session_validates_shape_and_finiteness(self) -> None:
        """Refuse wrong phase-vector lengths or non-finite radian values on hydration."""
        source = _eng()
        original = source.create_session(HealingTarget.LONGEVITY, owner="alice")
        fresh = _eng()
        with pytest.raises(ValueError, match="exactly 16 entries"):
            fresh.restore_session("alice", original, np.zeros(15))
        with pytest.raises(ValueError, match="finite radians"):
            fresh.restore_session("alice", original, np.array([math.nan] + [0.1] * 15))
        assert fresh.session_of("alice") is None


class TestModelIdentityAndRustParity:
    """Pin 256-entry K_nm equality, fail-closed native binding guard, and 500-step parity."""

    def test_full_256_entry_equality_with_canonical_scpn_matrix_and_dimension_guard(self) -> None:
        """Every entry of the 16x16 healing matrix equals the canonical SCPN matrix."""
        canonical = np.asarray(build_knm_matrix(), dtype=np.float64)
        healing = build_coupling_matrix(16)
        assert healing.shape == (16, 16)
        assert healing[0, 15] == 0.05
        assert healing[15, 0] == 0.05
        assert healing[4, 6] == 0.15
        assert healing[6, 4] == 0.15
        assert np.array_equal(healing, canonical)

        smaller = build_coupling_matrix(6)
        assert smaller.shape == (6, 6)
        assert smaller[0, 1] == 0.302
        assert smaller[3, 4] == 0.154

        smaller_three = build_coupling_matrix(3)
        assert smaller_three.shape == (3, 3)
        assert smaller_three[0, 1] == 0.302
        assert smaller_three[1, 2] == 0.201

    def test_native_extension_presence_matches_has_rust_flag_and_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Never silently fall back to Python when fluctara_engine is present."""
        spec_present = importlib.util.find_spec("fluctara_engine") is not None
        assert simulator_mod._HAS_RUST is spec_present
        if spec_present:
            import fluctara_engine

            rust_cls = getattr(fluctara_engine, "RustHealingKuramoto", None)
            assert callable(rust_cls)
            assert hasattr(rust_cls, "set_phases")

        real_find_spec = importlib.util.find_spec
        source_path = Path(simulator_mod.__file__).resolve()

        # Verify the module's import guard raises ImportError (rather than setting
        # _HAS_RUST = False) if an installed fluctara_engine lacks RustHealingKuramoto.
        probe_spec = importlib.util.spec_from_file_location(
            "_coherencehealing_import_guard_probe", source_path
        )
        assert probe_spec is not None and probe_spec.loader is not None
        probe_module = importlib.util.module_from_spec(probe_spec)
        fake_engine = types.ModuleType("fluctara_engine")
        monkeypatch.setitem(sys.modules, "fluctara_engine", fake_engine)
        monkeypatch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *args: (
                object() if name == "fluctara_engine" else real_find_spec(name, *args)
            ),
        )
        with pytest.raises(ImportError, match="RustHealingKuramoto"):
            probe_spec.loader.exec_module(probe_module)

        # Verify a stale fluctara_engine that ships RustHealingKuramoto without
        # set_phases also fails closed at import time naming the maturin rebuild.
        class _StaleRustHealingKuramoto:
            pass

        stale_engine = types.ModuleType("fluctara_engine")
        stale_engine.__dict__["RustHealingKuramoto"] = _StaleRustHealingKuramoto
        monkeypatch.setitem(sys.modules, "fluctara_engine", stale_engine)
        stale_spec = importlib.util.spec_from_file_location(
            "_coherencehealing_stale_guard_probe", source_path
        )
        assert stale_spec is not None and stale_spec.loader is not None
        stale_module = importlib.util.module_from_spec(stale_spec)
        monkeypatch.setitem(sys.modules, "_coherencehealing_stale_guard_probe", stale_module)
        with pytest.raises(
            ImportError,
            match=(
                "maturin develop --release --locked -m "
                "fluctara-rs/crates/fluctara-python/Cargo.toml"
            ),
        ):
            stale_spec.loader.exec_module(stale_module)

        absent_spec = importlib.util.spec_from_file_location(
            "_coherencehealing_absent_guard_probe", source_path
        )
        assert absent_spec is not None and absent_spec.loader is not None
        absent_module = importlib.util.module_from_spec(absent_spec)
        monkeypatch.setitem(sys.modules, "_coherencehealing_absent_guard_probe", absent_module)
        monkeypatch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *args: None if name == "fluctara_engine" else real_find_spec(name, *args),
        )
        absent_spec.loader.exec_module(absent_module)
        assert absent_module._HAS_RUST is False

    def test_pure_python_lcg_determinism_and_rust_500_step_parity(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Prove deterministic LCG seeding and 500-step trajectory parity with Rust."""
        # Pure-Python path is deterministic for a given owner across instances.
        monkeypatch.setattr(simulator_mod, "_HAS_RUST", False)
        py_a = CoherenceHealingSimulator()
        py_b = CoherenceHealingSimulator()
        py_a.create_session(HealingTarget.WOUND_HEALING, owner="parity-owner")
        py_b.create_session(HealingTarget.WOUND_HEALING, owner="parity-owner")
        phases_a0 = py_a.phases_of("parity-owner")
        phases_b0 = py_b.phases_of("parity-owner")
        assert phases_a0 is not None and phases_b0 is not None
        assert [float(x).hex() for x in phases_a0] == [float(x).hex() for x in phases_b0]

        if importlib.util.find_spec("fluctara_engine") is None:
            return
        import fluctara_engine

        rust_cls = getattr(fluctara_engine, "RustHealingKuramoto", None)
        assert callable(rust_cls)
        for seed in (0, 1, 42, CoherenceHealingSimulator._seed_for("parity-owner")):
            py_seed_phases = lcg_initial_phases(seed, 16)
            rust_seed_phases = rust_cls(seed=seed).phases()
            assert [float(x).hex() for x in py_seed_phases] == [
                float(x).hex() for x in rust_seed_phases
            ]

        monkeypatch.setattr(simulator_mod, "_HAS_RUST", True)
        rust_sim = CoherenceHealingSimulator()
        rust_sess = rust_sim.create_session(HealingTarget.WOUND_HEALING, owner="parity-owner")

        monkeypatch.setattr(simulator_mod, "_HAS_RUST", False)
        py_sim = CoherenceHealingSimulator()
        py_sess = py_sim.create_session(HealingTarget.WOUND_HEALING, owner="parity-owner")

        direct_rust = rust_cls(seed=CoherenceHealingSimulator._seed_for("parity-owner"))
        direct_rust.set_target_weights(
            [float(w) for w in simulator_mod.TARGET_WEIGHTS[HealingTarget.WOUND_HEALING]]
        )

        for _ in range(500):
            py_out = py_sim.update(0.01, 0.85, owner="parity-owner")
            rust_out = rust_sim.update(0.01, 0.85, owner="parity-owner")
            raw_step = direct_rust.step(0.01, 0.85)
            assert rust_out == py_out

            py_vec = py_sim.phases_of("parity-owner")
            rust_vec = rust_sim.phases_of("parity-owner")
            assert py_vec is not None and rust_vec is not None
            np.testing.assert_allclose(rust_vec, py_vec, rtol=0.0, atol=1e-12)
            np.testing.assert_allclose(raw_step["phases"], py_vec, rtol=0.0, atol=1e-12)
            assert math.isclose(rust_sess.phi, py_sess.phi, rel_tol=0.0, abs_tol=1e-12)
            assert math.isclose(
                rust_sess.alpha_heal, py_sess.alpha_heal, rel_tol=0.0, abs_tol=1e-12
            )
            assert rust_sess.theurgic_mode is py_sess.theurgic_mode
            assert math.isclose(
                rust_sess.vibrana_strength, py_sess.vibrana_strength, rel_tol=0.0, abs_tol=1e-12
            )
            py_coherences = [ls.coherence for ls in py_sess.layers]
            rust_coherences = [ls.coherence for ls in rust_sess.layers]
            np.testing.assert_allclose(rust_coherences, py_coherences, rtol=0.0, atol=1e-12)
            np.testing.assert_allclose(
                raw_step["layer_coherences"], py_coherences, rtol=0.0, atol=1e-12
            )
