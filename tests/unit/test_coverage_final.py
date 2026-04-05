# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Final Coverage Tests
# License: GNU AGPL v3 | Commercial licensing available
"""Unit tests targeting specific uncovered lines across engine modules."""

from __future__ import annotations

import sys
import types
from unittest.mock import patch

import numpy as np

# ---------------------------------------------------------------------------
# 1. protocols/engine.py — envelope edge cases, tinnitus branches
# ---------------------------------------------------------------------------


class TestClinicalProtocolEngineEdgeCases:
    def _engine(self):
        from fluctara.protocols.engine import ClinicalProtocolEngine

        return ClinicalProtocolEngine(sample_rate=4410)

    def test_envelope_ramp_exactly_half(self):
        """Ramp length equals exactly n//2 — boundary of the guard condition."""
        eng = self._engine()
        # n=100, ramp_s such that ramp = 50 = n//2 => guard fails (not < n//2)
        env = eng._envelope(100, 100 / 4410)
        # With ramp ~ 0.0227s => ramp samples ~ 100 which is > n//2=50, so no ramp
        assert env[0] == 1.0

    def test_generate_gamma_with_all_flags(self):
        """Exercise binaural + isochronic + ramp together."""
        from fluctara.protocols.engine import GammaConfig

        cfg = GammaConfig(
            include_binaural=True,
            include_isochronic=True,
            ramp_seconds=0.5,
            session_duration_minutes=1,
        )
        eng = self._engine()
        result = eng.generate_gamma(0.5, config=cfg)
        assert result["channels"] == 2
        assert "peak_l" in result
        assert "peak_r" in result

    def test_generate_tinnitus_neuromodulation_branch(self):
        """Neuromodulation protocol: neither notched_music nor masking."""
        from fluctara.protocols.engine import TinnitusConfig, TinnitusProtocol

        cfg = TinnitusConfig(protocol=TinnitusProtocol.NEUROMODULATION)
        eng = self._engine()
        result = eng.generate_tinnitus(0.5, config=cfg)
        assert result["protocol"] == "neuromodulation"
        # No notch_hz or masking_level keys
        assert "notch_hz" not in result
        assert "masking_level" not in result

    def test_generate_tinnitus_residual_inhibition_branch(self):
        """Residual inhibition: also neither notched nor masking."""
        from fluctara.protocols.engine import TinnitusConfig, TinnitusProtocol

        cfg = TinnitusConfig(protocol=TinnitusProtocol.RESIDUAL_INHIBITION)
        eng = self._engine()
        result = eng.generate_tinnitus(0.5, config=cfg)
        assert result["protocol"] == "residual_inhibition"
        assert "notch_hz" not in result

    def test_vagus_anti_inflammatory_mode(self):
        from fluctara.protocols.engine import VagusConfig, VagusMode

        cfg = VagusConfig(mode=VagusMode.ANTI_INFLAMMATORY)
        eng = self._engine()
        result = eng.generate_vagus(0.5, config=cfg)
        assert result["mode"] == "anti_inflammatory"

    def test_vagus_anti_stress_mode(self):
        from fluctara.protocols.engine import VagusConfig, VagusMode

        cfg = VagusConfig(mode=VagusMode.ANTI_STRESS)
        eng = self._engine()
        result = eng.generate_vagus(0.5, config=cfg)
        assert result["mode"] == "anti_stress"


# ---------------------------------------------------------------------------
# 2. audio/engine.py — mix method (lines 131-137) via Rust mock
# ---------------------------------------------------------------------------


