# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Coverage Tests
"""Comprehensive ORM engine tests — covers all PersistentEngineMixin-based engines."""

from __future__ import annotations


# ---------------------------------------------------------------------------
# ORMReportingEngine
# ---------------------------------------------------------------------------
class TestORMReporting:
    def _eng(self):
        from fluctara.reporting.orm_engine import ORMReportingEngine

        return ORMReportingEngine(db=None)

    def test_create_get_report(self):
        e = self._eng()
        r = e.create_report("u1", "Title", "Body", "summary")
        assert r["user_id"] == "u1"
        assert r["title"] == "Title"
        assert r["status"] == "draft"
        got = e.get_report(r["report_id"], "u1")
        assert got["title"] == "Title"

    def test_update_report(self):
        e = self._eng()
        r = e.create_report("u1", "T")
        updated = e.update_report(r["report_id"], "u1", title="New")
        assert updated["title"] == "New"
        assert "updated_at" in updated

    def test_update_nonexistent(self):
        assert self._eng().update_report("nope", "u1") is None

    def test_delete_report(self):
        e = self._eng()
        r = e.create_report("u1", "T")
        assert e.delete_report(r["report_id"], "u1") is True
        assert e.get_report(r["report_id"], "u1") is None

    def test_delete_nonexistent(self):
        assert self._eng().delete_report("nope", "u1") is False

    def test_list_reports(self):
        e = self._eng()
        e.create_report("u1", "A")
        e.create_report("u2", "B")
        # Owner-scoped: each caller sees only their own report.
        assert len(e.list_reports("u1")) == 1
        assert len(e.list_reports("u2")) == 1

    def test_available_types(self):
        assert "summary" in self._eng().available_types()

    def test_generate_report(self):
        e = self._eng()
        r = e.generate_report("compliance", title="Q1", tenant_id="t1", owner="u1")
        assert r["status"] == "generated"
        assert r["report_type"] == "compliance"

    def test_generate_report_defaults(self):
        e = self._eng()
        r = e.generate_report("summary", owner="u1")
        assert r["title"] == "summary report"

    def test_schedule_crud(self):
        e = self._eng()
        s = e.create_schedule("summary", "weekly", "t1", "u1")
        assert s["active"] is True
        got = e.get_schedule(s["schedule_id"], "u1")
        assert got is not None
        toggled = e.toggle_schedule(s["schedule_id"], "u1")
        assert toggled["active"] is False
        assert e.delete_schedule(s["schedule_id"], "u1") is True

    def test_toggle_nonexistent(self):
        assert self._eng().toggle_schedule("nope", "u1") is None

    def test_delete_schedule_nonexistent(self):
        assert self._eng().delete_schedule("nope", "u1") is False

    def test_list_schedules(self):
        e = self._eng()
        e.create_schedule("summary", "daily", "t1", "u1")
        e.create_schedule("clinical", "weekly", "t2", "u1")
        assert len(e.list_schedules("u1")) >= 2
        assert len(e.list_schedules("u1", tenant_id="t1")) >= 1

    def test_submission_lifecycle(self):
        e = self._eng()
        r = e.create_report("u1", "T")
        sub = e.create_submission(r["report_id"], "FDA", "notes", owner="u1")
        assert sub["status"] == "draft"
        submitted = e.submit(sub["submission_id"], "u1")
        assert submitted["status"] == "submitted"
        updated = e.update_submission_status(sub["submission_id"], "approved", "u1")
        assert updated["status"] == "approved"
        got = e.get_submission(sub["submission_id"], "u1")
        assert got["status"] == "approved"

    def test_submission_nonexistent_report(self):
        assert self._eng().create_submission("nope", "FDA", owner="u1") is None

    def test_submit_nonexistent(self):
        assert self._eng().submit("nope", "u1") is None

    def test_update_submission_nonexistent(self):
        assert self._eng().update_submission_status("nope", "x", "u1") is None

    def test_list_submissions(self):
        e = self._eng()
        r = e.create_report("u1", "T")
        e.create_submission(r["report_id"], "FDA", owner="u1")
        subs = e.list_submissions("u1", report_id=r["report_id"])
        assert len(subs) >= 1
        all_subs = e.list_submissions("u1")
        assert len(all_subs) >= 1

    def test_dashboard_metrics(self):
        e = self._eng()
        e.generate_report("summary", tenant_id="t1", owner="u1")
        m = e.dashboard_metrics("u1", tenant_id="t1")
        assert m["total_reports"] >= 1

    def test_dashboard_no_tenant(self):
        e = self._eng()
        m = e.dashboard_metrics("u1")
        assert "total_reports" in m


