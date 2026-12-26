# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Core Compat Routes Tests
"""Integration tests for 11 /api/v3/research-core/* compat routes."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.researchcorecompat as rc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    rc_module._studies.clear()
    rc_module._participants.clear()


class TestStatusAndStudies:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/research-core/status")
        body = r.json()
        assert body["service"] == "research-core"
        assert "rct_parallel" in body["templates"]

    def test_create_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/study/create",
            json={
                "title": "Alpha Study",
                "pi_name": "Dr Smith",
                "institution": "Oxford",
                "study_type": "rct_parallel",
            },
        )
        assert r.status_code == 200
        assert r.json()["status"] == "draft"

    def test_create_study_invalid_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/study/create",
            json={"title": "X", "pi_name": "A", "institution": "B", "study_type": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_study(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/research-core/study/create",
            json={"title": "A", "pi_name": "B", "institution": "C"},
        )
        sid = create.json()["study_id"]
        r = client.get(f"/api/v3/research-core/study/{sid}")
        assert r.json()["study_id"] == sid

    def test_get_study_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/research-core/study/nonexistent")
        assert r.status_code == 404

    def test_approve_irb(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/research-core/study/create",
            json={"title": "A", "pi_name": "B", "institution": "C"},
        )
        sid = create.json()["study_id"]
        r = client.post(
            f"/api/v3/research-core/study/{sid}/approve-irb",
            json={"irb_number": "IRB-100"},
        )
        assert r.json()["success"] is True

    def test_approve_irb_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/study/nonexistent/approve-irb",
            json={"irb_number": "X"},
        )
        assert r.status_code == 404


class TestParticipants:
    def _create_study(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/research-core/study/create",
            json={"title": "A", "pi_name": "B", "institution": "C"},
        )
        sid: str = r.json()["study_id"]
        return sid

    def test_enroll(self, client: TestClient) -> None:
        sid = self._create_study(client)
        r = client.post(
            f"/api/v3/research-core/study/{sid}/participant/enroll",
            json={"demographics": {"age": 30}, "consent_version": "1.0"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "enrolled"

    def test_enroll_unknown_study(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/study/nonexistent/participant/enroll",
            json={"demographics": {}},
        )
        assert r.status_code == 404

    def test_list_participants(self, client: TestClient) -> None:
        sid = self._create_study(client)
        for _ in range(3):
            client.post(
                f"/api/v3/research-core/study/{sid}/participant/enroll",
                json={"demographics": {}},
            )
        r = client.get(f"/api/v3/research-core/study/{sid}/participants")
        assert len(r.json()["participants"]) == 3

    def test_list_participants_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/research-core/study/nonexistent/participants")
        assert r.json()["participants"] == []


class TestExportAndTemplates:
    def test_export(self, client: TestClient) -> None:
        create = client.post(
            "/api/v3/research-core/study/create",
            json={"title": "A", "pi_name": "B", "institution": "C"},
        )
        sid = create.json()["study_id"]
        r = client.post(
            f"/api/v3/research-core/study/{sid}/export",
            json={"format": "csv", "include_pii": False},
        )
        assert r.status_code == 200

    def test_export_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/study/nonexistent/export",
            json={"format": "csv"},
        )
        assert r.status_code == 404

    def test_templates(self, client: TestClient) -> None:
        r = client.get("/api/v3/research-core/templates")
        assert "rct_parallel" in r.json()["templates"]


class TestAnalysis:
    @pytest.fixture(autouse=True)
    def _biometric_choice(self, grant_biometrics: Callable[[str], None]) -> None:
        """These statistics may take readings, so the caller holds the ``PUR-BIOMETRIC`` choice."""
        grant_biometrics("test_user")

    def test_ttest(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={
                "pre_data": [4.0, 5.0, 4.5, 5.5, 4.8],
                "post_data": [6.0, 7.0, 6.5, 7.5, 6.8],
            },
        )
        body = r.json()
        assert body["mean_difference"] > 0
        assert body["significant"] is True

    def test_ttest_unequal_lengths(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={"pre_data": [1.0, 2.0], "post_data": [1.0, 2.0, 3.0]},
        )
        assert r.status_code == 400

    def test_ttest_zero_variance(self, client: TestClient) -> None:
        """Identical diffs → variance 0 branch."""
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={"pre_data": [5.0, 5.0, 5.0], "post_data": [6.0, 6.0, 6.0]},
        )
        body = r.json()
        # t_statistic is inf → serialized as None
        assert body["mean_difference"] == 1.0

    def test_ttest_zero_variance_zero_diff(self, client: TestClient) -> None:
        """Zero diffs → t=0."""
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={"pre_data": [5.0, 5.0], "post_data": [5.0, 5.0]},
        )
        assert r.json()["t_statistic"] == 0.0

    def test_ttest_nonzero_variance(self, client: TestClient) -> None:
        """Non-zero variance path (standard t-statistic calculation)."""
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={
                "pre_data": [4.0, 5.0, 4.5, 5.5, 4.8],
                "post_data": [6.0, 7.0, 5.0, 6.5, 5.5],
            },
        )
        body = r.json()
        assert body["t_statistic"] is not None
        assert body["mean_difference"] > 0

    def test_anova(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/analysis/anova",
            json={
                "groups": [
                    [1.0, 2.0, 1.5],
                    [5.0, 6.0, 5.5],
                    [10.0, 11.0, 10.5],
                ]
            },
        )
        assert r.status_code == 200
        assert r.json()["significant"] is True

    def test_anova_small_group(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/analysis/anova",
            json={"groups": [[1.0], [2.0]]},
        )
        assert r.status_code == 400

    @pytest.mark.parametrize("value", [5.0, 0.0, 0.1, -1e308])
    def test_anova_identical_groups(self, client: TestClient, value: float) -> None:
        """The ratio 0/0 cannot establish a difference, even for unequal group sizes."""
        r = client.post(
            "/api/v3/research-core/analysis/anova",
            json={"groups": [[value] * 2, [value] * 3, [value] * 4]},
        )
        assert r.status_code == 200
        assert r.json() == {
            "f_statistic": None,
            "df_between": 2,
            "df_within": 6,
            "p_value": None,
            "significant": False,
        }

    @pytest.mark.parametrize(
        ("groups", "statistic", "probability", "significant"),
        [
            ([[5, 5], [5, 5]], None, None, False),
            ([[5, 5], [6, 6]], None, 0.0, True),
            ([[0.1] * 3, [0.2] * 3], None, 0.0, True),
            ([[5, 6], [5, 6]], 0.0, 1.0, False),
            ([[5, 5], [4, 6]], 0.0, 1.0, False),
        ],
    )
    def test_anova_variance_cases(
        self,
        client: TestClient,
        groups: list[list[float]],
        statistic: float | None,
        probability: float | None,
        significant: bool,
    ) -> None:
        """Separate an undefined statistic, an infinite ratio and equal variable samples."""
        response = client.post("/api/v3/research-core/analysis/anova", json={"groups": groups})
        assert response.status_code == 200
        body = response.json()
        assert body["f_statistic"] == statistic
        assert body["p_value"] == probability
        assert body["significant"] is significant

    @pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
    def test_anova_nonfinite(self, client: TestClient, value: str) -> None:
        """Reject values that cannot enter a finite sample."""
        response = client.post(
            "/api/v3/research-core/analysis/anova", json={"groups": [[1, value], [1, 2]]}
        )
        assert response.status_code == 422

    @pytest.mark.parametrize("scale", [1e-250, 1e250])
    def test_anova_unit_invariance(self, client: TestClient, scale: float) -> None:
        """Changing the measurement unit cannot turn a finite F ratio into zero or infinity."""
        groups = [
            [scale * x for x in group] for group in ([1, 2, 3, 4], [3, 4, 5, 6], [6, 7, 8, 9])
        ]
        result = client.post("/api/v3/research-core/analysis/anova", json={"groups": groups})
        assert result.status_code == 200
        assert result.json()["f_statistic"] == 15.2
        assert result.json()["p_value"] == 0.0013

    def test_ttest_exact_p_value(self, client: TestClient) -> None:
        """The paired-t p-value is the exact Student-t tail, not the old sigmoid.

        pre/post give t=12.6491, df=4 → scipy two-tailed p=0.00022492 (0.0002 at
        4 dp). The former sigmoid approximation could never reach this tail.
        """
        r = client.post(
            "/api/v3/research-core/analysis/ttest",
            json={
                "pre_data": [10.0, 12.0, 9.0, 11.0, 13.0],
                "post_data": [14.0, 15.0, 13.0, 16.0, 17.0],
            },
        )
        body = r.json()
        assert body["degrees_of_freedom"] == 4
        assert body["p_value"] == pytest.approx(0.0002, abs=1e-4)
        assert body["significant"] is True

    def test_anova_exact_p_value(self, client: TestClient) -> None:
        """The ANOVA p-value is the exact F tail (F=15.2, df=(2,9) → p=0.0013)."""
        r = client.post(
            "/api/v3/research-core/analysis/anova",
            json={
                "groups": [
                    [1.0, 2.0, 3.0, 4.0],
                    [3.0, 4.0, 5.0, 6.0],
                    [6.0, 7.0, 8.0, 9.0],
                ]
            },
        )
        body = r.json()
        assert body["f_statistic"] == pytest.approx(15.2, abs=1e-3)
        assert body["df_between"] == 2
        assert body["df_within"] == 9
        assert body["p_value"] == pytest.approx(0.0013, abs=1e-4)


class TestAbstract:
    def test_generate_abstract(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/research-core/publication/generate-abstract",
            json={
                "title": "A Study of Alpha",
                "methods": "We enrolled 100 participants.",
                "results": "Significant effect observed.",
                "conclusions": "Alpha entrainment is effective.",
            },
        )
        body = r.json()
        assert "abstract" in body
        assert body["word_count"] > 0