class TestAudioEngineMixMocked:
    """Cover the mix() method by mocking the Rust extension."""

    def _mock_rust_and_import(self):
        """Inject a fake fluctara_engine module so AudioEngine.__init__ succeeds."""
        fake_mod = types.ModuleType("fluctara_engine")

        class FakeBinaural:
            def __init__(self, sr):
                self.sr = sr

            def generate(self, *a):
                n = a[-1]
                return ([0.0] * n, [0.0] * n)

        class FakeIsochronic:
            def __init__(self, sr):
                pass

            def generate(self, *a):
                return [0.0] * a[-1]

        class FakeSpatial:
            def __init__(self, sr):
                pass

            def spatialize(self, mono, *a):
                return (mono, mono)

        class FakeNoise:
            def __init__(self, seed):
                pass

            def generate(self, color, amp, n):
                return [0.0] * n

        class FakeMixer:
            def __init__(self, carriers, sr, master_amp, ramp_s):
                self._n_carriers = len(carriers)

            def generate(self, n):
                return ([0.1] * n, [0.2] * n)

        fake_mod.RustBinauralGenerator = FakeBinaural
        fake_mod.RustIsochronicGenerator = FakeIsochronic
        fake_mod.RustSpatialProcessor = FakeSpatial
        fake_mod.RustNoiseGenerator = FakeNoise
        fake_mod.RustMultiCarrierMixer = FakeMixer

        return fake_mod

    def test_mix_returns_stereo_arrays(self):
        fake = self._mock_rust_and_import()
        with patch.dict(sys.modules, {"fluctara_engine": fake}):
            # Re-import to pick up patched module
            from fluctara.audio import engine as ae_mod

            # Patch the module-level flag and classes
            orig_has = ae_mod._HAS_RUST
            ae_mod._HAS_RUST = True
            ae_mod.RustBinauralGenerator = fake.RustBinauralGenerator
            ae_mod.RustIsochronicGenerator = fake.RustIsochronicGenerator
            ae_mod.RustSpatialProcessor = fake.RustSpatialProcessor
            ae_mod.RustMultiCarrierMixer = fake.RustMultiCarrierMixer
            try:
                from fluctara.audio.engine import AudioEngine, MixerParams

                eng = AudioEngine(sample_rate=8000)
                params = MixerParams(
                    carriers=[{"carrier_hz": 200, "beat_hz": 10}],
                    master_amplitude=0.8,
                    ramp_seconds=1.0,
                )
                left, right = eng.mix(params, duration_s=0.5)
                assert isinstance(left, np.ndarray)
                assert isinstance(right, np.ndarray)
                assert left.dtype == np.float32
                assert len(left) == 4000  # 0.5s * 8000
            finally:
                ae_mod._HAS_RUST = orig_has


# ---------------------------------------------------------------------------
# 3. voiceai/engine.py — soundscape "ocean" branch, analyze_voice None path
# ---------------------------------------------------------------------------


class TestVoiceAIEngineGaps:
    def _engine(self):
        from fluctara.voiceai.engine import VoiceAIEngine

        return VoiceAIEngine(sample_rate=8000)

    def test_generate_soundscape_ocean(self):
        from fluctara.voiceai.engine import SoundscapeConfig

        cfg = SoundscapeConfig(soundscape_type="ocean", intensity=0.4)
        result = self._engine().generate_soundscape(cfg)
        assert result["soundscape_type"] == "ocean"

    def test_generate_soundscape_forest(self):
        """Forest type: falls through to default noise path (no spectral shaping)."""
        from fluctara.voiceai.engine import SoundscapeConfig

        cfg = SoundscapeConfig(soundscape_type="forest", intensity=0.3)
        result = self._engine().generate_soundscape(cfg)
        assert result["soundscape_type"] == "forest"

    def test_analyze_voice_none_samples(self):
        """When audio_samples is None, returns defaults."""
        eng = self._engine()
        result = eng.analyze_voice(audio_samples=None, user_id="test")
        assert result.pitch_mean_hz == 120.0
        assert result.mood_estimate == "neutral"

    def test_analyze_voice_empty_list(self):
        """Empty list also triggers default branch."""
        eng = self._engine()
        result = eng.analyze_voice(audio_samples=[], user_id="test")
        assert result.pitch_mean_hz == 120.0

    def test_analyze_voice_too_short(self):
        """Fewer than 100 samples triggers default branch."""
        eng = self._engine()
        result = eng.analyze_voice(audio_samples=[0.1] * 50, user_id="test")
        assert result.pitch_mean_hz == 120.0

    def test_generate_soundscape_with_binaural(self):
        from fluctara.voiceai.engine import SoundscapeConfig

        cfg = SoundscapeConfig(soundscape_type="rain", binaural_hz=10.0)
        result = self._engine().generate_soundscape(cfg)
        assert result["binaural_hz"] == 10.0