# ---------------------------------------------------------------------------
# ORMCollabEngine
# ---------------------------------------------------------------------------
class TestORMCollab:
    def _eng(self):
        from fluctara.collab.orm_engine import ORMCollabEngine

        return ORMCollabEngine(db=None)

    def test_channel_crud(self):
        e = self._eng()
        ch = e.create_channel("general", creator_id="u1")
        assert ch["name"] == "general"
        assert "u1" in ch["members"]
        got = e.get_channel(ch["channel_id"])
        assert got is not None

    def test_channel_no_creator(self):
        e = self._eng()
        ch = e.create_channel("empty")
        assert ch["members"] == []

    def test_join_leave_channel(self):
        e = self._eng()
        ch = e.create_channel("test", creator_id="u1")
        e.join_channel(ch["channel_id"], "u2")
        got = e.get_channel(ch["channel_id"])
        assert "u2" in got["members"]
        e.leave_channel(ch["channel_id"], "u2")
        got = e.get_channel(ch["channel_id"])
        assert "u2" not in got["members"]

    def test_join_nonexistent(self):
        assert self._eng().join_channel("nope", "u1") is None

    def test_leave_nonexistent(self):
        assert self._eng().leave_channel("nope", "u1") is None

    def test_archive_channel(self):
        e = self._eng()
        ch = e.create_channel("old")
        archived = e.archive_channel(ch["channel_id"])
        assert archived["archived"] is True

    def test_archive_nonexistent(self):
        assert self._eng().archive_channel("nope") is None

    def test_set_topic(self):
        e = self._eng()
        ch = e.create_channel("dev")
        e.set_topic(ch["channel_id"], "New topic")
        got = e.get_channel(ch["channel_id"])
        assert got["topic"] == "New topic"

    def test_set_topic_nonexistent(self):
        assert self._eng().set_topic("nope", "t") is None

    def test_list_channels(self):
        e = self._eng()
        e.create_channel("a", creator_id="u1")
        e.create_channel("b", creator_id="u2")
        assert len(e.list_channels()) >= 2
        assert len(e.list_channels(user_id="u1")) >= 1

    def test_message_lifecycle(self):
        e = self._eng()
        ch = e.create_channel("ch")
        msg = e.send_message(ch["channel_id"], "u1", "hello")
        assert msg["content"] == "hello"
        edited = e.edit_message(msg["message_id"], "hello world")
        assert edited["edited"] is True
        assert e.delete_message(msg["message_id"]) is True

    def test_send_message_nonexistent_channel(self):
        assert self._eng().send_message("nope", "u1", "hi") is None

    def test_edit_nonexistent(self):
        assert self._eng().edit_message("nope", "x") is None

    def test_get_messages(self):
        e = self._eng()
        ch = e.create_channel("ch")
        e.send_message(ch["channel_id"], "u1", "msg1")
        e.send_message(ch["channel_id"], "u1", "msg2", thread_id="t1")
        msgs = e.get_messages(ch["channel_id"])
        assert len(msgs) >= 2
        thread = e.get_messages(ch["channel_id"], thread_id="t1")
        assert len(thread) >= 1

    def test_reactions(self):
        e = self._eng()
        ch = e.create_channel("ch")
        msg = e.send_message(ch["channel_id"], "u1", "hi")
        e.add_reaction(msg["message_id"], "u1", "👍")
        got = e.get_messages(ch["channel_id"])[0]
        assert "u1" in got["reactions"]["👍"]
        e.remove_reaction(msg["message_id"], "u1", "👍")

    def test_reaction_nonexistent(self):
        assert self._eng().add_reaction("nope", "u1", "x") is None
        assert self._eng().remove_reaction("nope", "u1", "x") is None

    def test_pin_unpin(self):
        e = self._eng()
        ch = e.create_channel("ch")
        msg = e.send_message(ch["channel_id"], "u1", "important")
        e.pin_message(msg["message_id"])
        got = e.get_messages(ch["channel_id"])[0]
        assert got["pinned"] is True
        e.unpin_message(msg["message_id"])

    def test_pin_nonexistent(self):
        assert self._eng().pin_message("nope") is None
        assert self._eng().unpin_message("nope") is None

    def test_search_messages(self):
        e = self._eng()
        ch = e.create_channel("ch")
        e.send_message(ch["channel_id"], "u1", "hello world")
        e.send_message(ch["channel_id"], "u1", "goodbye")
        results = e.search_messages("hello")
        assert len(results) >= 1
        results = e.search_messages("hello", channel_id=ch["channel_id"])
        assert len(results) >= 1

    def test_presence(self):
        e = self._eng()
        p = e.update_presence("u1", "online")
        assert p["status"] == "online"
        got = e.get_presence("u1")
        assert got is not None
        all_p = e.list_presence()
        assert len(all_p) >= 1

    def test_typing(self):
        e = self._eng()
        t = e.set_typing("ch1", "u1")
        assert t["channel_id"] == "ch1"
        typing = e.get_typing("ch1")
        assert len(typing["users"]) >= 1
        cleared = e.clear_typing("ch1", "u1")
        assert cleared["cleared"] is True

    def test_notification_prefs(self):
        e = self._eng()
        p = e.set_notification_pref("u1", "ch1", level="mentions")
        assert p["level"] == "mentions"
        got = e.get_notification_pref("u1", "ch1")
        assert got["level"] == "mentions"
        default = e.get_notification_pref("u1", "ch_unknown")
        assert default["level"] == "all"
        prefs = e.list_notification_prefs("u1")
        assert len(prefs) >= 1


