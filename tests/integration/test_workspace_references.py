# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Workspace reference API integration
"""Resolve exact source identity through the authenticated application."""

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_source_reference_preserves_exact_version_and_rejects_forged_digest() -> None:
    """Discovery and pinned resolution share the live source authority."""
    with TestClient(create_app()) as client:
        path = "/api/v1/workspace-references"
        assert client.post(path + "/resolve", json={}).status_code == 401
        client.headers["Authorization"] = f"Bearer {create_token('reference-owner', _AUTH_SECRET)}"
        sources = client.get("/api/v1/audio/soundscape-library").json()
        assert isinstance(sources, dict)
        source = sources["sources"][0]
        discovered = client.get(
            path + "/soundscape/" + source["source_id"], params={"version": source["version"]}
        )
        assert discovered.status_code == 200
        reference = discovered.json()["reference"]
        assert reference["version"] == source["version"]
        assert reference["kind"] == "source"
        resolved = client.post(path + "/resolve", json=reference)
        assert resolved.status_code == 200
        assert resolved.json() == discovered.json()
        forged = {**reference, "sha256": "0" * 64}
        assert client.post(path + "/resolve", json=forged).status_code == 409
        assert (
            client.post(
                path + "/resolve", json={**reference, "schema_version": "unknown"}
            ).status_code
            == 422
        )
        assert (
            client.post(path + "/resolve", json={**reference, "id": "missing-source"}).status_code
            == 404
        )
        history = client.get(
            "/api/v1/audio/soundscape-library", params={"include_withdrawn": "true"}
        ).json()["sources"]
        withdrawn = next(item for item in history if item["lifecycle"] == "withdrawn")
        old = client.get(
            path + "/soundscape/" + withdrawn["source_id"],
            params={"version": withdrawn["version"]},
        )
        assert old.status_code == 200
        assert old.json()["reference"]["version"] == withdrawn["version"]
        assert old.json()["lifecycle"] == "withdrawn"
        assert client.post(path + "/resolve", json=old.json()["reference"]).status_code == 410
