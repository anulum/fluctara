# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK organisation and licence input contracts
"""Verify persisted SDK changes through authenticated requests and fresh SQL sessions."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

_ORGS = "/api/v1/sdk/organizations"
_VALID = {"name": "Community studio", "contact_email": "studio@example.test", "tier": "basic"}


@pytest.fixture(scope="module")
def sdk() -> TestClient:
    """Share the application and use real per-request database sessions."""
    return TestClient(create_app(), raise_server_exceptions=False)


@pytest.fixture
def owner(sdk: TestClient) -> TestClient:
    """Use a new account for each scenario in the isolated test database."""
    sdk.headers["Authorization"] = f"Bearer {create_token(uuid4().hex, get_auth_secret())}"
    return sdk


@pytest.mark.parametrize(
    "field",
    [
        {"tier": "premium"},
        {"tier": " "},
        {"name": "   "},
        {"contact_email": ""},
        {"contact_email": "invalid"},
        {"teir": "enterprise"},
    ],
)
def test_invalid_registration_creates_nothing(owner: TestClient, field: dict[str, str]) -> None:
    """Refuse misspelled licence settings and empty contacts before creating an account record."""
    result = owner.post(_ORGS, json=_VALID | field)
    assert result.status_code == 422
    assert owner.get(_ORGS).json() == {"organizations": []}


@pytest.mark.parametrize("tier", ["trial", "basic", "professional", "enterprise", "unlimited"])
def test_invalid_upgrade_keeps_current_key(owner: TestClient, tier: str) -> None:
    """Validate each catalogue entry and prove a typo never rotates the credential."""
    org = owner.post(_ORGS, json=_VALID | {"tier": tier}).json()
    url = f"{_ORGS}/{org['org_id']}/license"
    before = owner.get(url).json()
    assert before["tier"] == tier
    rejected = owner.post(f"{url}/upgrade", params={"tier": "unknown"})
    assert rejected.status_code == 422
    assert owner.get(url).json()["license_id"] == before["license_id"]
    check = owner.post("/api/v1/sdk/validate-key", json={"api_key": before["api_key"]}).json()
    assert check["valid"] and check["tier"] == tier


@pytest.mark.parametrize(
    ("resource", "body"),
    [
        ("branding", '{"branding":{"colors":[1e999]}}'),
        ("usage", '{"event_type":"view","metadata":{"series":[1e999]}}'),
        ("widgets", '{"widget_type":"session_player","config":{"nested":[1e999]}}'),
        ("widgets", '{"widget_type":"   "}'),
        ("clinicians", '{"name":"  ","email":"valid@example.test"}'),
        ("clinicians", '{"name":"Sample","email":"no-address"}'),
        ("usage", '{"event_type":" "}'),
    ],
)
def test_bad_settings_leave_records_readable(owner: TestClient, resource: str, body: str) -> None:
    """Reject malformed nested data before persistence or response serialization."""
    org = owner.post(_ORGS, json=_VALID).json()
    url = f"{_ORGS}/{org['org_id']}"
    read = url if resource == "branding" else f"{url}/{resource}"
    before = owner.get(read).json()
    method = "PATCH" if resource == "branding" else "POST"
    reply = owner.request(
        method, f"{url}/{resource}", content=body, headers={"Content-Type": "application/json"}
    )
    assert reply.status_code == 422
    assert owner.get(read).json() == before


def test_empty_patient_references_do_not_consume_seats(owner: TestClient) -> None:
    """Reject empty identifiers at enrolment and later protocol assignment."""
    org = owner.post(_ORGS, json=_VALID).json()
    url = f"{_ORGS}/{org['org_id']}"
    clinician = owner.post(
        f"{url}/clinicians", json={"name": "Sample", "email": "staff@example.test"}
    ).json()
    payload = {"clinician_id": clinician["clinician_id"], "identifier": "Record A"}
    patients = f"{url}/patients"
    assert owner.post(patients, json=payload | {"identifier": " "}).status_code == 422
    assert owner.post(patients, json=payload | {"protocol_ids": [""]}).status_code == 422
    assert owner.get(patients).json()["patients"] == []
    patient = owner.post(patients, json=payload).json()
    route = f"/api/v1/sdk/patients/{patient['patient_id']}/assign-protocol"
    assert owner.post(route, json={"protocol_id": " "}).status_code == 422
    assert owner.get(patients).json()["patients"][0]["protocol_ids"] == []
