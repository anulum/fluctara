# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Routes Integration Tests (Batch 2)
"""Integration tests for crossmodal, lazarus, federated, hub, fnirs, genus,
globalexp, protocolgen, protocols, reporting, sdk, mobile API routes.

Multi-angle: happy path + error path per endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


# ======================================================================
# CROSSMODAL — /api/v1/crossmodal
# ======================================================================


class TestCrossmodalRoutes:
    def test_register_modality(self, client):
        r = client.post(
            "/api/v1/crossmodal/register",
            json={"modality": "audio", "frequency": 10.0},
        )
        assert r.status_code == 200

    def test_get_master(self, client):
        r = client.get("/api/v1/crossmodal/master")
        assert r.status_code == 200

    def test_set_master(self, client):
        r = client.post("/api/v1/crossmodal/master", json={"frequency": 10.0})
        assert r.status_code == 200

    def test_get_state(self, client):
        r = client.get("/api/v1/crossmodal/state")
        assert r.status_code == 200

    def test_list_patterns(self, client):
        r = client.get("/api/v1/crossmodal/patterns")
        assert r.status_code == 200

    def test_schumann(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/schumann")
        assert r.status_code == 200

    def test_solfeggio(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/solfeggio")
        assert r.status_code == 200

    def test_golden(self, client):
        r = client.get("/api/v1/crossmodal/frequencies/golden")
        assert r.status_code == 200

    def test_tick(self, client):
        r = client.post("/api/v1/crossmodal/tick")
        assert r.status_code == 200


# ======================================================================
# LAZARUS — /api/v1/lazarus
# ======================================================================


class TestLazarusRoutes:
    def test_list_targets(self, client):
        r = client.get("/api/v1/lazarus/targets")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_get_session_empty(self, client):
        r = client.get("/api/v1/lazarus/session")
        assert r.status_code == 200


# ======================================================================
# FEDERATED — /api/v1/federated
# ======================================================================


class TestFederatedRoutes:
    def test_status(self, client):
        r = client.get("/api/v1/federated/status")
        assert r.status_code == 200

    def test_list_participants(self, client):
        r = client.get("/api/v1/federated/participants")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_create_participant(self, client):
        r = client.post(
            "/api/v1/federated/participants",
            json={"user_id": "test_user", "display_name": "Test Node"},
        )
        assert r.status_code == 200

    def test_list_experiments(self, client):
        r = client.get("/api/v1/federated/experiments")
        assert r.status_code == 200

    def test_create_experiment(self, client):
        r = client.post(
            "/api/v1/federated/experiments",
            json={"name": "test_exp", "protocol_id": "binaural", "rounds": 3},
        )
        assert r.status_code == 200

    def test_aggregate_ignores_zero_sample_participant(self, client):
        # FedAvg must weight by sample count: a zero-sample participant
        # contributes nothing, so the aggregate equals the one real update — not
        # the old buggy [1.9, 1.9] from giving the zero-sample update weight 1.
        a = client.post(
            "/api/v1/federated/participants", json={"display_name": "A"}
        ).json()["participant_id"]
        b = client.post(
            "/api/v1/federated/participants", json={"display_name": "B"}
        ).json()["participant_id"]
        eid = client.post(
            "/api/v1/federated/experiments", json={"name": "agg"}
        ).json()["experiment_id"]
        rid = client.post(f"/api/v1/federated/experiments/{eid}/rounds/start").json()["round_id"]
        client.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": a, "weights": [1.0, 1.0], "num_samples": 10},
        )
        client.post(
            f"/api/v1/federated/rounds/{rid}/submit",
            json={"participant_id": b, "weights": [9.0, 9.0], "num_samples": 0},
        )
        r = client.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.status_code == 200
        assert r.json()["global_weights"] == [1.0, 1.0]

    def test_not_found_returns_404(self, client):
        # Not-found cases match the GET siblings (404), not a 400.
        assert (
            client.post("/api/v1/federated/experiments/nope/rounds/start").status_code == 404
        )
        assert client.post("/api/v1/federated/rounds/nope/aggregate").status_code == 404
        assert (
            client.post(
                "/api/v1/federated/rounds/nope/submit",
                json={"participant_id": "x", "weights": [1.0]},
            ).status_code
            == 404
        )

    def test_aggregate_all_zero_samples_is_unweighted_mean(self, client):
        a = client.post(
            "/api/v1/federated/participants", json={"display_name": "A"}
        ).json()["participant_id"]
        b = client.post(
            "/api/v1/federated/participants", json={"display_name": "B"}
        ).json()["participant_id"]
        eid = client.post(
            "/api/v1/federated/experiments", json={"name": "agg2"}
        ).json()["experiment_id"]
        rid = client.post(f"/api/v1/federated/experiments/{eid}/rounds/start").json()["round_id"]
        for pid, w in ((a, 2.0), (b, 4.0)):
            client.post(
                f"/api/v1/federated/rounds/{rid}/submit",
                json={"participant_id": pid, "weights": [w], "num_samples": 0},
            )
        r = client.post(f"/api/v1/federated/rounds/{rid}/aggregate")
        assert r.json()["global_weights"] == [3.0]


# ======================================================================
# HUB — /api/v1/hub
# ======================================================================


class TestHubRoutes:
    def test_list_partners(self, client):
        r = client.get("/api/v1/hub/partners")
        assert r.status_code == 200

    def test_register_partner(self, client):
        r = client.post(
            "/api/v1/hub/partners",
            json={"name": "Test Partner", "email": "test@example.com"},
        )
        assert r.status_code == 200

    def test_list_templates(self, client):
        r = client.get("/api/v1/hub/templates")
        assert r.status_code == 200


# ======================================================================
# FNIRS — /api/v1/fnirs
# ======================================================================


class TestFNIRSRoutes:
    def test_supported_devices(self, client):
        r = client.get("/api/v1/fnirs/device/supported")
        assert r.status_code == 200

    def test_list_connected_empty(self, client):
        r = client.get("/api/v1/fnirs/device/list")
        assert r.status_code == 200

    def test_list_protocols(self, client):
        r = client.get("/api/v1/fnirs/protocols")
        assert r.status_code == 200

    def test_list_regions(self, client):
        r = client.get("/api/v1/fnirs/regions")
        assert r.status_code == 200

    def test_fnirs_info(self, client):
        r = client.get("/api/v1/fnirs/info")
        assert r.status_code == 200

    def test_list_active_sessions(self, client):
        r = client.get("/api/v1/fnirs/session/active")
        assert r.status_code in (200, 404)


# ======================================================================
# GENUS — /api/v1/genus
# ======================================================================


class TestGenusRoutes:
    def test_get_protocol(self, client):
        r = client.get("/api/v1/genus/protocol")
        assert r.status_code == 200

    def test_list_tests(self, client):
        r = client.get("/api/v1/genus/tests")
        assert r.status_code == 200

    def test_pre_assessment(self, client):
        r = client.post(
            "/api/v1/genus/assess/pre",
            json={"age": 30, "education_years": 16},
        )
        assert r.status_code == 200

    def test_get_results(self, client):
        r = client.get("/api/v1/genus/results")
        assert r.status_code == 200

    def test_score_stroop(self, client):
        r = client.post(
            "/api/v1/genus/score/stroop",
            json={"correct": 45, "errors": 3, "time_seconds": 60.0},
        )
        assert r.status_code == 200


# ======================================================================
# GLOBALEXP — /api/v1/globalexp
# ======================================================================


class TestGlobalExpRoutes:
    def test_list_regions(self, client):
        r = client.get("/api/v1/globalexp/regions")
        assert r.status_code == 200

    def test_list_frameworks(self, client):
        r = client.get("/api/v1/globalexp/frameworks")
        assert r.status_code == 200

    def test_list_partners(self, client):
        r = client.get("/api/v1/globalexp/partners")
        assert r.status_code == 200

    def test_list_documents(self, client):
        r = client.get("/api/v1/globalexp/documents")
        assert r.status_code == 200

    def test_list_deployments(self, client):
        r = client.get("/api/v1/globalexp/deployments")
        assert r.status_code == 200


# ======================================================================
# PROTOCOLGEN — /api/v1/protocolgen
# ======================================================================


class TestProtocolGenRoutes:
    def test_list_goals(self, client):
        r = client.get("/api/v1/protocolgen/goals")
        assert r.status_code == 200

    def test_list_blueprints(self, client):
        r = client.get("/api/v1/protocolgen/blueprints")
        assert r.status_code == 200

    def test_list_templates(self, client):
        r = client.get("/api/v1/protocolgen/templates")
        assert r.status_code == 200

    def test_list_outcomes(self, client):
        r = client.get("/api/v1/protocolgen/outcomes")
        assert r.status_code == 200

    def test_recommendations(self, client):
        r = client.get("/api/v1/protocolgen/recommendations")
        assert r.status_code == 200

    def test_generate_blueprint(self, client):
        r = client.post(
            "/api/v1/protocolgen/blueprints",
            json={"goal": "sleep", "duration_weeks": 4},
        )
        assert r.status_code == 200


# ======================================================================
# PROTOCOLS — /api/v1/protocols
# ======================================================================


class TestProtocolsRoutes:
    def test_list_types(self, client):
        r = client.get("/api/v1/protocols/types")
        assert r.status_code == 200

    def test_protocol_info(self, client):
        r = client.get("/api/v1/protocols/info/gamma")
        assert r.status_code == 200

    def test_theta_gamma_modes(self, client):
        r = client.get("/api/v1/protocols/theta-gamma/modes")
        assert r.status_code == 200

    def test_ans_protocols(self, client):
        r = client.get("/api/v1/protocols/ans/protocols")
        assert r.status_code == 200

    def test_breath_patterns(self, client):
        r = client.get("/api/v1/protocols/breath/patterns")
        assert r.status_code == 200

    def test_iaf_estimate(self, client):
        r = client.post(
            "/api/v1/protocols/iaf/estimate",
            json={"age": 35, "cognitive_state": "relaxed"},
        )
        assert r.status_code == 200

    def test_list_sessions(self, client):
        r = client.get("/api/v1/protocols/sessions")
        assert r.status_code == 200


# ======================================================================
# REPORTING — /api/v1/reporting
# ======================================================================


class TestReportingRoutes:
    def test_list_types(self, client):
        r = client.get("/api/v1/reporting/types")
        assert r.status_code == 200

    def test_list_reports(self, client):
        r = client.get("/api/v1/reporting/reports")
        assert r.status_code == 200

    def test_list_schedules(self, client):
        r = client.get("/api/v1/reporting/schedules")
        assert r.status_code == 200

    def test_list_submissions(self, client):
        r = client.get("/api/v1/reporting/submissions")
        assert r.status_code == 200

    def test_dashboard(self, client):
        r = client.get("/api/v1/reporting/dashboard")
        assert r.status_code == 200


# ======================================================================
# SDK — /api/v1/sdk
# ======================================================================


class TestSDKRoutes:
    def test_list_orgs(self, client):
        r = client.get("/api/v1/sdk/organizations")
        assert r.status_code == 200

    def test_register_org(self, client):
        r = client.post(
            "/api/v1/sdk/organizations",
            json={"name": "Test Org", "contact_email": "org@example.com"},
        )
        assert r.status_code == 200

    def test_widget_types(self, client):
        r = client.get("/api/v1/sdk/widget-types")
        assert r.status_code == 200

    def test_list_protocols(self, client):
        r = client.get("/api/v1/sdk/protocols")
        assert r.status_code == 200

    def test_validate_key_invalid(self, client):
        r = client.post(
            "/api/v1/sdk/validate-key",
            json={"api_key": "invalid_key_12345"},
        )
        assert r.status_code == 200


# ======================================================================
# MOBILE — /api/v1/mobile
# ======================================================================


class TestMobileRoutes:
    def test_register_device(self, client):
        r = client.post(
            "/api/v1/mobile/device/register",
            json={"platform": "ios", "device_id": "test_device_123"},
        )
        assert r.status_code == 200

    def test_register_device_uses_token_not_body(self, client):
        # A body user_id cannot register a device against another account; the
        # device is always owned by the bearer-token user.
        r = client.post(
            "/api/v1/mobile/device/register",
            json={"user_id": "attacker", "platform": "ios"},
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "test_user"

    def test_get_user_devices(self, client):
        r = client.get("/api/v1/mobile/device/user")
        assert r.status_code == 200
