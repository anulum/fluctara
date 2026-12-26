# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research core study and export contracts
"""Check the published research core contract against authenticated study operations."""

import json
from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.researchcorecompat import erase_user_data, router
from fluctara.platform.auth import create_token, get_auth_secret

pytestmark = pytest.mark.usefixtures("pro_members")

ROOT = "/api/v3/research-core"


def test_export_description_distinguishes_receipt_from_data() -> None:
    """Clients selecting an export route need to know whether it returns records."""
    api = FastAPI()
    api.include_router(router)
    paths = api.openapi()["paths"]
    operation = paths[ROOT + "/study/{study_id}/export"]["post"]
    assert "receipt" in operation["description"]
    assert "no participant records" in operation["description"]


def test_enrolment_after_irb_and_account_erasure(client: TestClient) -> None:
    """Verify state, data minimisation and erasure across two studies on one account."""
    account = uuid4().hex
    headers = {"Authorization": f"Bearer {create_token(account, get_auth_secret())}"}
    body = {"title": "Pilot", "pi_name": "PI", "institution": "Lab", "target_n": 1}
    try:
        created = client.post(ROOT + "/study/create", headers=headers, json=body)
        assert created.status_code == 200
        study = ROOT + "/study/" + created.json()["study_id"]
        second = client.post(ROOT + "/study/create", headers=headers, json=body)
        assert second.status_code == 200
        approval = client.post(study + "/approve-irb", headers=headers, json={"irb_number": "A1"})
        assert approval.json() == {"success": True, "irb_number": "A1"}
        enrolled = client.post(
            study + "/participant/enroll", headers=headers, json={"demographics": {"age": 30}}
        )
        assert enrolled.status_code == 200
        detail = client.get(study, headers=headers).json()
        assert detail["irb_approved"] is True
        assert detail["status"] == "irb_pending"
        assert detail["current_n"] == 1
        receipt = client.post(study + "/export", headers=headers, json={"include_pii": True}).json()
        assert set(receipt) == {
            "study_id",
            "format",
            "include_pii",
            "participant_count",
            "exported_at",
        }
        assert receipt["participant_count"] == 1
        assert receipt["include_pii"] is True
        assert receipt["study_id"] == detail["study_id"]
        assert receipt["format"] == "csv"
        assert erase_user_data(account) == 3
        assert erase_user_data(account) == 0
        assert client.get(study, headers=headers).status_code == 404
        totals = client.get(ROOT + "/status", headers=headers).json()
        assert totals["total_studies"] == totals["total_participants"] == 0
    finally:
        erase_user_data(account)


def test_anova_examples_match_http(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Replay the published inputs and compare the full HTTP responses for both null F cases."""
    grant_biometrics("test_user")
    api = FastAPI()
    api.include_router(router)
    path = ROOT + "/analysis/anova"
    text = api.openapi()["paths"][path]["post"]["description"]
    blocks = text.split("```json")
    assert len(blocks) == 3
    for block, constant in zip(blocks[1:], (5, 6), strict=True):
        example = json.loads(block.split("```")[0])
        payload = example["request"]
        assert payload == {"groups": [[5, 5], [constant, constant]]}
        response = client.post(path, json=payload).raise_for_status().json()
        assert response == example["response"]
        assert response["f_statistic"] is None
        assert response["df_between"] == 1 and response["df_within"] == 2
        if constant == 5:
            assert response["p_value"] is None and response["significant"] is False
        else:
            assert response["p_value"] == 0 and response["significant"] is True
