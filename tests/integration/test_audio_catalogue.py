# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio generator schema integration
"""Read authoritative render constraints through the authenticated application."""

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_studio_schema_requires_authentication_and_matches_render_validation() -> None:
    """The actual render API refuses values outside the advertised constraints."""
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/audio/generators").status_code == 401
        client.headers["Authorization"] = f"Bearer {create_token('studio', _AUTH_SECRET)}"
        response = client.get("/api/v1/audio/generators")
        assert response.status_code == 200
        data = response.json()
        assert data["schema_version"] == "audio-generators.v1"
        assert set(data["generators"]) == {
            "binaural",
            "isochronic",
            "noise",
            "chaos",
            "binaural/chaos",
            "isochronic/chaos",
        }
        for endpoint, schema in data["generators"].items():
            properties = schema["properties"]
            assert properties["duration_s"]["minimum"] == 0.1
            assert properties["sample_rate"]["maximum"] == 192000
            assert properties["bit_depth"]["enum"] == [16, 24, 32]
            rejected = client.post(f"/api/v1/audio/{endpoint}", json={"duration_s": 0})
            assert rejected.status_code == 422
        assert data["generators"]["isochronic"]["properties"]["edge_samples"]["type"] == "integer"
        assert data["generators"]["noise"]["properties"]["seed"]["minimum"] == 0
        assert data["generators"]["noise"]["properties"]["seed"]["maximum"] == 2**64 - 1
        attractors = [
            "lorenz",
            "rossler",
            "chen",
            "sprott",
            "chua",
            "halvorsen",
            "thomas",
            "aizawa",
        ]
        assert data["generators"]["chaos"]["properties"]["attractor_type"]["enum"] == attractors
        for endpoint in ("binaural/chaos", "isochronic/chaos"):
            assert data["generators"][endpoint]["properties"]["chaos_type"]["enum"] == attractors