# ---------------------------------------------------------------------------
# ORMResearchCollabEngine
# ---------------------------------------------------------------------------
class TestORMResearchCollab:
    def _eng(self):
        from fluctara.researchcollab.orm_engine import ORMResearchCollabEngine

        return ORMResearchCollabEngine(db=None)

    def test_collaboration_crud(self):
        e = self._eng()
        c = e.create_collaboration("Study A", "u1", study_id="s1")
        assert c["title"] == "Study A"
        got = e.get_collaboration(c["collab_id"])
        assert got is not None
        m = e.add_member(c["collab_id"], "u2")
        assert "u2" in m["members"]

    def test_add_member_nonexistent(self):
        assert self._eng().add_member("nope", "u1") is None

    def test_list_collaborations(self):
        e = self._eng()
        e.create_collaboration("A", "u1")
        assert len(e.list_collaborations()) >= 1

    def test_dsa_lifecycle(self):
        e = self._eng()
        c = e.create_collaboration("S", "u1")
        dsa = e.create_dsa(study_id=c["collab_id"], title="terms here", parties=["u1"])
        assert dsa is not None
        activated = e.activate_dsa(dsa["dsa_id"])
        assert activated["status"] == "active"
        dsas = e.list_dsas(study_id=c["collab_id"])
        assert len(dsas) >= 1

    def test_activate_nonexistent(self):
        assert self._eng().activate_dsa("nope") is None

    def test_access_request(self):
        e = self._eng()
        c = e.create_collaboration("S", "u1")
        dsa = e.create_dsa(study_id=c["collab_id"], title="dsa", parties=["u1"])
        req = e.request_access(dsa["dsa_id"], "u2", "need data")
        assert req is not None
        approved = e.review_access(req["request_id"], approved=True)
        assert approved["status"] == "approved"
        reqs = e.list_access_requests(dsa_id=dsa["dsa_id"])
        assert len(reqs) >= 1

    def test_review_nonexistent(self):
        r = self._eng().review_access("nope", approved=True)
        assert r["status"] == "not_found"

    def test_comments(self):
        e = self._eng()
        c = e.create_collaboration("S", "u1")
        comment = e.add_comment(c["collab_id"], "u1", "looks good")
        assert comment is not None
        comments = e.list_comments(c["collab_id"])
        assert len(comments) >= 1

    def test_dataset_versions(self):
        e = self._eng()
        v = e.publish_version("dataset1", "v1.0")
        assert v is not None
        versions = e.list_versions("dataset1")
        assert len(versions) >= 1

    def test_sites(self):
        e = self._eng()
        c = e.create_collaboration("S", "u1")
        site = e.add_site(c["collab_id"], "Site A", "MIT")
        assert site is not None
        sites = e.list_sites(study_id=c["collab_id"])
        assert len(sites) >= 1

    def test_activity(self):
        e = self._eng()
        c = e.create_collaboration("S", "u1")
        activity = e.get_activity_feed(study_id=c["collab_id"])
        assert isinstance(activity, list)


