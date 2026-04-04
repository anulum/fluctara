# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — New Module Unit Tests
"""Multi-angle unit tests for atlas, lazarus, vibrana, genus, WS handlers,
quota middleware, and pipeline orchestration wiring."""

from __future__ import annotations

import time

# ======================================================================
# BODY ATLAS
# ======================================================================


class TestBodyAtlasEngine:
    def setup_method(self):
        from fluctara.atlas.engine import BodyAtlasEngine

        self.engine = BodyAtlasEngine()

    def test_seven_chakras(self):
        chakras = self.engine.get_chakras()
        assert len(chakras) == 7

    def test_chakra_frequencies_ascending(self):
        chakras = self.engine.get_chakras()
        freqs = [c["frequency_hz"] for c in chakras]
        assert freqs == sorted(freqs), "Chakra frequencies should ascend root→crown"

    def test_chakra_all_have_scpn_mapping(self):
        chakras = self.engine.get_chakras()
        for ch in chakras:
            assert len(ch["scpn_layers"]) > 0
            assert all(1 <= layer <= 16 for layer in ch["scpn_layers"])

    def test_chakra_scpn_layers_cover_all_16(self):
        chakras = self.engine.get_chakras()
        all_layers = set()
        for ch in chakras:
            all_layers.update(ch["scpn_layers"])
        assert all_layers == set(range(1, 17)), f"Missing layers: {set(range(1, 17)) - all_layers}"

    def test_twelve_meridians(self):
        meridians = self.engine.get_meridians()
        assert len(meridians) == 12

    def test_meridian_yin_yang_balance(self):
        meridians = self.engine.get_meridians()
        yin = sum(1 for m in meridians if m["yin_yang"] == "yin")
        yang = sum(1 for m in meridians if m["yin_yang"] == "yang")
        assert yin == yang == 6

    def test_meridian_peak_hours_cover_24h(self):
        meridians = self.engine.get_meridians()
        hours = set()
        for m in meridians:
            start, end = m["peak_hour_start"], m["peak_hour_end"]
            if start < end:
                hours.update(range(start, end))
            else:
                hours.update(range(start, 24))
                hours.update(range(0, end))
        assert len(hours) == 24

    def test_acupoints_all_have_required_fields(self):
        points = self.engine.get_acupoints()
        assert len(points) >= 10
        for p in points:
            assert "point_id" in p
            assert "name" in p
            assert "location" in p
            assert "indication" in p
            assert "meridian" in p

    def test_acupoints_filter_by_meridian(self):
        li_points = self.engine.get_acupoints("LI")
        assert all(p["meridian"] == "LI" for p in li_points)
        assert len(li_points) >= 1

    def test_scpn_layer_to_chakra_root(self):
        ch = self.engine.scpn_layer_to_chakra(1)
        assert ch is not None
        assert ch["name"] == "Root"

    def test_scpn_layer_to_chakra_crown(self):
        ch = self.engine.scpn_layer_to_chakra(16)
        assert ch is not None
        assert ch["name"] == "Crown"

    def test_scpn_layer_invalid(self):
        assert self.engine.scpn_layer_to_chakra(99) is None

    def test_active_meridian_noon(self):
        m = self.engine.active_meridian_for_hour(12)
        assert m is not None
        assert m["name"] == "Heart"

    def test_active_meridian_midnight(self):
        m = self.engine.active_meridian_for_hour(0)
        assert m is not None


# ======================================================================
# LAZARUS ENGINE
# ======================================================================


class TestLazarusEngine:
    def setup_method(self):
        from fluctara.lazarus.engine import LazarusEngine

        self.engine = LazarusEngine()

    def test_create_session(self):
        s = self.engine.create_session("stress_reduction")
        assert s.session_id
        assert s.target.value == "stress_reduction"
        assert s.phi == 0.0

    def test_update_produces_valid_phi(self):
        self.engine.create_session()
        result = self.engine.update(0.01, 0.0)
        assert 0.0 <= result["phi"] <= 1.0
        assert result["alpha_heal"] >= 1.0

    def test_update_100_steps_phi_evolves(self):
        self.engine.create_session()
        phis = []
        for _ in range(100):
            r = self.engine.update(0.05, 0.5)
            phis.append(r["phi"])
        # Phi should change over time (not stuck at 0)
        assert max(phis) > min(phis) or max(phis) > 0.01

    def test_phi_bounded_zero_to_one(self):
        self.engine.create_session()
        for _ in range(50):
            r = self.engine.update(0.05, 0.8)
            assert 0.0 <= r["phi"] <= 1.0

    def test_end_session_summary(self):
        self.engine.create_session("immune_boost")
        for _ in range(10):
            self.engine.update(0.01, 0.3)
        summary = self.engine.end_session()
        assert "final_phi" in summary
        assert "duration_s" in summary
        assert summary["target"] == "immune_boost"

    def test_coupling_matrix_symmetric(self):
        K = self.engine.coupling_matrix
        for i in range(16):
            for j in range(16):
                assert abs(K[i, j] - K[j, i]) < 1e-10

    def test_coupling_matrix_zero_diagonal(self):
        K = self.engine.coupling_matrix
        for i in range(16):
            assert K[i, i] == 0.0

    def test_all_healing_targets(self):
        from fluctara.lazarus.engine import HealingTarget

        for target in HealingTarget:
            s = self.engine.create_session(target.value)
            assert s.target == target
            r = self.engine.update(0.01, 0.5)
            assert "phi" in r


