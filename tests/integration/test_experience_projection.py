# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experience projection native PCM qualification
"""Render original and redacted projects through mounted SQL and native exports."""

from typing import Literal

import pytest
from fastapi.testclient import TestClient

from fluctara.studio.experience_projection import project_for_experience_bundle
from tests.integration.test_studio_exports_api import BASE as EXPORTS
from tests.integration.test_studio_exports_api import completed, saved_request
from tests.integration.test_studio_exports_api import export_client as export_client


@pytest.mark.parametrize("kind", ["generator", "timeline"])
def test_teaching_projection_preserves_actual_canonical_pcm(
    export_client: TestClient, kind: Literal["generator", "timeline"]
) -> None:
    """Compare real receipts after redaction, private SQL import and independent native jobs."""
    client = export_client
    saved = saved_request(client, kind)
    original = client.post(EXPORTS, json=saved)
    assert original.status_code == 202, original.text
    first = completed(client, original.json()["operation_id"])
    source = first.manifest.portable.content()
    projected = project_for_experience_bundle(source, "teaching")
    assert projected.sha256 != first.manifest.portable.sha256
    imported = client.post(
        "/api/v1/studio/projects/import",
        json={"idempotency_key": "teaching-projection-import", "portable": projected.model_dump()},
    )
    assert imported.status_code == 201, imported.text
    revision = imported.json()
    assert revision["project_id"] != saved["project_id"]
    assert revision["sha256"] == projected.sha256
    replay = client.post(
        EXPORTS,
        json={
            "idempotency_key": "teaching-projection-render",
            "project_id": revision["project_id"],
            "revision": revision["revision"],
            "content_sha256": revision["sha256"],
            "settings": first.manifest.settings.model_dump(),
        },
    )
    assert replay.status_code == 202, replay.text
    second = completed(client, replay.json()["operation_id"])
    assert first.receipt is not None and second.receipt is not None
    assert first.receipt.canonical_pcm_sha256 == second.receipt.canonical_pcm_sha256
    assert first.receipt.artifact.artifact_sha256 == second.receipt.artifact.artifact_sha256
    assert first.receipt.frame_count == second.receipt.frame_count
    assert first.receipt.sample_rate_hz == second.receipt.sample_rate_hz