# ---------------------------------------------------------------------------
# ORMCommunityEngine
# ---------------------------------------------------------------------------
class TestORMCommunity:
    def _eng(self):
        from fluctara.community.orm_engine import ORMCommunityEngine

        return ORMCommunityEngine(db=None)

    def test_profile_crud(self):
        e = self._eng()
        p = e.create_profile("u1", "user1")
        assert p["display_name"] == "user1"
        got = e.get_profile("u1")
        assert got is not None
        updated = e.update_profile("u1", {"bio": "hello"})
        assert updated["bio"] == "hello"

    def test_update_nonexistent(self):
        assert self._eng().update_profile("nope", {}) is None

    def test_follow_unfollow(self):
        e = self._eng()
        e.create_profile("u1", "a")
        e.create_profile("u2", "b")
        result = e.follow_user("u1", "u2")
        assert result is not None
        e.unfollow_user("u1", "u2")

    def test_follow_nonexistent(self):
        e = self._eng()
        assert e.follow_user("nope1", "nope2") is not None  # creates follow record

    def test_badges(self):
        e = self._eng()
        e.create_profile("u1", "user1")
        b = e.award_badge("u1", "pioneer")
        assert b is not None
        assert "pioneer" in b["badges"]

    def test_shared_protocols(self):
        e = self._eng()
        p = e.share_protocol("u1", "creator1", {"name": "My Proto", "parameters": {"freq": 10}})
        assert p is not None
        protos = e.browse_protocols()
        assert len(protos) >= 1

    def test_group_sessions(self):
        e = self._eng()
        s = e.create_group_session("u1", "host1", {"title": "Group A", "max_participants": 10})
        assert s is not None
        joined = e.join_group_session(s["session_id"], "u2")
        assert joined is not None
        sessions = e.list_scheduled_sessions()
        assert len(sessions) >= 1

    def test_join_nonexistent(self):
        assert self._eng().join_group_session("nope", "u1") is None

    def test_challenges(self):
        e = self._eng()
        c = e.create_challenge("u1", {"title": "30 Day Focus"})
        assert c is not None
        joined = e.join_challenge(c["challenge_id"], "u2")
        assert joined is not None
        challenges = e.get_active_challenges()
        assert len(challenges) >= 1

    def test_join_challenge_nonexistent(self):
        assert self._eng().join_challenge("nope", "u1") is None


# ---------------------------------------------------------------------------
# ORMGamificationEngine
# ---------------------------------------------------------------------------
class TestORMGamification:
    def _eng(self):
        from fluctara.gamification.orm_engine import ORMGamificationEngine

        return ORMGamificationEngine(db=None)

    def test_progress(self):
        e = self._eng()
        p = e.get_progress("u1")
        assert p["xp"] == 0

    def test_award_xp(self):
        e = self._eng()
        p = e.add_xp("u1", 100)
        assert p["xp"] >= 100

    def test_award_coins(self):
        e = self._eng()
        p = e.add_coins("u1", 50)
        assert p["coins"] >= 50

    def test_update_streak(self):
        e = self._eng()
        p = e.update_streak("u1")
        assert p["streak_days"] >= 1

    def test_achievements(self):
        e = self._eng()
        a = e.award_achievement("u1", "first_session", "First Session")
        assert a is not None
        achs = e.get_achievements("u1")
        assert len(achs) >= 1

    def test_skill_tree(self):
        e = self._eng()
        s = e.get_tree("focus", [])
        assert isinstance(s, list)
        progress = e.get_progress("u1")
        u = e.unlock_node("u1", "meditation_1", progress)
        assert u is not None

    def test_leaderboard(self):
        e = self._eng()
        e.add_xp("u1", 500)
        e.add_xp("u2", 300)
        e.update_leaderboard("u1", "xp", 500)
        lb = e.get_global_leaderboard()
        assert isinstance(lb, list)

    def test_rewards(self):
        e = self._eng()
        r = e.redeem("u1", "theme_dark")
        assert r is not None
        rewards = e.get_partner_rewards()
        assert isinstance(rewards, list)


