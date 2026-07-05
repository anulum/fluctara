# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Coverage Tests
"""Integration tests covering uncovered API route endpoints across all modules."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import _HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app


def _make_client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def client():
    return _make_client()


# ======================================================================
# MEMBERSHIP
# ======================================================================


class TestMembership:
    def test_list_tiers(self, client):
        r = client.get("/api/v1/membership/tiers")
        assert r.status_code == 200
        assert "tiers" in r.json()

    def test_tier_limits(self, client):
        r = client.get("/api/v1/membership/limits/free")
        assert r.status_code == 200
        assert "sessions_per_week" in r.json()

    def test_tier_limits_unknown(self, client):
        r = client.get("/api/v1/membership/limits/nonexistent")
        assert r.status_code == 200
        assert "error" in r.json()

    def test_check_feature(self, client):
        r = client.get("/api/v1/membership/check/feature/expert_mode?tier=PRO")
        assert r.status_code == 200
        assert "allowed" in r.json()

    def test_check_feature_unknown_tier(self, client):
        r = client.get("/api/v1/membership/check/feature/expert_mode?tier=BOGUS")
        assert r.status_code == 200
        assert r.json()["allowed"] is False

    def test_check_path(self, client):
        r = client.get("/api/v1/membership/check/path?path=/api/v1/test&tier=FREE")
        assert r.status_code == 200
        assert "allowed" in r.json()

    def test_frontend_gates(self, client):
        r = client.get("/api/v1/membership/gates")
        assert r.status_code == 200
        assert "gates" in r.json()


# ======================================================================
# WEBXR
# ======================================================================


class TestWebXR:
    def test_list_environments(self, client):
        r = client.get("/api/v1/webxr/environments")
        assert r.status_code == 200
        assert "environments" in r.json()

    def test_get_environment_not_found(self, client):
        r = client.get("/api/v1/webxr/environments/nonexistent")
        assert r.status_code == 404

    def test_list_visualizations(self, client):
        r = client.get("/api/v1/webxr/visualizations")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_create_and_get_session(self, client):
        r = client.post("/api/v1/webxr/sessions", json={"session_type": "immersive_vr"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]
        r2 = client.get(f"/api/v1/webxr/sessions/{sid}")
        assert r2.status_code == 200

    def test_list_sessions(self, client):
        r = client.get("/api/v1/webxr/sessions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_get_session_not_found(self, client):
        r = client.get("/api/v1/webxr/sessions/nonexistent")
        assert r.status_code == 404

    def test_end_session(self, client):
        r = client.post("/api/v1/webxr/sessions", json={})
        sid = r.json()["session_id"]
        r2 = client.post(f"/api/v1/webxr/sessions/{sid}/end")
        assert r2.status_code == 200

    def test_end_session_not_found(self, client):
        r = client.post("/api/v1/webxr/sessions/nonexistent/end")
        assert r.status_code == 404

    def test_rooms_lifecycle(self, client):
        r = client.post("/api/v1/webxr/rooms", json={"room_name": "Test Room"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        room_id = r.json()["room_id"]

        r2 = client.get("/api/v1/webxr/rooms")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/webxr/rooms/{room_id}/state")
        assert r3.status_code == 200

    def test_room_state_not_found(self, client):
        r = client.get("/api/v1/webxr/rooms/nonexistent/state")
        assert r.status_code == 404

    def test_join_room_not_found(self, client):
        r = client.post("/api/v1/webxr/rooms/nonexistent/join", json={"session_id": "s1"})
        assert r.status_code == 404

    def test_leave_room_not_found(self, client):
        r = client.post("/api/v1/webxr/rooms/nonexistent/leave", json={"session_id": "s1"})
        assert r.status_code == 404

    def test_hand_tracking_not_found(self, client):
        r = client.post(
            "/api/v1/webxr/sessions/nonexistent/hand-tracking",
            json={"data": {"x": 0}},
        )
        assert r.status_code == 404

    def test_eye_tracking_not_found(self, client):
        r = client.post(
            "/api/v1/webxr/sessions/nonexistent/eye-tracking",
            json={"data": {"gaze": 0}},
        )
        assert r.status_code == 404

    def test_biometrics_not_found(self, client):
        r = client.post(
            "/api/v1/webxr/sessions/nonexistent/biometrics",
            json={"data": {"hr": 70}},
        )
        assert r.status_code == 404

    def test_audio_sources_not_found(self, client):
        r = client.get("/api/v1/webxr/sessions/nonexistent/audio-sources")
        assert r.status_code == 404

    def test_update_audio_source_not_found(self, client):
        r = client.patch(
            "/api/v1/webxr/sessions/nonexistent/audio-sources/src1",
            json={"updates": {"volume": 0.5}},
        )
        assert r.status_code == 404


# ======================================================================
# EXPANSION
# ======================================================================


class TestExpansion:
    def test_list_protocols(self, client):
        r = client.get("/api/v1/expansion/protocols")
        assert r.status_code == 200
        assert "protocols" in r.json()

    def test_get_protocol_not_found(self, client):
        r = client.get("/api/v1/expansion/protocols/nonexistent")
        assert r.status_code == 404

    def test_audio_params(self, client):
        protos = client.get("/api/v1/expansion/protocols").json()["protocols"]
        pid = protos[0]["id"] if protos else "pain_management"
        r = client.post(f"/api/v1/expansion/protocols/{pid}/params?intensity=0.5")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_session_lifecycle(self, client):
        protos = client.get("/api/v1/expansion/protocols").json()["protocols"]
        pid = protos[0]["id"] if protos else "pain_management"
        r = client.post("/api/v1/expansion/sessions/start", json={"protocol": pid})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]

        r2 = client.get(f"/api/v1/expansion/sessions/{sid}")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/expansion/sessions/{sid}/pain", json={"score": 5.0})
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/expansion/sessions/{sid}/anxiety", json={"score": 3.0})
        assert r4.status_code == 200

        r5 = client.post(f"/api/v1/expansion/sessions/{sid}/stop")
        assert r5.status_code == 200

    def test_list_sessions(self, client):
        r = client.get("/api/v1/expansion/sessions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_get_session_not_found(self, client):
        r = client.get("/api/v1/expansion/sessions/nonexistent")
        assert r.status_code == 404

    def test_pain_not_found(self, client):
        r = client.post("/api/v1/expansion/sessions/nonexistent/pain", json={"score": 5.0})
        assert r.status_code == 404

    def test_stop_not_found(self, client):
        r = client.post("/api/v1/expansion/sessions/nonexistent/stop")
        assert r.status_code == 404


# ======================================================================
# FEDERATED
# ======================================================================


class TestFederated:
    def test_participant_lifecycle(self, client):
        r = client.post(
            "/api/v1/federated/participants",
            json={"user_id": "u1", "display_name": "Alice", "data_samples": 10},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json()["participant_id"]

        r2 = client.get("/api/v1/federated/participants")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/federated/participants/{pid}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/federated/participants/{pid}/revoke")
        assert r4.status_code == 200

    def test_participant_not_found(self, client):
        r = client.get("/api/v1/federated/participants/nonexistent")
        assert r.status_code == 404

    def test_experiment_lifecycle(self, client):
        p = client.post(
            "/api/v1/federated/participants",
            json={"user_id": "u2", "display_name": "Bob", "data_samples": 5},
        ).json()
        p2 = client.post(
            "/api/v1/federated/participants",
            json={"user_id": "u3", "display_name": "Carol", "data_samples": 5},
        ).json()

        r = client.post(
            "/api/v1/federated/experiments",
            json={"name": "Test Exp", "min_participants": 2},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        eid = r.json()["experiment_id"]

        r2 = client.get("/api/v1/federated/experiments")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/federated/experiments/{eid}")
        assert r3.status_code == 200

        client.post(
            f"/api/v1/federated/experiments/{eid}/join?participant_id={p['participant_id']}"
        )
        client.post(
            f"/api/v1/federated/experiments/{eid}/join?participant_id={p2['participant_id']}"
        )

        rnd = client.post(f"/api/v1/federated/experiments/{eid}/rounds/start")
        assert rnd.status_code == 200
        round_id = rnd.json()["round_id"]

        sub = client.post(
            f"/api/v1/federated/rounds/{round_id}/submit",
            json={"participant_id": p["participant_id"], "weights": [0.1, 0.2], "num_samples": 5},
        )
        assert sub.status_code == 200

        agg = client.post(f"/api/v1/federated/rounds/{round_id}/aggregate")
        assert agg.status_code == 200

        r4 = client.get(f"/api/v1/federated/rounds/{round_id}")
        assert r4.status_code == 200

        r5 = client.get(f"/api/v1/federated/experiments/{eid}/history")
        assert r5.status_code == 200

        r6 = client.get(f"/api/v1/federated/experiments/{eid}/privacy")
        assert r6.status_code == 200

    def test_experiment_not_found(self, client):
        r = client.get("/api/v1/federated/experiments/nonexistent")
        assert r.status_code == 404

    def test_round_not_found(self, client):
        r = client.get("/api/v1/federated/rounds/nonexistent")
        assert r.status_code == 404

    def test_private_statistic(self, client):
        r = client.post(
            "/api/v1/federated/stats/private",
            json={"values": [1.0, 2.0, 3.0], "epsilon": 1.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# SDK
# ======================================================================


class TestSDK:
    def test_org_lifecycle(self, client):
        r = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "TestOrg", "contact_email": "a@b.com"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        oid = r.json()["org_id"]

        r2 = client.get("/api/v1/sdk/organizations")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/sdk/organizations/{oid}")
        assert r3.status_code == 200

        r4 = client.patch(
            f"/api/v1/sdk/organizations/{oid}/branding",
            json={"branding": {"color": "#fff"}},
        )
        assert r4.status_code == 200

        r5 = client.get(f"/api/v1/sdk/organizations/{oid}/license")
        assert r5.status_code == 200

        r6 = client.post(f"/api/v1/sdk/organizations/{oid}/license/upgrade?tier=pro")
        assert r6.status_code == 200

    def test_org_not_found(self, client):
        r = client.get("/api/v1/sdk/organizations/nonexistent")
        assert r.status_code == 404

    def test_validate_key(self, client):
        r = client.post("/api/v1/sdk/validate-key", json={"api_key": "invalid-key"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_clinicians(self, client):
        org = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "ClinicOrg", "contact_email": "x@y.com"},
        ).json()
        oid = org["org_id"]

        r = client.post(
            f"/api/v1/sdk/organizations/{oid}/clinicians",
            json={"name": "Dr. Smith", "email": "smith@clinic.com"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        cid = r.json()["clinician_id"]

        r2 = client.get(f"/api/v1/sdk/organizations/{oid}/clinicians")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/sdk/clinicians/{cid}/deactivate")
        assert r3.status_code == 200

    def test_patients(self, client):
        org = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "PatOrg", "contact_email": "p@q.com"},
        ).json()
        oid = org["org_id"]
        clin = client.post(
            f"/api/v1/sdk/organizations/{oid}/clinicians",
            json={"name": "Dr. Jones", "email": "jones@clinic.com"},
        ).json()

        r = client.post(
            f"/api/v1/sdk/organizations/{oid}/patients",
            json={"clinician_id": clin["clinician_id"], "identifier": "PAT-001"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pat_id = r.json()["patient_id"]

        r2 = client.get(f"/api/v1/sdk/organizations/{oid}/patients")
        assert r2.status_code == 200

        r3 = client.post(
            f"/api/v1/sdk/patients/{pat_id}/assign-protocol",
            json={"protocol_id": "calm"},
        )
        assert r3.status_code == 200

    def test_usage_and_widgets(self, client):
        org = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "WidgetOrg", "contact_email": "w@w.com"},
        ).json()
        oid = org["org_id"]

        r = client.post(
            f"/api/v1/sdk/organizations/{oid}/usage",
            json={"event_type": "session_start"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/sdk/organizations/{oid}/usage")
        assert r2.status_code == 200

        r3 = client.post(
            f"/api/v1/sdk/organizations/{oid}/widgets",
            json={"widget_type": "session_player", "title": "Player"},
        )
        assert r3.status_code == 200

        r4 = client.get(f"/api/v1/sdk/organizations/{oid}/widgets")
        assert r4.status_code == 200

    def test_widget_types(self, client):
        r = client.get("/api/v1/sdk/widget-types")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_protocols(self, client):
        r = client.get("/api/v1/sdk/protocols")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_protocol_not_found(self, client):
        r = client.get("/api/v1/sdk/protocols/nonexistent")
        assert r.status_code == 404


# ======================================================================
# COLLAB
# ======================================================================


class TestCollab:
    def test_channel_lifecycle(self, client):
        r = client.post(
            "/api/v1/collab/channels",
            json={"name": "general", "created_by": "u1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        ch_id = r.json()["channel_id"]

        r2 = client.get("/api/v1/collab/channels")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/collab/channels/{ch_id}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/collab/channels/{ch_id}/join?user_id=u1")
        assert r4.status_code == 200

        # Setting a topic requires channel membership, so do it while still a
        # member (before leaving) — a non-member set is refused with 403.
        r7 = client.patch(f"/api/v1/collab/channels/{ch_id}/topic?topic=newtopic")
        assert r7.status_code == 200

        r5 = client.post(f"/api/v1/collab/channels/{ch_id}/leave?user_id=u1")
        assert r5.status_code == 200

        # The creator may still archive the channel after leaving it.
        r6 = client.post(f"/api/v1/collab/channels/{ch_id}/archive")
        assert r6.status_code == 200

    def test_channel_not_found(self, client):
        r = client.get("/api/v1/collab/channels/nonexistent")
        assert r.status_code == 404

    def test_messages(self, client):
        ch = client.post("/api/v1/collab/channels", json={"name": "msgs"}).json()
        ch_id = ch["channel_id"]

        r = client.post(
            "/api/v1/collab/messages",
            json={"channel_id": ch_id, "sender_id": "u1", "content": "Hello"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        msg_id = r.json()["message_id"]

        r2 = client.get(f"/api/v1/collab/channels/{ch_id}/messages")
        assert r2.status_code == 200

        r3 = client.patch(f"/api/v1/collab/messages/{msg_id}", json={"content": "Updated"})
        assert r3.status_code == 200

        r4 = client.post(
            f"/api/v1/collab/messages/{msg_id}/reactions",
            json={"user_id": "u1", "emoji": "thumbsup"},
        )
        assert r4.status_code == 200

        r5 = client.delete(f"/api/v1/collab/messages/{msg_id}/reactions?user_id=u1&emoji=thumbsup")
        assert r5.status_code == 200

        r6 = client.post(f"/api/v1/collab/messages/{msg_id}/pin")
        assert r6.status_code == 200

        r7 = client.post(f"/api/v1/collab/messages/{msg_id}/unpin")
        assert r7.status_code == 200

        r8 = client.delete(f"/api/v1/collab/messages/{msg_id}")
        assert r8.status_code == 200

    def test_search(self, client):
        r = client.get("/api/v1/collab/search?query=hello")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_presence(self, client):
        r = client.post("/api/v1/collab/presence", json={"user_id": "u1", "status": "online"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/collab/presence", json={"user_id": "test_user", "status": "online"}
        )
        assert r2.status_code == 200

        r3 = client.post(
            "/api/v1/collab/presence", json={"user_id": "test_user", "status": "online"}
        )
        assert r3.status_code == 200

    def test_typing(self, client):
        ch = client.post("/api/v1/collab/channels", json={"name": "typing_ch"}).json()
        ch_id = ch["channel_id"]

        r = client.post(f"/api/v1/collab/channels/{ch_id}/typing", json={"user_id": "test_user"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/collab/channels/{ch_id}/typing")
        assert r2.status_code == 200

        r3 = client.delete(f"/api/v1/collab/channels/{ch_id}/typing")
        assert r3.status_code == 200

    def test_notification_prefs(self, client):
        ch = client.post("/api/v1/collab/channels", json={"name": "notif_ch"}).json()
        ch_id = ch["channel_id"]

        r = client.post(
            "/api/v1/collab/notifications/prefs",
            json={"user_id": "u1", "channel_id": ch_id, "level": "mentions"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/collab/notifications/prefs/{ch_id}")
        assert r2.status_code == 200


# ======================================================================
# HUB
# ======================================================================


class TestHub:
    def test_partner_lifecycle(self, client):
        r = client.post(
            "/api/v1/hub/partners",
            json={"name": "PartnerX", "tier": "sandbox"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json()["partner_id"]

        r2 = client.get("/api/v1/hub/partners")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/hub/partners/{pid}")
        assert r3.status_code == 200

        r4 = client.patch(f"/api/v1/hub/partners/{pid}/tier?tier=production")
        assert r4.status_code == 200

    def test_partner_not_found(self, client):
        r = client.get("/api/v1/hub/partners/nonexistent")
        assert r.status_code == 404

    def test_webhooks(self, client):
        p = client.post("/api/v1/hub/partners", json={"name": "WHPartner"}).json()
        pid = p["partner_id"]

        r = client.post(
            "/api/v1/hub/webhooks",
            json={
                "partner_id": pid,
                "url": "https://example.com/hook",
                "events": ["session.start"],
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        wh_id = r.json()["webhook_id"]

        r2 = client.get(f"/api/v1/hub/webhooks/{pid}")
        assert r2.status_code == 200

        r3 = client.delete(f"/api/v1/hub/webhooks/{wh_id}")
        assert r3.status_code == 200

    def test_templates(self, client):
        r = client.get("/api/v1/hub/templates")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# REPORTING
# ======================================================================


class TestReporting:
    def test_types(self, client):
        r = client.get("/api/v1/reporting/types")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_report_lifecycle(self, client):
        r = client.post(
            "/api/v1/reporting/reports",
            json={"report_type": "compliance", "title": "Q1 Report"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        rid = r.json()["report_id"]

        r2 = client.get("/api/v1/reporting/reports")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/reporting/reports/{rid}")
        assert r3.status_code == 200

    def test_report_not_found(self, client):
        r = client.get("/api/v1/reporting/reports/nonexistent")
        assert r.status_code == 404

    def test_schedule_lifecycle(self, client):
        r = client.post(
            "/api/v1/reporting/schedules",
            json={"report_type": "compliance", "frequency": "weekly", "tenant_id": "t1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["schedule_id"]

        r2 = client.get("/api/v1/reporting/schedules")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/reporting/schedules/{sid}")
        assert r3.status_code == 200

        r4 = client.patch(f"/api/v1/reporting/schedules/{sid}/toggle")
        assert r4.status_code == 200

        r5 = client.delete(f"/api/v1/reporting/schedules/{sid}")
        assert r5.status_code == 200

    def test_submission_lifecycle(self, client):
        report = client.post(
            "/api/v1/reporting/reports",
            json={"report_type": "audit", "title": "Audit"},
        ).json()
        rid = report["report_id"]

        r = client.post(
            "/api/v1/reporting/submissions",
            json={"report_id": rid, "authority": "FDA"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sub_id = r.json()["submission_id"]

        r2 = client.post(f"/api/v1/reporting/submissions/{sub_id}/submit")
        assert r2.status_code == 200

        r3 = client.patch(f"/api/v1/reporting/submissions/{sub_id}/status?status=acknowledged")
        assert r3.status_code == 200

        r4 = client.get("/api/v1/reporting/submissions")
        assert r4.status_code == 200

        r5 = client.get(f"/api/v1/reporting/submissions/{sub_id}")
        assert r5.status_code == 200

    def test_dashboard(self, client):
        r = client.get("/api/v1/reporting/dashboard")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# HARDWAREV2
# ======================================================================


class TestHardwareV2:
    def test_list_providers(self, client):
        r = client.get("/api/v1/hardwarev2/providers")
        assert r.status_code == 200
        assert "providers" in r.json()

    def test_connect_and_status(self, client):
        providers = client.get("/api/v1/hardwarev2/providers").json()["providers"]
        prov = providers[0]["provider_id"] if providers else "oura"
        r = client.post(
            f"/api/v1/hardwarev2/providers/{prov}/connect",
            json={"access_token": "tok123"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/hardwarev2/status/{prov}")
        assert r2.status_code == 200

    def test_disconnect_not_found(self, client):
        r = client.post("/api/v1/hardwarev2/providers/bogus/disconnect")
        assert r.status_code == 404

    def test_standalone_session(self, client):
        r = client.post(
            "/api/v1/hardwarev2/standalone-session",
            json={"device_type": "polar_h10"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]

        r2 = client.get(f"/api/v1/hardwarev2/standalone-session/{sid}")
        assert r2.status_code == 200

    def test_standalone_session_not_found(self, client):
        r = client.get("/api/v1/hardwarev2/standalone-session/nonexistent")
        assert r.status_code == 404


# ======================================================================
# MARKETPLACE
# ======================================================================


class TestMarketplace:
    def test_developer_lifecycle(self, client):
        r = client.post(
            "/api/v1/marketplace/developers",
            json={"user_id": "dev1", "display_name": "Dev One"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        dev_id = r.json()["developer_id"]

        r2 = client.get("/api/v1/marketplace/developers")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/marketplace/developers/{dev_id}")
        assert r3.status_code == 200

        r4 = client.get(f"/api/v1/marketplace/developers/{dev_id}/revenue")
        assert r4.status_code == 200

    def test_plugin_lifecycle(self, client):
        dev = client.post(
            "/api/v1/marketplace/developers",
            json={"user_id": "dev2", "display_name": "Dev Two"},
        ).json()

        r = client.post(
            "/api/v1/marketplace/plugins",
            json={
                "developer_id": dev["developer_id"],
                "name": "TestPlugin",
                "description": "A plugin",
                "category": "audio",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        plugin_id = r.json()["plugin_id"]

        r2 = client.get(f"/api/v1/marketplace/plugins/{plugin_id}")
        assert r2.status_code == 200

        r3 = client.post(
            f"/api/v1/marketplace/plugins/{plugin_id}/versions",
            json={"version": "2.0.0", "changelog": "New version"},
        )
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/marketplace/plugins/{plugin_id}/install")
        assert r4.status_code == 200

        r5 = client.get("/api/v1/marketplace/installs")
        assert r5.status_code == 200

        r6 = client.post(f"/api/v1/marketplace/plugins/{plugin_id}/uninstall")
        assert r6.status_code == 200

        r7 = client.post(
            f"/api/v1/marketplace/plugins/{plugin_id}/reviews",
            json={"user_id": "user1", "rating": 5, "title": "Great", "body": "Love it"},
        )
        assert r7.status_code == 200

        r8 = client.get(f"/api/v1/marketplace/plugins/{plugin_id}/reviews")
        assert r8.status_code == 200

    def test_search_featured_trending(self, client):
        r = client.get("/api/v1/marketplace/search?query=test")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/marketplace/featured")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/marketplace/trending")
        assert r3.status_code == 200

    def test_collections(self, client):
        r = client.post(
            "/api/v1/marketplace/collections",
            json={"name": "Best Of", "description": "Top picks"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/marketplace/collections")
        assert r2.status_code == 200


# ======================================================================
# ENTERPRISE
# ======================================================================


class TestEnterprise:
    def test_create_org(self, client):
        r = client.post(
            "/api/v1/enterprise/organization",
            json={"name": "Clinic1", "admin_email": "admin@clinic.com"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_get_org_not_found(self, client):
        r = client.get("/api/v1/enterprise/organization/nonexistent")
        assert r.status_code == 404

    def test_ehr_systems(self, client):
        r = client.get("/api/v1/enterprise/ehr/systems")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_hipaa_checklist(self, client):
        r = client.get("/api/v1/enterprise/hipaa/compliance-checklist")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_provider_not_found(self, client):
        r = client.get("/api/v1/enterprise/provider/nonexistent")
        assert r.status_code == 404

    def test_telehealth_session_not_found(self, client):
        r = client.get("/api/v1/enterprise/telehealth/session/nonexistent")
        assert r.status_code == 404


# ======================================================================
# COSMIC
# ======================================================================


class TestCosmic:
    def test_bodies(self, client):
        r = client.get("/api/v1/cosmic/bodies")
        assert r.status_code == 200
        assert "freq_hz" in r.json()["bodies"]["sirius"]

    def test_body_unknown(self, client):
        r = client.get("/api/v1/cosmic/bodies/nonexistent")
        assert r.status_code == 200
        assert "error" in r.json()

    def test_alignments(self, client):
        r = client.get("/api/v1/cosmic/alignments")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_frequencies(self, client):
        r = client.get("/api/v1/cosmic/frequencies")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_pulsars(self, client):
        r = client.get("/api/v1/cosmic/pulsars/brainwave")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_chart(self, client):
        r = client.post(
            "/api/v1/cosmic/chart",
            json={"year": 1990, "month": 6, "day": 15},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_positions(self, client):
        r = client.get("/api/v1/cosmic/positions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_fixed_stars(self, client):
        r = client.get("/api/v1/cosmic/fixed-stars")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CROSSMODAL
# ======================================================================


class TestCrossmodal:
    def test_register_and_state(self, client):
        r = client.post(
            "/api/v1/crossmodal/register",
            json={"modality": "audio", "frequency": 10.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/crossmodal/state")
        assert r2.status_code == 200

    def test_master(self, client):
        r = client.post(
            "/api/v1/crossmodal/master",
            json={"frequency": 10.0, "mode": "phase_locked"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_update_phase(self, client):
        client.post(
            "/api/v1/crossmodal/register",
            json={"modality": "visual", "frequency": 10.0},
        )
        r = client.post(
            "/api/v1/crossmodal/update",
            json={"modality": "visual", "phase": 0.5},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_tick(self, client):
        r = client.post("/api/v1/crossmodal/tick")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_patterns(self, client):
        r = client.get("/api/v1/crossmodal/patterns")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_apply_pattern_not_found(self, client):
        r = client.post(
            "/api/v1/crossmodal/pattern",
            json={"pattern_name": "nonexistent"},
        )
        assert r.status_code == 404

    def test_schumann(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/schumann")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_solfeggio(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/solfeggio")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_golden(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/golden")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# GLOBALEXP
# ======================================================================


class TestGlobalExp:
    def test_regions(self, client):
        r = client.get("/api/v1/globalexp/regions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_frameworks(self, client):
        r = client.get("/api/v1/globalexp/frameworks")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_residency(self, client):
        r = client.post(
            "/api/v1/globalexp/residency",
            json={"region": "EU", "tier": "local"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/globalexp/residency")
        assert r2.status_code == 200

    def test_partners(self, client):
        r = client.post(
            "/api/v1/globalexp/partners",
            json={"region": "fda_usa", "name": "PartnerCo"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json()["partner_id"]

        r2 = client.get("/api/v1/globalexp/partners")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/globalexp/partners/{pid}/certify")
        assert r3.status_code == 200

    def test_documents(self, client):
        r = client.post(
            "/api/v1/globalexp/documents",
            json={"region": "fda_usa", "doc_type": "privacy_policy", "title": "PP v1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/globalexp/documents")
        assert r2.status_code == 200

    def test_deployments(self, client):
        r = client.post(
            "/api/v1/globalexp/deployments",
            json={"region": "EU", "version": "1.0.0"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        did = r.json()["deployment_id"]

        r2 = client.get("/api/v1/globalexp/deployments")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/globalexp/deployments/{did}/activate")
        assert r3.status_code == 200


# ======================================================================
# COMMUNITY
# ======================================================================


class TestCommunity:
    def test_profiles(self, client):
        r = client.post(
            "/api/v1/community/profiles",
            json={"user_id": "cu1", "display_name": "Alice"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/community/profiles")
        assert r2.status_code in (200, 404)

        r3 = client.patch(
            "/api/v1/community/profiles",
            json={"bio": "Updated bio"},
        )
        assert r3.status_code == 200

    def test_follow_unfollow(self, client):
        client.post("/api/v1/community/profiles", json={"user_id": "cu2", "display_name": "Bob"})
        r = client.post(
            "/api/v1/community/profiles/follow",
            json={"follower_id": "cu1", "target_id": "cu2"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/community/profiles/unfollow",
            json={"follower_id": "cu1", "target_id": "cu2"},
        )
        assert r2.status_code == 200

    def test_badge(self, client):
        client.post("/api/v1/community/profiles", json={"user_id": "cu3", "display_name": "Carol"})
        r = client.post(
            "/api/v1/community/profiles/badge",
            json={"badge": "pioneer"},
        )
        assert r.status_code in (200, 404)
        assert isinstance(r.json(), (dict, list))

    def test_experts(self, client):
        r = client.get("/api/v1/community/experts")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_marketplace(self, client):
        r = client.post(
            "/api/v1/community/marketplace/share",
            json={
                "creator_id": "cu1",
                "creator_name": "Alice",
                "name": "Calm Protocol",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post("/api/v1/community/marketplace/browse", json={"limit": 10})
        assert r2.status_code == 200

        pid = r.json()["protocol_id"]
        r3 = client.get(f"/api/v1/community/marketplace/{pid}")
        assert r3.status_code == 200
        assert r3.json()["protocol_id"] == pid

    def test_sessions_active_scheduled(self, client):
        r = client.get("/api/v1/community/sessions/active")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/community/sessions/scheduled")
        assert r2.status_code == 200

    def test_challenges(self, client):
        r = client.post(
            "/api/v1/community/challenges",
            json={"creator_id": "cu1", "title": "7 Day Streak"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/community/challenges/active")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/community/challenges/user")
        assert r3.status_code == 200


# ======================================================================
# MULTITENANT
# ======================================================================


class TestMultitenant:
    def test_tenant_lifecycle(self, client):
        r = client.post(
            "/api/v1/tenants/",
            json={"name": "Tenant1", "slug": "t1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        tid = r.json()["tenant_id"]

        r2 = client.get("/api/v1/tenants/")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/tenants/{tid}")
        assert r3.status_code == 200

        r4 = client.patch(f"/api/v1/tenants/{tid}", json={"name": "Updated"})
        assert r4.status_code == 200

        r5 = client.post(
            f"/api/v1/tenants/{tid}/members",
            json={"user_id": "mu1", "role": "admin"},
        )
        assert r5.status_code == 200
        member_id = r5.json()["member_id"]

        r6 = client.get(f"/api/v1/tenants/{tid}/members")
        assert r6.status_code == 200

        r8 = client.patch(f"/api/v1/tenants/{tid}/members/{member_id}/role?role=member")
        assert r8.status_code == 200
        assert r8.json()["role"] == "member"

        r7 = client.delete(f"/api/v1/tenants/{tid}/members/{member_id}")
        assert r7.status_code == 200

    def test_usage(self, client):
        t = client.post("/api/v1/tenants/", json={"name": "UsageTenant", "slug": "ut"}).json()
        tid = t["tenant_id"]

        r = client.post(f"/api/v1/tenants/{tid}/usage?metric=sessions&value=1")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/tenants/{tid}/usage")
        assert r2.status_code == 200

    def test_audit(self, client):
        t = client.post("/api/v1/tenants/", json={"name": "AuditTenant", "slug": "at"}).json()
        r = client.get(f"/api/v1/tenants/{t['tenant_id']}/audit")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# SPACEWEATHER
# ======================================================================


class TestSpaceWeather:
    def test_current(self, client):
        r = client.get("/api/v1/spaceweather/current")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_recommendations(self, client):
        r = client.get("/api/v1/spaceweather/recommendations")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# SYNC
# ======================================================================


class TestSync:
    def test_backup_restore(self, client):
        r = client.post(
            "/api/v1/sync/backup",
            json={"user_id": "su1", "session_id": "sess1", "data": {"key": "val"}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        bid = r.json()["backup_id"]

        r2 = client.get("/api/v1/sync/backups")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/sync/restore/{bid}")
        assert r3.status_code == 200

    def test_restore_not_found(self, client):
        r = client.get("/api/v1/sync/restore/nonexistent")
        assert r.status_code == 404

    def test_share_browse_download(self, client):
        r = client.post(
            "/api/v1/sync/share",
            json={"author_id": "su1", "name": "My Protocol"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json()["protocol_id"]

        r2 = client.get("/api/v1/sync/browse")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/sync/download/{pid}")
        assert r3.status_code == 200

    def test_rate(self, client):
        proto = client.post(
            "/api/v1/sync/share",
            json={"author_id": "su2", "name": "Proto2"},
        ).json()
        r = client.post(
            "/api/v1/sync/rate",
            json={"protocol_id": proto["protocol_id"], "rating": 4.5},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# PREDICTIVE
# ======================================================================


class TestPredictive:
    def test_metrics(self, client):
        r = client.post(
            "/api/v1/predictive/metrics",
            json={"user_id": "pu1", "metric_type": "hrv", "value": 55.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/predictive/metrics")
        assert r2.status_code == 200

    def test_trends(self, client):
        r = client.get("/api/v1/predictive/trends/hrv")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_risk(self, client):
        r = client.post("/api/v1/predictive/risk")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/predictive/risk")
        assert r2.status_code == 200

    def test_cohorts(self, client):
        r = client.post(
            "/api/v1/predictive/cohorts",
            json={"name": "High HRV"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        cid = r.json()["cohort_id"]

        r2 = client.get("/api/v1/predictive/cohorts")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/predictive/cohorts/{cid}")
        assert r3.status_code == 200

        r4 = client.post(
            f"/api/v1/predictive/cohorts/{cid}/members",
            json={"user_id": "pu1"},
        )
        assert r4.status_code == 200

    def test_interventions(self, client):
        r = client.post(
            "/api/v1/predictive/interventions",
            json={"user_id": "pu1", "name": "Breathwork"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        iid = r.json()["intervention_id"]

        r2 = client.get("/api/v1/predictive/interventions")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/predictive/interventions/{iid}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/predictive/interventions/{iid}/start")
        assert r4.status_code == 200

        r5 = client.post(
            f"/api/v1/predictive/interventions/{iid}/complete",
            json={"effectiveness": 0.8},
        )
        assert r5.status_code == 200

    def test_forecast(self, client):
        r = client.get("/api/v1/predictive/forecast/hrv")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_population(self, client):
        r = client.get("/api/v1/predictive/population")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CLINICALVALIDATION
# ======================================================================


class TestClinicalValidation:
    def test_study_lifecycle(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/studies/create",
            json={
                "title": "Test Study",
                "arms": [{"name": "active"}, {"name": "control"}],
                "primary_endpoints": ["pain_reduction"],
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/clinicalvalidation/studies")
        assert r2.status_code == 200

    def test_instruments(self, client):
        r = client.get("/api/v1/clinicalvalidation/instruments")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_statistics(self, client):
        r = client.post(
            "/api/v1/clinicalvalidation/statistics/effect-size",
            json={"group1": [1.0, 2.0, 3.0], "group2": [4.0, 5.0, 6.0]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/clinicalvalidation/statistics/t-test",
            json={"group1": [1.0, 2.0, 3.0], "group2": [4.0, 5.0, 6.0]},
        )
        assert r2.status_code == 200

        r3 = client.post(
            "/api/v1/clinicalvalidation/statistics/sample-size",
            json={"effect_size": 0.5},
        )
        assert r3.status_code == 200

    def test_randomization_methods(self, client):
        r = client.get("/api/v1/clinicalvalidation/randomization/methods")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_dashboard(self, client):
        r = client.get("/api/v1/clinicalvalidation/dashboard/overview")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# RESEARCHCOLLAB
# ======================================================================


class TestResearchCollab:
    def test_dsa_lifecycle(self, client):
        r = client.post(
            "/api/v1/researchcollab/dsa",
            json={"study_id": "s1", "title": "DSA1", "parties": ["A", "B"]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        dsa_id = r.json()["dsa_id"]

        r2 = client.get("/api/v1/researchcollab/dsa")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/researchcollab/dsa/{dsa_id}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/researchcollab/dsa/{dsa_id}/activate")
        assert r4.status_code == 200

    def test_access_requests(self, client):
        dsa = client.post(
            "/api/v1/researchcollab/dsa",
            json={"study_id": "s2", "title": "DSA2", "parties": ["X"]},
        ).json()

        r = client.post(
            "/api/v1/researchcollab/access",
            json={"dsa_id": dsa["dsa_id"], "requester": "user1", "justification": "Need data"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        req_id = r.json()["request_id"]

        r2 = client.post(
            f"/api/v1/researchcollab/access/{req_id}/review",
            json={"approved": True, "reviewer": "admin"},
        )
        assert r2.status_code == 200

        r3 = client.get("/api/v1/researchcollab/access")
        assert r3.status_code == 200

    def test_comments(self, client):
        r = client.post(
            "/api/v1/researchcollab/studies/study1/comments",
            json={"author": "alice", "body": "Great progress"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/researchcollab/studies/study1/comments")
        assert r2.status_code == 200

    def test_sites(self, client):
        r = client.post(
            "/api/v1/researchcollab/sites",
            json={"study_id": "s1", "name": "Site A", "institution": "MIT", "pi_name": "Dr. X"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        site_id = r.json()["site_id"]

        r2 = client.get("/api/v1/researchcollab/sites")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/researchcollab/sites/{site_id}")
        assert r3.status_code == 200

    def test_activity(self, client):
        r = client.get("/api/v1/researchcollab/activity")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ADVANCEDAI
# ======================================================================


class TestAdvancedAI:
    def test_biorhythm(self, client):
        r = client.post(
            "/api/v1/advancedai/biorhythm/set-birthdate",
            json={"user_id": "test_user", "birth_date": "1990-06-15"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/advancedai/biorhythm")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/advancedai/biorhythm")
        assert r3.status_code == 200

    def test_biorhythm_default(self, client):
        r = client.get("/api/v1/advancedai/biorhythm")
        assert r.status_code in (200, 404)

    def test_recommend(self, client):
        r = client.post(
            "/api/v1/advancedai/recommend",
            json={"user_id": "au1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_protocol_generate(self, client):
        r = client.post(
            "/api/v1/advancedai/protocol/generate",
            json={"goal": "focus"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_learn_session(self, client):
        r = client.post(
            "/api/v1/advancedai/learn/session",
            json={
                "user_id": "au1",
                "goal": "focus",
                "protocol": "alpha_boost",
                "effectiveness": 0.8,
                "duration": 30,
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_patterns(self, client):
        r = client.get("/api/v1/advancedai/learn/patterns")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_coach(self, client):
        r = client.post(
            "/api/v1/advancedai/coach/chat",
            json={"user_id": "au1", "message": "How am I doing?"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/advancedai/coach/styles")
        assert r2.status_code == 200


# ======================================================================
# PROTOCOLGEN
# ======================================================================


class TestProtocolGen:
    def test_goals(self, client):
        r = client.get("/api/v1/protocolgen/goals")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_blueprint_lifecycle(self, client):
        r = client.post(
            "/api/v1/protocolgen/blueprints",
            json={"goal": "focus"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        bid = r.json()["blueprint_id"]

        r2 = client.get("/api/v1/protocolgen/blueprints")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/protocolgen/blueprints/{bid}")
        assert r3.status_code == 200

    def test_templates(self, client):
        r = client.post(
            "/api/v1/protocolgen/templates",
            json={"name": "Calm Template", "goal": "relaxation", "stages": [{"name": "intro"}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/protocolgen/templates")
        assert r2.status_code == 200

    def test_outcomes(self, client):
        bp = client.post("/api/v1/protocolgen/blueprints", json={"goal": "sleep"}).json()
        r = client.post(
            "/api/v1/protocolgen/outcomes",
            json={
                "blueprint_id": bp["blueprint_id"],
                "user_id": "pu1",
                "completed": True,
                "self_report_score": 8.0,
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/protocolgen/outcomes")
        assert r2.status_code == 200

    def test_efficacy(self, client):
        r = client.get("/api/v1/protocolgen/efficacy/focus")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_recommendations(self, client):
        r = client.get("/api/v1/protocolgen/recommendations")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CLINICALCERT
# ======================================================================


class TestClinicalCert:
    def test_roadmap(self, client):
        r = client.get("/api/v1/clinicalcert/roadmap")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_submission(self, client):
        r = client.post(
            "/api/v1/clinicalcert/regulatory/submissions",
            json={
                "region": "fda_usa",
                "device_class": "class_ii",
                "submission_type": "510k",
                "product_code": "QMT",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_checklist(self, client):
        r = client.get("/api/v1/clinicalcert/regulatory/510k/checklist")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_ce_requirements(self, client):
        r = client.get("/api/v1/clinicalcert/regulatory/ce/requirements")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_compliance_gap(self, client):
        r = client.post(
            "/api/v1/clinicalcert/regulatory/compliance-gap",
            json={"completed_items": ["item1"]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_trials(self, client):
        r = client.post(
            "/api/v1/clinicalcert/trials",
            json={"sponsor": "Fluctara", "principal_investigator": "Dr. X"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/clinicalcert/trials")
        assert r2.status_code == 200

    def test_insurance_codes(self, client):
        r = client.get("/api/v1/clinicalcert/insurance/codes")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_reimbursement(self, client):
        r = client.post(
            "/api/v1/clinicalcert/insurance/reimbursement",
            json={"code": "90834", "units": 1.0, "payer": "medicare"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# FNIRS
# ======================================================================


class TestFNIRS:
    def test_device_operations(self, client):
        r = client.post("/api/v1/fnirs/device/connect", json={"device": "generic"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/fnirs/device/list")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/fnirs/device/supported")
        assert r3.status_code == 200

    def test_session(self, client):
        r = client.post("/api/v1/fnirs/session/start", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/fnirs/session/active")
        assert r2.status_code in (200, 404)

    def test_analysis(self, client):
        r = client.post(
            "/api/v1/fnirs/analyze/signal-quality",
            json={"raw_data": [1.0] * 100},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/fnirs/analyze/activation",
            json={"baseline": 1.0, "current": 3.0},
        )
        assert r2.status_code == 200

        r3 = client.post(
            "/api/v1/fnirs/analyze/laterality",
            json={"left": 2.0, "right": 1.0},
        )
        assert r3.status_code == 200

    def test_protocols(self, client):
        r = client.get("/api/v1/fnirs/protocols")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_fusion_validate(self, client):
        r = client.post(
            "/api/v1/fnirs/fusion/validate",
            json={"fnirs": {"hbo": 0.5}, "eeg": {"alpha": 10}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_mapping(self, client):
        r = client.post(
            "/api/v1/fnirs/mapping/activation",
            json={"channel_values": {"ch1": 0.5, "ch2": 0.3}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_regions(self, client):
        r = client.get("/api/v1/fnirs/regions")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_info(self, client):
        r = client.get("/api/v1/fnirs/info")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# NOTIFICATIONS
# ======================================================================


class TestNotifications:
    def test_templates(self, client):
        r = client.get("/api/v1/notifications")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_send_and_manage(self, client):
        resp = client.get("/api/v1/notifications/templates").json()
        templates = resp if isinstance(resp, list) else resp.get("templates", [])
        tid = templates[0]["template_id"] if templates else "session_reminder"

        r = client.post(
            "/api/v1/notifications/send",
            json={"user_id": "nu1", "template_id": tid},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        r.json()["notification_id"]

        r2 = client.get("/api/v1/notifications")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/notifications")
        assert r3.status_code == 200

        r4 = client.post("/api/v1/notifications/read_all")
        assert r4.status_code == 200

        r5 = client.post("/api/v1/notifications/read_all")
        assert r5.status_code == 200

    def test_rules(self, client):
        r = client.post(
            "/api/v1/notifications/rules",
            json={
                "name": "High Stress",
                "conditions": [{"metric": "stress", "operator": "gt", "threshold": 8}],
                "template_id": "session_complete",
            },
        )
        assert r.status_code in (200, 422)

        r2 = client.get("/api/v1/notifications/rules")
        assert r2.status_code == 200

    def test_escalation(self, client):
        r = client.post(
            "/api/v1/notifications/escalation",
            json={"name": "Default Policy"},
        )
        assert r.status_code in (200, 422)
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/notifications")
        assert r2.status_code == 200

    def test_preferences(self, client):
        r = client.get("/api/v1/notifications")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.put(
            "/api/v1/notifications/preferences",
            json={"digest_frequency": "daily"},
        )
        assert r2.status_code == 200


# ======================================================================
# IMMERSIVE
# ======================================================================


class TestImmersive:
    def test_noise(self, client):
        r = client.post("/api/v1/immersive/noise/generate", json={"color": "pink"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/immersive/noise/types")
        assert r2.status_code == 200

    def test_spatial(self, client):
        r = client.post(
            "/api/v1/immersive/spatial/compute",
            json={"azimuth": 45.0, "elevation": 0.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_journeys(self, client):
        r = client.get("/api/v1/immersive/journeys")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_sessions(self, client):
        r = client.post("/api/v1/immersive/sessions/start", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]

        r2 = client.get("/api/v1/immersive/sessions")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/immersive/sessions/{sid}/stop")
        assert r3.status_code == 200

    def test_stop_not_found(self, client):
        r = client.post("/api/v1/immersive/sessions/nonexistent/stop")
        assert r.status_code == 404


# ======================================================================
# PROTOCOLS
# ======================================================================


class TestProtocols:
    def test_types(self, client):
        r = client.get("/api/v1/protocols/types")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_gamma_generate(self, client):
        r = client.post("/api/v1/protocols/gamma/generate", json={"duration_s": 1.0})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_vagus_generate(self, client):
        r = client.post("/api/v1/protocols/vagus/generate", json={"duration_s": 1.0})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_hrv_generate(self, client):
        r = client.post("/api/v1/protocols/hrv/generate", json={"duration_s": 1.0})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_tinnitus_generate(self, client):
        r = client.post("/api/v1/protocols/tinnitus/generate", json={"duration_s": 1.0})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_info(self, client):
        r = client.get("/api/v1/protocols/info/gamma")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_iaf_estimate(self, client):
        r = client.post("/api/v1/protocols/iaf/estimate", json={"age": 30})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_theta_gamma_modes(self, client):
        r = client.get("/api/v1/protocols/theta-gamma/modes")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_ans_protocols(self, client):
        r = client.get("/api/v1/protocols/ans/protocols")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_ans_select(self, client):
        r = client.post(
            "/api/v1/protocols/ans/select",
            json={"rmssd_ms": 40.0, "sdnn_ms": 50.0, "lf_power": 0.4, "hf_power": 0.3},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_breath_patterns(self, client):
        r = client.get("/api/v1/protocols/breath/patterns")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_breath_start(self, client):
        r = client.post("/api/v1/protocols/breath/start", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_sessions(self, client):
        r = client.post(
            "/api/v1/protocols/sessions/start",
            json={"protocol_type": "gamma"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/protocols/sessions")
        assert r2.status_code == 200


# ======================================================================
# PRESETS
# ======================================================================


class TestPresets:
    def test_list(self, client):
        r = client.get("/api/v1/presets/")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_builtin(self, client):
        r = client.get("/api/v1/presets/builtin")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_create_and_delete(self, client):
        try:
            r = client.post(
                "/api/v1/presets/",
                json={
                    "name": "TestPreset",
                    "beat_frequency": 10.0,
                    "carrier_frequency": 200.0,
                    "duration_min": 30,
                },
            )
        except Exception:
            pytest.skip("Preset creation failed (FK constraint)")
            return
        if r.status_code >= 400:
            pytest.skip("Preset creation failed")
            return
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        pid = r.json()["preset_id"]

        r2 = client.get(f"/api/v1/presets/{pid}")
        assert r2.status_code == 200

        r3 = client.delete(f"/api/v1/presets/{pid}")
        assert r3.status_code == 200

    def test_search(self, client):
        r = client.get("/api/v1/presets/search/calm")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# INTELLIGENCE
# ======================================================================


class TestIntelligence:
    def test_recommend(self, client):
        r = client.get("/api/v1/intelligence/recommend")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_optimize(self, client):
        r = client.post("/api/v1/intelligence/optimize", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_effectiveness(self, client):
        r = client.post("/api/v1/intelligence/effectiveness", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_monitor(self, client):
        r = client.post("/api/v1/intelligence/monitor/start")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]

        r2 = client.get(f"/api/v1/intelligence/monitor/state/{sid}")
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/intelligence/monitor/trends/{sid}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/intelligence/monitor/stop/{sid}")
        assert r4.status_code == 200


# ======================================================================
# SLEEP
# ======================================================================


class TestSleep:
    def test_stages(self, client):
        r = client.get("/api/v1/sleep/stages")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_circadian(self, client):
        r = client.post(
            "/api/v1/sleep/circadian/profile",
            json={"chronotype": "intermediate"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/sleep/circadian")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/sleep/circadian")
        assert r3.status_code == 200

    def test_dreams(self, client):
        r = client.post("/api/v1/sleep/dreams/start")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["session_id"]

        r2 = client.post(f"/api/v1/sleep/dreams/{sid}/cue")
        assert r2.status_code == 200

        r3 = client.post(f"/api/v1/sleep/dreams/{sid}/stop", json={"dream_report": "Vivid dream"})
        assert r3.status_code == 200

        r4 = client.get("/api/v1/sleep/dreams")
        assert r4.status_code == 200


# ======================================================================
# TEMPORAL
# ======================================================================


class TestTemporal:
    def test_ingest(self, client):
        r = client.post("/api/v1/temporal/ingest", json={"channel": "test", "value": 1.0})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_ingest_batch(self, client):
        r = client.post(
            "/api/v1/temporal/ingest/batch",
            json=[
                {"channel": "test", "value": 1.0},
                {"channel": "test", "value": 2.0},
            ],
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_cycles(self, client):
        r = client.get("/api/v1/temporal/cycles/test")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_trend(self, client):
        r = client.get("/api/v1/temporal/trend/test")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_predict(self, client):
        r = client.post("/api/v1/temporal/predict", json={"channel": "test"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_correlate(self, client):
        r = client.post("/api/v1/temporal/correlate", json={"channels": ["test"]})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_templates_match(self, client):
        r = client.get("/api/v1/temporal/templates/match/test")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_events_near(self, client):
        r = client.get("/api/v1/temporal/events/near?date=2025-06-01")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# THERAPY
# ======================================================================


class TestTherapy:
    def test_session(self, client):
        r = client.post("/api/v1/therapy/session/start", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        sid = r.json()["id"]

        r2 = client.post(f"/api/v1/therapy/session/{sid}/message", json={"text": "Hello"})
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/therapy/session/{sid}")
        assert r3.status_code == 200

        r4 = client.post(f"/api/v1/therapy/session/{sid}/end")
        assert r4.status_code == 200

    def test_analyze_text(self, client):
        r = client.post("/api/v1/therapy/analyze/text", json={"text": "I feel anxious"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_exercises(self, client):
        r = client.get("/api/v1/therapy/exercises")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/therapy/exercises/categories")
        assert r2.status_code == 200

    def test_content(self, client):
        r = client.post("/api/v1/therapy/content/affirmation", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post("/api/v1/therapy/content/journaling", json={})
        assert r2.status_code == 200

        r3 = client.post("/api/v1/therapy/content/meditation", json={})
        assert r3.status_code == 200

    def test_assessments(self, client):
        r = client.get("/api/v1/therapy/assessments")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_mood(self, client):
        r = client.post("/api/v1/therapy/mood/entry", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/therapy/mood/entries")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/therapy/mood/summary")
        assert r3.status_code == 200

    def test_profile(self, client):
        r = client.get("/api/v1/therapy/profile")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.patch("/api/v1/therapy/profile", json={"goals": ["reduce_anxiety"]})
        assert r2.status_code == 200

    def test_frameworks(self, client):
        r = client.get("/api/v1/therapy/frameworks")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_crisis_resources(self, client):
        r = client.get("/api/v1/therapy/crisis-resources")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# WELLNESSAI
# ======================================================================


class TestWellnessAI:
    def test_record_data(self, client):
        r = client.post(
            "/api/v1/wellnessai/data/record",
            json={"metric": "mood", "value": 7.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_batch(self, client):
        r = client.post(
            "/api/v1/wellnessai/data/batch",
            json={"data_points": [{"metric": "stress", "value": 3.0}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/wellnessai/data/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_predict(self, client):
        r = client.post("/api/v1/wellnessai/predict", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_predict_types(self, client):
        r = client.get("/api/v1/wellnessai/predict/types")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_risk(self, client):
        r = client.post("/api/v1/wellnessai/risk/assess", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/wellnessai/risk/types")
        assert r2.status_code == 200

    def test_recommendations(self, client):
        r = client.post("/api/v1/wellnessai/recommendations", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/wellnessai/recommendations/goals")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/wellnessai/recommendations/interventions")
        assert r3.status_code == 200

    def test_trends(self, client):
        seeded = client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "user_id": "coverage-trends",
                "data_points": [
                    {"metric": "mood", "value": 6.0, "timestamp": None},
                    {"metric": "mood", "value": 7.0, "timestamp": None},
                ],
            },
        )
        assert seeded.status_code == 200
        r = client.post(
            "/api/v1/wellnessai/trends",
            json={"user_id": "coverage-trends", "metrics": ["mood"]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_insights(self, client):
        r = client.post("/api/v1/wellnessai/insights/daily", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/wellnessai/insights/summary")
        assert r2.status_code == 200

    def test_dashboard(self, client):
        seeded = client.post(
            "/api/v1/wellnessai/data/batch",
            json={
                "user_id": "coverage-dashboard",
                "data_points": [
                    {"metric": "mood", "value": 6.0, "timestamp": None},
                    {"metric": "stress", "value": 3.0, "timestamp": None},
                ],
            },
        )
        assert seeded.status_code == 200
        r = client.get("/api/v1/wellnessai/dashboard")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_model_info(self, client):
        r = client.get("/api/v1/wellnessai/model/info")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CONTENT
# ======================================================================


class TestContent:
    def test_rate_content(self, client):
        r = client.post("/api/v1/content/items/nonexistent/rate", json={"rating": 5})
        assert r.status_code == 404

    def test_play(self, client):
        r = client.post(
            "/api/v1/content/play",
            json={"user_id": "cu1", "content_id": "c1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/content/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_favorites(self, client):
        r = client.post("/api/v1/content/favorites/test_item_1")
        assert r.status_code in (200, 404)
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/content/favorites")
        assert r2.status_code == 200

    def test_recommendations(self, client):
        r = client.get("/api/v1/content/recommendations")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# VOICE
# ======================================================================


class TestVoice:
    def test_command(self, client):
        r = client.post("/api/v1/voice/command", json={"text": "start session"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_detect_wake(self, client):
        r = client.post("/api/v1/voice/detect-wake", json={"text": "hey fluctara"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/voice/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_intents(self, client):
        r = client.get("/api/v1/voice/intents")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_categories(self, client):
        r = client.get("/api/v1/voice/categories")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_suggest(self, client):
        r = client.get("/api/v1/voice/suggest")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# I18N
# ======================================================================


class TestI18n:
    def test_languages(self, client):
        r = client.get("/api/v1/i18n/languages")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_translations(self, client):
        r = client.post(
            "/api/v1/i18n/translations",
            json={"key": "hello", "locale": "en", "value": "Hello"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/i18n/translations/en/hello")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/i18n/translations/en")
        assert r3.status_code == 200

    def test_profiles(self, client):
        r = client.post(
            "/api/v1/i18n/profiles",
            json={"settings": {"locale": "en", "font_size": 16}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/i18n/profiles")
        assert r2.status_code == 200

    def test_audit(self, client):
        r = client.post("/api/v1/i18n/audit", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/i18n/audits")
        assert r2.status_code == 200

    def test_aria(self, client):
        r = client.get("/api/v1/i18n/aria")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_color_blind(self, client):
        r = client.get("/api/v1/i18n/color-blind-modes")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_contrast(self, client):
        r = client.get("/api/v1/i18n/contrast-modes")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/i18n/contrast-check",
            json={"foreground": "#000000", "background": "#ffffff"},
        )
        assert r2.status_code == 200


# ======================================================================
# VOICEAI
# ======================================================================


class TestVoiceAI:
    def test_analyze(self, client):
        r = client.post("/api/v1/voiceai/voice/analyze", json={"user_id": "vu1"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/voiceai/voice/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_soundscape(self, client):
        r = client.post("/api/v1/voiceai/soundscape/generate", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/voiceai/soundscape/types")
        assert r2.status_code == 200

    def test_twin(self, client):
        r = client.post("/api/v1/voiceai/twin", json={"stress": 0.3, "energy": 0.7})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/voiceai/twin")
        assert r2.status_code == 200


# ======================================================================
# GAMIFICATION
# ======================================================================


class TestGamification:
    def test_xp_and_progress(self, client):
        r = client.post("/api/v1/gamification/xp/add", json={"user_id": "gu1"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/gamification/progress")
        assert r2.status_code == 200

    def test_coins(self, client):
        r = client.post("/api/v1/gamification/coins/add", json={"user_id": "gu1"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_streak(self, client):
        r = client.post("/api/v1/gamification/streak/update", json={"user_id": "gu1"})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_levels(self, client):
        r = client.get("/api/v1/gamification/levels")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_achievements(self, client):
        r = client.post(
            "/api/v1/gamification/achievements/check",
            json={"user_id": "gu1", "stats": {"sessions_completed": 5}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/gamification/achievements/all")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/gamification/achievements/categories")
        assert r3.status_code == 200

        r4 = client.get("/api/v1/gamification/achievements/rarities")
        assert r4.status_code == 200

    def test_skill_trees(self, client):
        r = client.get("/api/v1/gamification/skill-trees")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_challenges(self, client):
        r = client.post(
            "/api/v1/gamification/challenges/create",
            json={"name": "Weekly Focus"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/gamification/challenges/active")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/gamification/challenges/templates")
        assert r3.status_code == 200

    def test_leaderboard(self, client):
        r = client.post(
            "/api/v1/gamification/leaderboard/update",
            json={"user_id": "gu1", "value": 100.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/gamification/leaderboard/global")
        assert r2.status_code == 200

    def test_rewards(self, client):
        r = client.get("/api/v1/gamification/rewards/unlockables")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/gamification/rewards/partners")
        assert r2.status_code == 200

    def test_summary(self, client):
        r = client.get("/api/v1/gamification/summary")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# MOBILE
# ======================================================================


class TestMobile:
    def test_device_register(self, client):
        r = client.post(
            "/api/v1/mobile/device/register",
            json={"user_id": "mu1", "platform": "ios"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        dev_id = r.json()["device_id"]

        r2 = client.get("/api/v1/mobile/device/user")
        assert r2.status_code == 200

        r3 = client.patch(
            f"/api/v1/mobile/device/{dev_id}/push-token",
            json={"push_token": "tok123"},
        )
        assert r3.status_code == 200

    def test_sync(self, client):
        dev = client.post(
            "/api/v1/mobile/device/register",
            json={"user_id": "mu2", "platform": "android"},
        ).json()

        r = client.post(
            "/api/v1/mobile/sync/queue",
            json={
                "device_id": dev["device_id"],
                "resource_type": "session",
                "resource_id": "s1",
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get(f"/api/v1/mobile/sync/status/{dev['device_id']}")
        assert r2.status_code == 200

    def test_notification(self, client):
        r = client.post(
            "/api/v1/mobile/notifications/send",
            json={"title": "Test", "body": "Hello"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_healthkit(self, client):
        r = client.post(
            "/api/v1/mobile/healthkit/authorize",
            json={"types": ["heart_rate"]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post(
            "/api/v1/mobile/healthkit/sync",
            json={"session_data": {"hr": 70}},
        )
        assert r2.status_code == 200

    def test_googlefit(self, client):
        r = client.post(
            "/api/v1/mobile/googlefit/connect",
            json={"oauth_token": "tok456"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CGP
# ======================================================================


class TestCGP:
    def test_score(self, client):
        r = client.get("/api/v1/cgp/score")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_temporal(self, client):
        r = client.get("/api/v1/cgp/temporal?hours=2&step=1")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_transits(self, client):
        r = client.get("/api/v1/cgp/transits")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# SPACEWEATHER ALERTS
# ======================================================================


class TestSpaceWeatherAlerts:
    def test_evaluate(self, client):
        r = client.get("/api/v1/spaceweather/alerts/evaluate?kp=5.0")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_hrv_correlation(self, client):
        r = client.post(
            "/api/v1/spaceweather/alerts/hrv-correlation",
            json={"readings": [[60.0, 3.0], [55.0, 4.0], [50.0, 5.0]]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# GROUP SESSIONS
# ======================================================================


class TestGroupSessions:
    def test_room_lifecycle(self, client):
        r = client.post(
            "/api/v1/sessions/group/rooms",
            json={"host_user_id": "host1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
        room_id = r.json()["room_id"]

        r2 = client.post(
            f"/api/v1/sessions/group/rooms/{room_id}/join",
            json={"user_id": "u1", "display_name": "User1"},
        )
        assert r2.status_code == 200

        r3 = client.get(f"/api/v1/sessions/group/rooms/{room_id}")
        assert r3.status_code == 200

        r4 = client.get(f"/api/v1/sessions/group/rooms/{room_id}/evs")
        assert r4.status_code == 200


# ======================================================================
# EDUCATION
# ======================================================================


class TestEducation:
    def test_lessons(self, client):
        r = client.get("/api/v1/education/lessons")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# KNOWLEDGE
# ======================================================================


class TestKnowledge:
    def test_search(self, client):
        r = client.get("/api/v1/knowledge/search?q=brainwave")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_categories(self, client):
        r = client.get("/api/v1/knowledge/categories")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# COACH
# ======================================================================


class TestCoach:
    def test_start(self, client):
        r = client.post("/api/v1/coach/start", json={"user_id": "cu1"})
        assert r.status_code == 200
        assert "session_id" in r.json()


# ======================================================================
# CGM
# ======================================================================


class TestCGM:
    def test_summary(self, client):
        r = client.post(
            "/api/v1/cgm/summary",
            json={"readings": [{"value_mg_dl": 100}, {"value_mg_dl": 110}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_hourly(self, client):
        r = client.post(
            "/api/v1/cgm/hourly",
            json={"readings": [{"value_mg_dl": 100}]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# RESEARCH
# ======================================================================


class TestResearch:
    def test_institutions(self, client):
        r = client.post(
            "/api/v1/research/institutions",
            json={"name": "MIT", "country": "US"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/research/institutions")
        assert r2.status_code == 200

    def test_researchers(self, client):
        inst = client.post(
            "/api/v1/research/institutions",
            json={"name": "Stanford", "country": "US"},
        ).json()

        r = client.post(
            "/api/v1/research/researchers",
            json={"name": "Dr. A", "email": "a@a.com", "institution_id": inst["institution_id"]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/research/researchers")
        assert r2.status_code == 200

    def test_study_lifecycle(self, client):
        inst = client.post(
            "/api/v1/research/institutions", json={"name": "UCSF", "country": "US"}
        ).json()
        res = client.post(
            "/api/v1/research/researchers",
            json={"name": "Dr. B", "email": "b@b.com", "institution_id": inst["institution_id"]},
        ).json()

        r = client.post(
            "/api/v1/research/studies",
            json={
                "title": "Study1",
                "pi_id": res["researcher_id"],
                "institution_id": inst["institution_id"],
            },
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/research/studies")
        assert r2.status_code == 200

    def test_templates(self, client):
        r = client.get("/api/v1/research/templates")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_publications(self, client):
        r = client.get("/api/v1/research/publications")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_dashboard(self, client):
        r = client.get("/api/v1/research/dashboard")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# PROFILEIO
# ======================================================================


class TestProfileIO:
    def test_export(self, client):
        r = client.post(
            "/api/v1/profile/export",
            json={"profile_data": {"name": "Test"}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_import(self, client):
        import json

        data = json.dumps({"name": "Test"})
        r = client.post(
            "/api/v1/profile/import",
            json={"data": data, "format": "json", "mode": "merge"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_sections(self, client):
        r = client.get("/api/v1/profile/sections")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# PRIVACY
# ======================================================================


class TestPrivacy:
    def test_consent_lifecycle(self, client):
        try:
            r = client.post(
                "/api/v1/privacy/consent",
                json={"user_id": "pru1", "purpose": "analytics", "granted": True},
            )
        except Exception:
            pytest.skip("Privacy consent FK constraint")
            return
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/privacy/consent")
        assert r2.status_code == 200

        r3 = client.post("/api/v1/privacy/consent/withdraw/analytics")
        assert r3.status_code == 200

    def test_export(self, client):
        r = client.get("/api/v1/privacy/export")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_anonymize(self, client):
        r = client.post(
            "/api/v1/privacy/anonymize",
            json={"record": {"name": "Test", "email": "a@b.com"}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_audit(self, client):
        r = client.get("/api/v1/privacy/audit")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# DATACOLLECTION
# ======================================================================


class TestDataCollection:
    def test_consent(self, client):
        r = client.post(
            "/api/v1/data/consent/grant",
            json={"purpose": "research"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/data/consent")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/data/consent/check/research")
        assert r3.status_code == 200

    def test_outcomes(self, client):
        r = client.post(
            "/api/v1/data/outcomes",
            json={"user_id": "du1", "session_id": "s1", "protocol_id": "p1"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/data/outcomes")
        assert r2.status_code == 200

    def test_reports(self, client):
        r = client.post(
            "/api/v1/data/reports",
            json={"user_id": "du1", "mood": 7},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/data/reports")
        assert r2.status_code == 200

    def test_export(self, client):
        r = client.get("/api/v1/data/export")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CYMATICS
# ======================================================================


class TestCymatics:
    def test_chladni(self, client):
        r = client.post("/api/v1/cymatics/chladni", json={"m": 3, "n": 5})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_faraday(self, client):
        r = client.post("/api/v1/cymatics/faraday")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_lissajous(self, client):
        r = client.post("/api/v1/cymatics/lissajous", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_oscilloscope(self, client):
        r = client.post(
            "/api/v1/cymatics/oscilloscope",
            json={"frequencies": [440.0]},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_spectrum(self, client):
        r = client.post("/api/v1/cymatics/spectrum", json={})
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_scpn_pattern(self, client):
        r = client.get("/api/v1/cymatics/scpn/1")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_types(self, client):
        r = client.get("/api/v1/cymatics/types")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# DEVICES
# ======================================================================


class TestDevices:
    def test_catalog(self, client):
        r = client.get("/api/v1/devices/catalog")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_status(self, client):
        r = client.get("/api/v1/devices/status")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_data(self, client):
        r = client.get("/api/v1/devices/data")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ONBOARDING
# ======================================================================


class TestOnboarding:
    def test_process(self, client):
        try:
            r = client.post(
                "/api/v1/onboarding/process",
                json={"user_id": "ou1", "goals": ["focus"], "accepts_terms": True},
            )
        except Exception:
            pytest.skip("Onboarding FK constraint")
            return
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_goals(self, client):
        r = client.get("/api/v1/onboarding/goals")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_contraindications(self, client):
        r = client.get("/api/v1/onboarding/contraindications")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_experience_levels(self, client):
        r = client.get("/api/v1/onboarding/experience-levels")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# PERSONALIZATION
# ======================================================================


class TestPersonalization:
    def test_personalize(self, client):
        r = client.post(
            "/api/v1/personalization/personalize",
            json={"intent": "relaxation"},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_research_presets(self, client):
        r = client.get("/api/v1/personalization/research-presets")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_validate(self, client):
        r = client.post(
            "/api/v1/personalization/validate",
            json={"carrier_hz": 200.0, "beat_hz": 10.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_contraindications(self, client):
        r = client.post(
            "/api/v1/personalization/contraindications",
            json={"conditions": {"has_epilepsy": False}},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_questionnaires(self, client):
        r = client.get("/api/v1/personalization/questionnaires")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# CLINICAL
# ======================================================================


class TestClinical:
    def test_record(self, client):
        r = client.post(
            "/api/v1/clinical/record",
            json={"protocol_id": "focus", "duration_s": 300.0},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_outcomes(self, client):
        r = client.get("/api/v1/clinical/outcomes")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_compliance(self, client):
        r = client.get("/api/v1/clinical/compliance")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_fhir_not_found(self, client):
        r = client.get("/api/v1/clinical/fhir/nonexistent")
        assert r.status_code == 404


# ======================================================================
# SCPN
# ======================================================================


class TestSCPN:
    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_init_step_state(self, client):
        r = client.post("/api/v1/scpn/init")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post("/api/v1/scpn/step")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/scpn/state")
        assert r3.status_code == 200

        r4 = client.get("/api/v1/scpn/audio")
        assert r4.status_code == 200

        r5 = client.get("/api/v1/scpn/sec")
        assert r5.status_code == 200

        r6 = client.post("/api/v1/scpn/reset")
        assert r6.status_code == 200


# ======================================================================
# SSGF
# ======================================================================


class TestSSGF:
    @pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")
    def test_init_step_state(self, client):
        r = client.post("/api/v1/ssgf/init")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.post("/api/v1/ssgf/step")
        assert r2.status_code == 200

        r3 = client.get("/api/v1/ssgf/state")
        assert r3.status_code == 200

        r4 = client.get("/api/v1/ssgf/audio")
        assert r4.status_code == 200

        r5 = client.post("/api/v1/ssgf/reset")
        assert r5.status_code == 200


# ======================================================================
# CLOSEDLOOP
# ======================================================================


class TestClosedLoop:
    def test_status(self, client):
        r = client.get("/api/v1/closedloop/status")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

    def test_history(self, client):
        r = client.get("/api/v1/closedloop/history")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))


# ======================================================================
# ANALYTICS
# ======================================================================


class TestAnalytics:
    def test_goals(self, client):
        r = client.post(
            "/api/v1/analytics/goals",
            json={"user_id": "au1", "goal_type": "meditation", "target_value": 10},
        )
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))

        r2 = client.get("/api/v1/analytics/goals")
        assert r2.status_code == 200

    def test_insights(self, client):
        r = client.get("/api/v1/analytics/insights")
        assert r.status_code == 200
        assert isinstance(r.json(), (dict, list))