# ---------------------------------------------------------------------------
# 4. community/engine.py — unfollow_user follower profile decrement (lines 511-515)
# ---------------------------------------------------------------------------


class TestCommunityEngineUnfollowDecrement:
    def _engine(self):
        from fluctara.community.engine import CommunityManager

        return CommunityManager()

    def test_unfollow_decrements_follower_following_count(self):
        """Cover lines 512-514: follower_id in _profiles."""
        cm = self._engine()
        cm.create_profile("follower", "Follower")
        cm.create_profile("target", "Target")
        cm.follow_user("follower", "target")
        assert cm.get_profile("follower")["following"] == 1
        assert cm.get_profile("target")["followers"] == 1

        result = cm.unfollow_user("follower", "target")
        assert result == {"unfollowed": "target"}
        assert cm.get_profile("follower")["following"] == 0
        assert cm.get_profile("target")["followers"] == 0

    def test_unfollow_clamps_to_zero(self):
        """Double-unfollow shouldn't go negative (max(0, ...) guard)."""
        cm = self._engine()
        cm.create_profile("a", "A")
        cm.create_profile("b", "B")
        cm.unfollow_user("a", "b")  # never followed
        assert cm.get_profile("a")["following"] == 0
        assert cm.get_profile("b")["followers"] == 0

    def test_unfollow_without_profiles(self):
        """Unfollow when neither user has a profile — no crash."""
        cm = self._engine()
        result = cm.unfollow_user("ghost1", "ghost2")
        assert result == {"unfollowed": "ghost2"}

    def test_get_experts(self):
        cm = self._engine()
        cm.create_profile("e1", "Expert1", {"specialties": ["meditation"]})
        cm._profiles["e1"].role = "expert"
        cm.create_profile("p1", "Practitioner1")
        cm._profiles["p1"].role = "practitioner"
        cm.create_profile("m1", "Member1")
        experts = cm.get_experts()
        assert len(experts) == 2
        # Sorted by followers descending
        assert experts[0]["role"] in ("expert", "practitioner")


# ---------------------------------------------------------------------------
# 5. collab/engine.py — get_notification_pref default path (line 321)
# ---------------------------------------------------------------------------


class TestCollabEngineNotifPrefDefault:
    def _engine(self):
        from fluctara.collab.engine import CollabEngine

        return CollabEngine()

    def test_get_notification_pref_returns_default_when_unset(self):
        """Line 321: no pref stored => return default NotificationPref."""
        eng = self._engine()
        result = eng.get_notification_pref("user_x", "channel_y")
        assert result["user_id"] == "user_x"
        assert result["channel_id"] == "channel_y"
        assert result["level"] == "all"
        assert result["muted_until"] is None

    def test_list_presence_filtered(self):
        """Cover list_presence with user_ids filter (lines 273-274)."""
        eng = self._engine()
        eng.update_presence("u1", "online")
        eng.update_presence("u2", "away")
        eng.update_presence("u3", "dnd")
        result = eng.list_presence(user_ids=["u1", "u3"])
        assert len(result) == 2
        ids = {p["user_id"] for p in result}
        assert ids == {"u1", "u3"}

    def test_list_presence_all(self):
        eng = self._engine()
        eng.update_presence("u1", "online")
        result = eng.list_presence()
        assert len(result) >= 1

    def test_remove_reaction_clears_empty_key(self):
        """Cover line 213-214: emoji entry deleted when last user removed."""
        eng = self._engine()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "test")
        eng.add_reaction(msg.message_id, "u1", "+1")
        result = eng.remove_reaction(msg.message_id, "u1", "+1")
        assert "+1" not in result["reactions"]

    def test_search_messages_channel_filter(self):
        """Cover line 243: channel_id filter in search."""
        eng = self._engine()
        ch1 = eng.create_channel("a", "public", "u1")
        ch2 = eng.create_channel("b", "public", "u1")
        eng.send_message(ch1.channel_id, "u1", "keyword here")
        eng.send_message(ch2.channel_id, "u1", "keyword there")
        results = eng.search_messages("keyword", channel_id=ch1.channel_id)
        assert len(results) == 1
        assert results[0]["channel_id"] == ch1.channel_id