# ---------------------------------------------------------------------------
# ORMMarketplaceEngine
# ---------------------------------------------------------------------------
class TestORMMarketplace:
    def _eng(self):
        from fluctara.marketplace.orm_engine import ORMMarketplaceEngine

        return ORMMarketplaceEngine(db=None)

    def test_developer_crud(self):
        e = self._eng()
        d = e.register_developer("u1", "Dev Co")
        assert d["display_name"] == "Dev Co"
        got = e.get_developer(d["developer_id"])
        assert got is not None

    def test_get_nonexistent(self):
        assert self._eng().get_developer("nope") is None

    def test_plugin_crud(self):
        e = self._eng()
        d = e.register_developer("u1", "Dev")
        p = e.publish_plugin(d["developer_id"], "My Plugin", "desc", version="1.0.0")
        assert p is not None
        got = e.get_plugin(p["plugin_id"])
        assert got is not None
        assert got["status"] == "published"

    def test_get_plugin_nonexistent(self):
        assert self._eng().get_plugin("nope") is None

    def test_list_plugins(self):
        e = self._eng()
        d = e.register_developer("u1", "Dev")
        e.publish_plugin(d["developer_id"], "P1", "desc", version="1.0")
        plugins = e.search_plugins()
        assert len(plugins) >= 1

    def test_versions(self):
        e = self._eng()
        d = e.register_developer("u1", "Dev")
        p = e.publish_plugin(d["developer_id"], "P", "desc", version="1.0")
        v = e.add_version(p["plugin_id"], "1.1.0", "bugfix")
        assert v is not None

    def test_reviews(self):
        e = self._eng()
        d = e.register_developer("u1", "Dev")
        p = e.publish_plugin(d["developer_id"], "P", "desc", version="1.0")
        r = e.add_review(p["plugin_id"], "u2", 5, "great")
        assert r is not None
        reviews = e.list_reviews(p["plugin_id"])
        assert len(reviews) >= 1

    def test_collections(self):
        e = self._eng()
        c = e.create_collection("Best Plugins", curator_id="u1")
        assert c is not None
        collections = e.list_collections()
        assert len(collections) >= 1


# ---------------------------------------------------------------------------
# ORMClinicalCertEngine
# ---------------------------------------------------------------------------
class TestORMClinicalCert:
    def _eng(self):
        from fluctara.clinicalcert.orm_engine import ORMClinicalCertEngine

        return ORMClinicalCertEngine(db=None)

    def test_submission_crud(self):
        e = self._eng()
        s = e.create_submission("u1", "proto1", body="FDA 510(k)")
        assert s is not None
        got = e.get_submission(s["submission_id"])
        assert got is not None
        assert got["status"] == "pending"

    def test_list_submissions(self):
        e = self._eng()
        e.create_submission("u1", "proto1")
        subs = e.list_submissions(user_id="u1")
        assert len(subs) >= 1

    def test_trial(self):
        e = self._eng()
        t = e.register_trial("RCT Study", "Sponsor A", phase=2)
        assert t is not None
        assert t["trial_id"]

    def test_participant(self):
        e = self._eng()
        t = e.register_trial("Study", "Sponsor")
        p = e.enroll_participant(t["trial_id"], {"user_id": "p1", "arm": "treatment"})
        assert p is not None

    def test_adverse_event(self):
        e = self._eng()
        t = e.register_trial("Study", "Sponsor")
        ae = e.report_adverse_event(t["trial_id"], {"description": "headache", "severity": "mild"})
        assert ae is not None


# ---------------------------------------------------------------------------
# ORMDataCollectionEngine
# ---------------------------------------------------------------------------
class TestORMDataCollection:
    def _eng(self):
        from fluctara.datacollection.orm_engine import ORMDataCollectionEngine

        return ORMDataCollectionEngine(db=None)

    def test_consent_crud(self):
        e = self._eng()
        c = e.record_consent("u1", "study1")
        assert c is not None
        consents = e.list_consents(user_id="u1")
        assert len(consents) >= 1

    def test_data_point(self):
        e = self._eng()
        dp = e.store_data_point("u1", "hr", 72.0)
        assert dp is not None
        points = e.list_data_points("u1")
        assert len(points) >= 1

    def test_outcome(self):
        e = self._eng()
        o = e.record_outcome("u1", "sess1", "proto1", 3.0, 5.0, {"hr": 72})
        assert o is not None

    def test_report(self):
        e = self._eng()
        r = e.submit_report("u1", None, 7, 3, 5, 8, 0, "feeling good")
        assert r is not None

    def test_export(self):
        e = self._eng()
        e.store_data_point("u1", "hr", 72)
        ex = e.export_user_data("u1")
        assert isinstance(ex, dict)