# ======================================================================
# VIBRANA ENGINE
# ======================================================================


class TestVIBRANAEngine:
    def setup_method(self):
        from fluctara.vibrana.engine import VIBRANAEngine

        self.engine = VIBRANAEngine()

    def test_photosensitivity_clamp_at_15hz(self):
        result = self.engine.sync_with_entrainment(40.0, 0.5)
        assert result["visual_frequency"] <= 15.0
        assert result["clamped"] is True

    def test_no_clamp_below_15hz(self):
        result = self.engine.sync_with_entrainment(10.0, 0.5)
        assert abs(result["visual_frequency"] - 10.0) < 0.01
        assert result["clamped"] is False

    def test_field_strength_scales_with_coherence(self):
        r_low = self.engine.sync_with_entrainment(10.0, 0.1)
        r_high = self.engine.sync_with_entrainment(10.0, 0.9)
        assert r_high["field_strength"] > r_low["field_strength"]

    def test_thirteen_fold_has_13_points(self):
        result = self.engine.calculate_geometry("thirteen_fold")
        assert len(result["points"]) == 13

    def test_flower_of_life_7_circles(self):
        result = self.engine.calculate_geometry("flower_of_life")
        assert len(result["circles"]) == 7

    def test_torus_has_points(self):
        result = self.engine.calculate_geometry("torus")
        assert len(result["points"]) > 100

    def test_all_geometry_patterns(self):
        from fluctara.vibrana.engine import GeometryPattern

        for pattern in GeometryPattern:
            result = self.engine.calculate_geometry(pattern.value)
            assert "pattern" in result

    def test_all_modes_have_frequencies(self):
        from fluctara.vibrana.engine import MODE_FREQUENCIES, VIBRANAMode

        for mode in VIBRANAMode:
            assert mode in MODE_FREQUENCIES
            freqs = MODE_FREQUENCIES[mode]
            assert freqs["base"] > 0
            assert freqs["harmonic"] > 0

    def test_session_start_stop(self):
        self.engine.start_session()
        assert self.engine.state.is_active
        summary = self.engine.stop_session()
        assert "duration_s" in summary
        assert not self.engine.state.is_active


# ======================================================================
# QUOTA MANAGER
# ======================================================================


class TestQuotaManager:
    def test_import(self):
        from fluctara.middleware.quota_manager import QuotaManagerMiddleware

        assert QuotaManagerMiddleware is not None

    def test_tier_quotas_all_tiers(self):
        from fluctara.middleware.quota_manager import TIER_QUOTAS

        for tier in ("free", "premium", "pro", "enterprise"):
            assert tier in TIER_QUOTAS
            assert TIER_QUOTAS[tier] > 0

    def test_resource_quotas_escalate(self):
        from fluctara.middleware.quota_manager import RESOURCE_QUOTAS

        for resource in ("audio_generations", "exports", "sessions"):
            free = RESOURCE_QUOTAS["free"][resource]
            premium = RESOURCE_QUOTAS["premium"][resource]
            pro = RESOURCE_QUOTAS["pro"][resource]
            enterprise = RESOURCE_QUOTAS["enterprise"][resource]
            assert free < premium < pro < enterprise

    def test_resource_paths_mapped(self):
        from fluctara.middleware.quota_manager import RESOURCE_PATHS

        assert "/api/v1/audio/" in RESOURCE_PATHS
        assert "/api/v1/sessions" in RESOURCE_PATHS


# ======================================================================
# PIPELINE ORCHESTRATOR WIRING
# ======================================================================