# ---------------------------------------------------------------------------
# 6. reporting/engine.py — get_submission (lines 298-299)
# ---------------------------------------------------------------------------


class TestReportingEngineGetSubmission:
    def _engine(self):
        from fluctara.reporting.engine import ReportingEngine

        return ReportingEngine()

    def test_get_submission_exists(self):
        eng = self._engine()
        report = eng.generate_report("soc2")
        sub = eng.create_submission(report.report_id, "SEC", notes="Annual audit")
        result = eng.get_submission(sub.submission_id)
        assert result is not None
        assert result["authority"] == "SEC"
        assert result["notes"] == "Annual audit"
        assert result["status"] == "draft"

    def test_get_submission_nonexistent(self):
        eng = self._engine()
        assert eng.get_submission("no-such-id") is None

    def test_dashboard_metrics_empty(self):
        """Dashboard with no data at all."""
        eng = self._engine()
        m = eng.dashboard_metrics()
        assert m["total_reports"] == 0
        assert m["pass_rate"] == 0.0
        assert m["pending_submissions"] == 0

    def test_dashboard_metrics_counts_pending_submissions(self):
        """Pending submissions include draft, submitted, under_review."""
        eng = self._engine()
        r = eng.generate_report("soc2")
        s1 = eng.create_submission(r.report_id, "SEC")
        eng.submit(s1.submission_id)
        s2 = eng.create_submission(r.report_id, "FDA")
        eng.update_submission_status(s2.submission_id, "under_review")
        _ = eng.create_submission(r.report_id, "EMA")  # stays draft
        m = eng.dashboard_metrics()
        assert m["pending_submissions"] == 3

    def test_list_schedules_filtered(self):
        eng = self._engine()
        eng.create_schedule("soc2", "monthly", "t1")
        eng.create_schedule("hipaa", "weekly", "t2")
        result = eng.list_schedules(tenant_id="t1")
        assert len(result) == 1
        assert result[0]["tenant_id"] == "t1"

    def test_generate_data_residency_report(self):
        eng = self._engine()
        r = eng.generate_report("data_residency", tenant_id="eu-west")
        assert r.report_type == "data_residency"
        assert len(r.checks) == 3

    def test_generate_custom_report_no_rules(self):
        eng = self._engine()
        r = eng.generate_report("custom", title="Custom Audit")
        assert r.title == "Custom Audit"
        assert len(r.checks) == 0
        assert r.summary["pass_rate"] == 0.0


# ---------------------------------------------------------------------------
# 7. group_session.py — chat empty text error (line 130), join error paths
# ---------------------------------------------------------------------------