# ---------------------------------------------------------------------------
# ORMClinicalValidationEngine
# ---------------------------------------------------------------------------
class TestORMClinicalValidation:
    def _eng(self):
        from fluctara.clinicalvalidation.orm_engine import ORMClinicalValidationEngine

        return ORMClinicalValidationEngine(db=None)

    def test_study_crud(self):
        e = self._eng()
        s = e.create_study("RCT Alpha", "Dr. Smith", arm_count=2)
        assert s is not None
        got = e.get_study(s["study_id"])
        assert got is not None

    def test_get_nonexistent(self):
        assert self._eng().get_study("nope") is None

    def test_participant(self):
        e = self._eng()
        s = e.create_study("S", "Dr. Smith")
        p = e.enroll_participant(s["study_id"], "p1")
        assert p is not None

    def test_adverse_event(self):
        e = self._eng()
        s = e.create_study("S", "Dr. Smith")
        p = e.enroll_participant(s["study_id"], "p1")
        ae = e.report_adverse_event(s["study_id"], p["participant_id"], "mild", "nausea")
        assert ae is not None

    def test_assessment(self):
        e = self._eng()
        s = e.create_study("S", "Dr. Smith")
        p = e.enroll_participant(s["study_id"], "p1")
        a = e.record_assessment(p["participant_id"], "PHQ-9", [1, 2, 1, 0, 1])
        assert a is not None

    def test_compliance(self):
        e = self._eng()
        s = e.create_study("S", "Dr. Smith")
        c = e.get_compliance_report(s["study_id"])
        assert isinstance(c, dict)


# ---------------------------------------------------------------------------
# ORMProtocolGenEngine
# ---------------------------------------------------------------------------
class TestORMProtocolGen:
    def _eng(self):
        from fluctara.protocolgen.orm_engine import ORMProtocolGenEngine

        return ORMProtocolGenEngine(db=None)

    def test_create_get(self):
        e = self._eng()
        p = e.generate_protocol("u1", "focus", parameters={"freq": 40})
        assert p is not None
        got = e.get_protocol(p["protocol_id"])
        assert got is not None

    def test_list(self):
        e = self._eng()
        e.generate_protocol("u1", "focus")
        assert len(e.list_protocols(user_id="u1")) >= 1

    def test_get_nonexistent(self):
        assert self._eng().get_protocol("nope") is None


# ---------------------------------------------------------------------------
# ORMContentEngine
# ---------------------------------------------------------------------------
class TestORMContent:
    def _eng(self):
        from fluctara.content.orm_engine import ORMContentLibrary

        return ORMContentLibrary(db=None)

    def test_playlist_crud(self):
        e = self._eng()
        p = e.create_playlist("u1", "My Playlist")
        assert p is not None
        got = e.get_playlist(p["playlist_id"])
        assert got is not None

    def test_get_nonexistent(self):
        assert self._eng().get_playlist("nope") is None

    def test_add_to_playlist(self):
        e = self._eng()
        p = e.create_playlist("u1", "PL")
        updated = e.add_to_playlist(p["playlist_id"], "track_1")
        assert updated is not None

    def test_add_nonexistent(self):
        assert self._eng().add_to_playlist("nope", "t") is None

    def test_list_playlists(self):
        e = self._eng()
        e.create_playlist("u1", "A")
        assert len(e.get_playlists("u1")) >= 1

    def test_play_history(self):
        e = self._eng()
        h = e.record_play("u1", "track_1")
        assert h is not None
        history = e.get_history("u1")
        assert len(history) >= 1

    def test_favorites(self):
        e = self._eng()
        f = e.toggle_favorite("u1", "track_1")
        assert f is not None
        favs = e.get_favorites("u1")
        assert len(favs) >= 1
        e.toggle_favorite("u1", "track_1")


# ---------------------------------------------------------------------------
# ORMProtocolsEngine
# ---------------------------------------------------------------------------
class TestORMProtocols:
    def _eng(self):
        from fluctara.protocols.orm_engine import ORMClinicalProtocolEngine

        return ORMClinicalProtocolEngine(db=None)

    def test_gamma_session(self):
        e = self._eng()
        s = e.start_gamma_session(duration_min=20)
        assert s is not None
        got = e.get_session("gamma", s["session_id"])
        assert got is not None

    def test_vagus_session(self):
        e = self._eng()
        s = e.start_vagus_session()
        assert s is not None

    def test_hrv_session(self):
        e = self._eng()
        s = e.start_hrv_session()
        assert s is not None

    def test_generic_session(self):
        e = self._eng()
        s = e.start_session("gamma")
        assert s is not None

    def test_list_sessions(self):
        e = self._eng()
        e.start_session("gamma")
        sessions = e.list_sessions()
        assert len(sessions) >= 1

    def test_get_nonexistent(self):
        assert self._eng().get_session("gamma", "nope") is None

    def test_protocol_info(self):
        e = self._eng()
        info = e.get_protocol_info("gamma")
        assert info is not None