class TestPipelineWiring:
    def test_orchestrator_all_subsystem_slots(self):
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        # Should have slots for all subsystems
        for attr in (
            "_evs",
            "_bio",
            "_entrainment",
            "_coordinator",
            "_recommender",
            "_device_manager",
            "_session_store",
            "_outcome_tracker",
            "_lazarus",
            "_vibrana",
            "_atlas",
            "_temporal",
            "_sleep",
            "_wellnessai",
            "_predictive",
            "_voiceai",
            "_gamification",
            "_spaceweather",
            "_cgm",
        ):
            assert hasattr(orch, attr), f"Missing subsystem slot: {attr}"

    def test_configure_sets_all(self):
        from fluctara.sessions.orchestrator import SessionOrchestrator

        orch = SessionOrchestrator()
        dummy = object()
        orch.configure(
            lazarus=dummy,
            vibrana=dummy,
            atlas=dummy,
            temporal=dummy,
            sleep=dummy,
            wellnessai=dummy,
            predictive=dummy,
            voiceai=dummy,
            gamification=dummy,
            spaceweather=dummy,
            cgm=dummy,
        )
        assert orch._lazarus is dummy
        assert orch._gamification is dummy
        assert orch._spaceweather is dummy
        assert orch._cgm is dummy

    def test_api_lazy_init_wires_subsystems(self):
        # Reset global
        import fluctara.api.v1.orchestrator as mod
        from fluctara.api.v1.orchestrator import _lazy_orchestrator

        mod._orchestrator = None
        orch = _lazy_orchestrator()
        assert orch._lazarus is not None
        assert orch._vibrana is not None
        assert orch._atlas is not None
        assert orch._temporal is not None
        assert orch._voiceai is not None
        assert orch._spaceweather is not None
        assert orch._cgm is not None
        # Reset for other tests
        mod._orchestrator = None

    def test_voiceai_in_protocol_selection(self):
        """VoiceAI digital twin should bias protocol selection."""
        from fluctara.sessions.orchestrator import SessionOrchestrator
        from fluctara.voiceai.engine import VoiceAIEngine

        orch = SessionOrchestrator()
        vai = VoiceAIEngine()
        vai.update_twin("default", stress=0.9)  # high stress → relax protocol
        orch.configure(voiceai=vai)

        # No explicit protocol, no outcome history
        orch._config = type("C", (), {"protocol_id": None, "goal": None})()
        orch._select_protocol()
        assert orch._protocol_id is not None
        assert (
            "stress" in orch._protocol_id
            or "calm" in orch._protocol_id
            or "relax" in orch._protocol_id
        )

    def test_telemetry_includes_lazarus_vibrana(self):
        """Tick telemetry should include lazarus and vibrana data."""
        from fluctara.lazarus.engine import LazarusEngine
        from fluctara.sessions.models import SessionState
        from fluctara.sessions.orchestrator import SessionOrchestrator
        from fluctara.vibrana.engine import VIBRANAEngine

        orch = SessionOrchestrator()
        laz = LazarusEngine()
        laz.create_session("stress_reduction")
        orch.configure(lazarus=laz, vibrana=VIBRANAEngine())
        orch._state = SessionState.ENTRAINING
        orch._session_id = "wire_test"
        orch._start_time = time.monotonic()
        orch._entraining_start = time.monotonic()
        orch._config = type("C", (), {"target_duration_s": 9999, "cooldown_s": 30})()

        event = orch._tick_entraining({"coherence": 0.7})
        assert "lazarus" in event
        assert "vibrana" in event
        assert event["lazarus"]["phi"] >= 0.0
        assert event["vibrana"]["visual_frequency"] <= 15.0


# ======================================================================
# BREATH PACER ENGINE
# ======================================================================


class TestBreathPacerEngine:
    def setup_method(self):
        from fluctara.protocols.breath_pacer import BreathPacerEngine

        self.engine = BreathPacerEngine()

    def test_patterns_include_coherence(self):
        patterns = self.engine.get_patterns()
        assert "coherence" in patterns
        assert patterns["coherence"]["freq_hz"] == 0.1

    def test_all_patterns_have_timings(self):
        for _name, p in self.engine.get_patterns().items():
            assert "timings" in p
            assert len(p["timings"]) == 4
            assert p["freq_hz"] > 0

    def test_session_create_returns_timings(self):
        s = self.engine.create_session("coherence", 5)
        assert s.session_id
        assert len(s.timings) == 4
        assert s.duration_s == 300.0

    def test_phase_cycle_inhale_exhale(self):
        s = self.engine.create_session("coherence", 1)
        phase = self.engine.get_phase(s.session_id)
        assert phase["phase"] in ("inhale", "exhale", "hold_in", "hold_out", "idle", "complete")

    def test_hrv_coherence_computed(self):
        s = self.engine.create_session("coherence")
        rr = [800.0, 810.0, 795.0, 820.0, 805.0]
        coherence = self.engine.add_hrv(s.session_id, rr)
        assert 0.0 <= coherence <= 1.0

    def test_stop_session_summary(self):
        s = self.engine.create_session("box")
        self.engine.add_hrv(s.session_id, [800.0, 810.0, 795.0])
        summary = self.engine.stop_session(s.session_id)
        assert "coherence_avg" in summary
        assert "cycles" in summary
        assert "level" in summary

    def test_resonance_test_workflow(self):
        test = self.engine.start_resonance_test()
        assert len(test.frequencies) == 6
        rr = [800.0, 810.0, 795.0, 820.0]
        result = self.engine.add_resonance_hrv(test.test_id, rr)
        assert "frequency" in result
        advance = self.engine.advance_resonance_test(test.test_id)
        assert "complete" in advance

    def test_user_resonance_persistence(self):
        self.engine.set_user_resonance("user1", 0.08)
        assert abs(self.engine.get_user_resonance("user1") - 0.08) < 0.001

    def test_user_resonance_clamp(self):
        self.engine.set_user_resonance("user1", 0.01)  # below min
        assert self.engine.get_user_resonance("user1") >= 0.04
        self.engine.set_user_resonance("user1", 0.5)  # above max
        assert self.engine.get_user_resonance("user1") <= 0.15