class TestGroupSessionWSHandlerEdgeCases:
    """Unit-level tests for the group session WS handler logic gaps.

    These target lines 130 (empty chat text) and the finally block (179-189).
    The finally block is inherently exercised when the WS disconnects, which
    is tested in the integration file. Here we test the evs_update error
    paths and join validation.
    """

    def test_group_session_manager_join_ended_room(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        room = mgr.create_room("host1")
        mgr.join_room(room.room_id, "host1", "Host")
        mgr.end_room(room.room_id)
        assert mgr.join_room(room.room_id, "u2", "User") is False

    def test_group_session_manager_join_full_room(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        room = mgr.create_room("host1", max_participants=1)
        mgr.join_room(room.room_id, "host1", "Host")
        assert mgr.join_room(room.room_id, "u2", "User") is False

    def test_group_session_manager_join_duplicate(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        room = mgr.create_room("host1")
        mgr.join_room(room.room_id, "host1", "Host")
        assert mgr.join_room(room.room_id, "host1", "Host") is False

    def test_evs_update_nonexistent_room(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        assert mgr.update_evs("no-room", "u1", 0.5) is False

    def test_evs_update_nonexistent_user(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        room = mgr.create_room("host1")
        assert mgr.update_evs(room.room_id, "nobody", 0.5) is False

    def test_group_evs_avg_no_scores(self):
        from fluctara.sessions.group import GroupSessionManager

        mgr = GroupSessionManager()
        room = mgr.create_room("host1")
        mgr.join_room(room.room_id, "host1", "Host")
        assert mgr.group_evs_avg(room.room_id) is None


# ---------------------------------------------------------------------------
# 8. notifications/engine.py — evaluate_rules, alert conditions, preferences
# ---------------------------------------------------------------------------


class TestNotificationEngineRulesAndPreferences:
    def _engine(self):
        from fluctara.notifications.engine import NotificationEngine

        return NotificationEngine()

    def test_evaluate_rules_fires_matching_rule(self):
        eng = self._engine()
        eng.create_rule(
            name="High Stress",
            user_id="u1",
            conditions=[{"metric": "stress", "operator": "gt", "threshold": 0.7}],
            template_id="system_alert",
        )
        fired = eng.evaluate_rules("u1", {"stress": 0.9})
        assert len(fired) == 1
        assert fired[0].user_id == "u1"
        assert fired[0].category == "alert"

    def test_evaluate_rules_no_match(self):
        eng = self._engine()
        eng.create_rule(
            name="High Stress",
            user_id="u1",
            conditions=[{"metric": "stress", "operator": "gt", "threshold": 0.7}],
            template_id="system_alert",
        )
        fired = eng.evaluate_rules("u1", {"stress": 0.3})
        assert len(fired) == 0

    def test_evaluate_rules_cooldown(self):
        """Rule should not fire twice within cooldown period."""
        eng = self._engine()
        eng.create_rule(
            name="Alert",
            user_id="u1",
            conditions=[{"metric": "hr", "operator": "gte", "threshold": 100}],
            template_id="system_alert",
            cooldown_seconds=600,
        )
        fired1 = eng.evaluate_rules("u1", {"hr": 120})
        assert len(fired1) == 1
        # Second call within cooldown => should not fire
        fired2 = eng.evaluate_rules("u1", {"hr": 120})
        assert len(fired2) == 0

    def test_evaluate_rules_metric_missing(self):
        """Condition with missing metric => condition fails."""
        eng = self._engine()
        eng.create_rule(
            name="Missing",
            user_id="u1",
            conditions=[{"metric": "nonexistent", "operator": "gt", "threshold": 0}],
            template_id="system_alert",
        )
        fired = eng.evaluate_rules("u1", {"stress": 0.9})
        assert len(fired) == 0

    def test_evaluate_rules_inactive_rule(self):
        """Inactive rules are skipped."""
        eng = self._engine()
        rule = eng.create_rule(
            name="Inactive",
            user_id="u1",
            conditions=[{"metric": "stress", "operator": "gt", "threshold": 0}],
            template_id="system_alert",
        )
        rule.active = False
        fired = eng.evaluate_rules("u1", {"stress": 1.0})
        assert len(fired) == 0

    def test_evaluate_rules_wrong_user(self):
        """Rules for user u1 should not fire for user u2."""
        eng = self._engine()
        eng.create_rule(
            name="u1 rule",
            user_id="u1",
            conditions=[{"metric": "stress", "operator": "gt", "threshold": 0}],
            template_id="system_alert",
        )
        fired = eng.evaluate_rules("u2", {"stress": 1.0})
        assert len(fired) == 0

    def test_check_condition_all_operators(self):
        from fluctara.notifications.engine import AlertCondition, NotificationEngine

        check = NotificationEngine._check_condition

        assert check(AlertCondition("m", "gt", 5), {"m": 6}) is True
        assert check(AlertCondition("m", "gt", 5), {"m": 5}) is False
        assert check(AlertCondition("m", "gte", 5), {"m": 5}) is True
        assert check(AlertCondition("m", "lt", 5), {"m": 4}) is True
        assert check(AlertCondition("m", "lt", 5), {"m": 5}) is False
        assert check(AlertCondition("m", "lte", 5), {"m": 5}) is True
        assert check(AlertCondition("m", "eq", 5), {"m": 5}) is True
        assert check(AlertCondition("m", "eq", 5), {"m": 6}) is False
        assert check(AlertCondition("m", "neq", 5), {"m": 6}) is True
        assert check(AlertCondition("m", "neq", 5), {"m": 5}) is False

    def test_check_condition_unknown_operator(self):
        from fluctara.notifications.engine import AlertCondition, NotificationEngine

        assert (
            NotificationEngine._check_condition(AlertCondition("m", "bogus", 5), {"m": 5}) is False
        )

    def test_send_with_muted_category(self):
        eng = self._engine()
        eng.update_preferences("u1", muted_categories=["promo"])
        notif = eng.send(
            "u1",
            "system_alert",
            {"alert_title": "T", "alert_body": "B"},
            category="promo",
        )
        assert notif.channels == []

    def test_send_filters_channels_by_prefs(self):
        eng = self._engine()
        eng.update_preferences("u1", enabled_channels=["push"])
        notif = eng.send("u1", "system_alert", {"alert_title": "T", "alert_body": "B"})
        # system_alert default channels are ["in_app"], but user only allows "push"
        # So intersection is empty
        assert "in_app" not in notif.channels

    def test_create_and_list_escalation_policy(self):
        eng = self._engine()
        policy = eng.create_escalation_policy(
            "Critical Alert Escalation",
            [{"delay_min": 5, "channels": ["push"]}, {"delay_min": 15, "channels": ["sms"]}],
        )
        assert policy.policy_id
        policies = eng.list_escalation_policies()
        assert len(policies) == 1
        assert policies[0]["name"] == "Critical Alert Escalation"

    def test_delete_rule(self):
        eng = self._engine()
        rule = eng.create_rule(
            name="To Delete",
            user_id="u1",
            conditions=[{"metric": "x", "operator": "gt", "threshold": 0}],
            template_id="system_alert",
        )
        assert eng.delete_rule(rule.rule_id) is True
        assert eng.delete_rule(rule.rule_id) is False

    def test_list_rules(self):
        eng = self._engine()
        eng.create_rule(
            name="R1",
            user_id="u1",
            conditions=[{"metric": "x", "operator": "gt", "threshold": 0}],
            template_id="system_alert",
        )
        eng.create_rule(
            name="R2",
            user_id="u2",
            conditions=[{"metric": "y", "operator": "lt", "threshold": 10}],
            template_id="system_alert",
        )
        assert len(eng.list_rules("u1")) == 1
        assert len(eng.list_rules("u2")) == 1
        assert len(eng.list_rules("u3")) == 0

    def test_preferences_quiet_hours(self):
        eng = self._engine()
        prefs = eng.update_preferences(
            "u1",
            quiet_hours_start=22,
            quiet_hours_end=7,
            digest_frequency="daily",
        )
        assert prefs.quiet_hours_start == 22
        assert prefs.quiet_hours_end == 7
        assert prefs.digest_frequency == "daily"

    def test_create_custom_template(self):
        eng = self._engine()
        tpl = eng.create_template(
            name="Custom Alert",
            title_pattern="Alert: {reason}",
            body_pattern="Details: {details}",
            default_channels=["email", "push"],
            default_priority="high",
        )
        assert tpl.template_id.startswith("tpl_")
        fetched = eng.get_template(tpl.template_id)
        assert fetched is not None
        assert fetched["name"] == "Custom Alert"

    def test_get_template_nonexistent(self):
        eng = self._engine()
        assert eng.get_template("no-such") is None

    def test_list_templates(self):
        eng = self._engine()
        templates = eng.list_templates()
        assert len(templates) >= 4  # 4 built-in templates

    def test_get_notification(self):
        eng = self._engine()
        notif = eng.send("u1", "system_alert", {"alert_title": "T", "alert_body": "B"})
        fetched = eng.get_notification(notif.notification_id)
        assert fetched is not None
        assert fetched["title"] == "T"
        assert eng.get_notification("no-id") is None

    def test_send_unknown_template(self):
        """Send with a template_id that doesn't exist."""
        eng = self._engine()
        notif = eng.send("u1", "nonexistent_tpl", {"title": "Fallback", "body": "msg"})
        assert notif.title == "Fallback"
        assert notif.body == "msg"