# ---------------------------------------------------------------------------
# ORMSleepEngine
# ---------------------------------------------------------------------------
class TestORMSleep:
    def _eng(self):
        from fluctara.sleep.orm_engine import ORMSleepEngine

        return ORMSleepEngine(db=None)

    def test_sleep_session(self):
        e = self._eng()
        s = e.start_sleep_session("n3")
        assert s is not None
        got = e.get_sleep_session(s["session_id"])
        assert got is not None

    def test_get_nonexistent(self):
        assert self._eng().get_sleep_session("nope") is None

    def test_update_sleep(self):
        e = self._eng()
        s = e.start_sleep_session()
        updated = e.update_stage(s["session_id"], "n3", duration_min=10.0)
        assert updated is not None

    def test_update_nonexistent(self):
        assert self._eng().update_stage("nope", "n3") is None

    def test_circadian_profile(self):
        e = self._eng()
        p = e.set_circadian_profile("u1", chronotype="intermediate")
        assert p is not None
        got = e.get_circadian_profile("u1")
        assert got is not None

    def test_dream_session(self):
        e = self._eng()
        d = e.start_dream_session("lucid_induction")
        assert d is not None

    def test_list_sessions(self):
        e = self._eng()
        e.start_sleep_session()
        sessions = e.list_sleep_sessions()
        assert len(sessions) >= 1


# ---------------------------------------------------------------------------
# ORMPredictiveEngine
# ---------------------------------------------------------------------------
class TestORMPredictive:
    def _eng(self):
        from fluctara.predictive.orm_engine import ORMPredictiveEngine

        return ORMPredictiveEngine(db=None)

    def test_record_metric(self):
        e = self._eng()
        m = e.record_metric("u1", "stress", 0.7)
        assert m is not None

    def test_get_trends(self):
        e = self._eng()
        for i in range(5):
            e.record_metric("u1", "stress", 0.5 + i * 0.05)
        t = e.compute_trend("u1", "stress")
        assert isinstance(t, dict)

    def test_risk_assessment(self):
        e = self._eng()
        r = e.assess_risk("u1")
        assert isinstance(r, dict)

    def test_cohort(self):
        e = self._eng()
        c = e.create_cohort("test_cohort")
        assert c is not None
        cohorts = e.list_cohorts()
        assert len(cohorts) >= 1

    def test_intervention(self):
        e = self._eng()
        i = e.create_intervention("u1", "increase_meditation")
        assert i is not None

    def test_forecast(self):
        e = self._eng()
        f = e.forecast("u1", "stress", horizon_days=7)
        assert isinstance(f, dict)


# ---------------------------------------------------------------------------
# Remaining ORM engines (hub, i18n, fnirs, immersive, therapy, webxr, etc.)
# All follow the same pattern — test init and uncovered methods.
# ---------------------------------------------------------------------------
class TestORMSmallEngines:
    def test_hub(self):
        from fluctara.hub.orm_engine import ORMHubEngine

        e = ORMHubEngine(db=None)
        h = e.create_hub("Hub A", "u1")
        assert h is not None
        got = e.get_hub(h["hub_id"])
        assert got is not None

    def test_i18n(self):
        from fluctara.i18n.orm_engine import ORMI18nEngine

        e = ORMI18nEngine(db=None)
        t = e.set_translation("en", "greeting", "Hello")
        assert t is not None
        got = e.get_translation("en", "greeting")
        assert got is not None

    def test_fnirs(self):
        from fluctara.fnirs.orm_engine import ORMFNIRSEngine

        e = ORMFNIRSEngine(db=None)
        s = e.start_session("u1")
        assert s is not None
        ended = e.end_session(s["session_id"])
        assert ended is not None

    def test_immersive(self):
        from fluctara.immersive.orm_engine import ORMImmersiveEngine

        e = ORMImmersiveEngine(db=None)
        scene = e.create_scene("spatial_audio")
        s = e.start_session("u1", scene["scene_id"])
        assert s is not None
        ended = e.end_session(s["session_id"])
        assert ended is not None

    def test_therapy(self):
        from fluctara.therapy.orm_engine import ORMTherapyEngine

        e = ORMTherapyEngine(db=None)
        s = e.create_session("u1")
        assert s is not None
        got = e.get_session(s["session_id"])
        assert got is not None

    def test_webxr(self):
        from fluctara.webxr.orm_engine import ORMWebXREngine

        e = ORMWebXREngine(db=None)
        room = e.create_room("Room1", "u1")
        s = e.start_session(room["room_id"], "u1")
        assert s is not None
        ended = e.end_session(s["session_id"])
        assert ended is not None

    def test_globalexp(self):
        from fluctara.globalexp.orm_engine import ORMGlobalExpEngine

        e = ORMGlobalExpEngine(db=None)
        r = e.create_experience("US Experience", "US")
        assert r is not None

    def test_hardwarev2(self):
        from fluctara.hardwarev2.orm_engine import ORMHardwareV2Engine

        e = ORMHardwareV2Engine(db=None)
        d = e.register_device("u1", "oura")
        assert d is not None

    def test_temporal(self):
        from fluctara.temporal.orm_engine import ORMTemporalEngine

        e = ORMTemporalEngine(db=None)
        tl = e.create_timeline("u1", "circadian")
        assert tl is not None
        ev = e.add_event(tl["timeline_id"], "phase_shift")
        assert ev is not None

    def test_voice(self):
        from fluctara.voice.orm_engine import ORMVoiceEngine

        e = ORMVoiceEngine(db=None)
        r = e.create_recording("u1", 5.0)
        assert r is not None

    def test_federated(self):
        from fluctara.federated.orm_engine import ORMFederatedEngine

        e = ORMFederatedEngine(db=None)
        n = e.register_node("10.0.0.1", label="Fed Node 1")
        assert n is not None

    def test_enterprise(self):
        from fluctara.enterprise.orm_engine import ORMEnterpriseEngine

        e = ORMEnterpriseEngine(db=None)
        org = e.create_organization("Acme Corp", "u1")
        assert org is not None

    def test_sdk(self):
        from fluctara.sdk.orm_engine import ORMSDKEngine

        e = ORMSDKEngine(db=None)
        key = e.create_api_key("u1", label="SDK Key")
        assert key is not None

    def test_advancedai(self):
        from fluctara.advancedai.orm_engine import ORMAdvancedAIEngine

        e = ORMAdvancedAIEngine(db=None)
        r = e.log_training_run("model_v1", 10, {"accuracy": 0.95})
        assert r is not None

    def test_expansion(self):
        from fluctara.expansion.orm_engine import ORMExpansionEngine

        e = ORMExpansionEngine(db=None)
        p = e.create_pack("pain_relief", "1.0")
        assert p is not None

    def test_voiceai(self):
        from fluctara.voiceai.orm_engine import ORMVoiceAIEngine

        e = ORMVoiceAIEngine(db=None)
        r = e.create_analysis("u1", "source1", {"pitch": 440})
        assert r is not None

    def test_wellnessai(self):
        from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine

        e = ORMWellnessAIEngine(db=None)
        r = e.create_record("u1", "mood", 7)
        assert r is not None

    def test_mobile(self):
        from fluctara.mobile.orm_engine import ORMMobileEngine

        e = ORMMobileEngine(db=None)
        d = e.register_device("u1", "ios")
        assert d is not None

    def test_multitenant(self):
        from fluctara.multitenant.orm_engine import ORMMultitenantEngine

        e = ORMMultitenantEngine(db=None)
        t = e.create_tenant("Tenant A", "u1")
        assert t is not None
        got = e.get_tenant(t["tenant_id"])
        assert got is not None

    def test_notifications(self):
        from unittest.mock import MagicMock

        from fluctara.notifications.orm_engine import ORMNotificationEngine

        db = MagicMock()
        notif_mock = MagicMock()
        notif_mock.id = "n1"
        notif_mock.title = "Welcome!"
        notif_mock.channel = "in_app"
        db.add = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock(
            side_effect=lambda n: (
                setattr(n, "id", "n1")
                or setattr(n, "title", "Welcome!")
                or setattr(n, "channel", "in_app")
            )
        )

        e = ORMNotificationEngine(db=db)
        n = e.send("u1", "Welcome!")
        assert n is not None
        assert n["title"] == "Welcome!"
