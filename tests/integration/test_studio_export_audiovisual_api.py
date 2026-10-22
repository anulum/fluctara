# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved audiovisual export API qualification
"""Exercise saved input, real worker media and authenticated package delivery."""

import hashlib
import json
from io import BytesIO
from typing import Literal
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from tests.integration.test_studio_exports_api import (
    BASE,
    completed,
    saved_request,
)
from tests.integration.test_studio_exports_api import export_client as export_client


@pytest.mark.parametrize("kind", ["generator", "timeline"])
def test_saved_revision_produces_a_complete_verified_audiovisual_package(
    export_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    kind: Literal["generator", "timeline"],
) -> None:
    """The mounted API must deliver actual media from the immutable saved revision."""
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    request = {
        **saved_request(export_client, kind),
        "settings": {
            "format": "audiovisual",
            "bit_depth": 24,
            "video": {
                "width": 640,
                "height": 360,
                "frame_rate": {"numerator": 30000, "denominator": 1001},
                "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 42}],
            },
        },
    }
    response = export_client.post(BASE, json=request)
    assert response.status_code == 202, response.text
    job = completed(export_client, response.json()["operation_id"])
    assert job.receipt is not None
    assert job.manifest.schema_version == "fluctara.studio-audiovisual-export.v1"
    ticket = export_client.post(f"{BASE}/{job.operation_id}/download-access").json()["ticket"]
    delivered = export_client.get(
        f"{BASE}/{job.operation_id}/download", headers={"X-Fluctara-Export-Ticket": ticket}
    )
    assert delivered.status_code == 200
    assert delivered.headers["content-type"] == "application/zip"
    assert hashlib.sha256(delivered.content).hexdigest() == job.receipt.artifact.artifact_sha256
    changed = {
        **request,
        "settings": {
            "format": "audiovisual",
            "bit_depth": 24,
            "video": {
                "width": 640,
                "height": 360,
                "frame_rate": {"numerator": 30000, "denominator": 1001},
                "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 43}],
            },
        },
    }
    assert export_client.post(BASE, json=changed).status_code == 409
    foreign = {
        "Authorization": "Bearer " + create_token("foreign-audiovisual-owner", get_auth_secret())
    }
    assert export_client.get(f"{BASE}/{job.operation_id}", headers=foreign).status_code == 404
    for action in ("cancel", "download-access"):
        assert (
            export_client.post(f"{BASE}/{job.operation_id}/{action}", headers=foreign).status_code
            == 404
        )
    with ZipFile(BytesIO(delivered.content)) as package:
        assert set(package.namelist()) == {
            "master.nut",
            "upload.mp4",
            "preview.mp4",
            "poster.png",
            "audio.wav",
            "delivery.json",
            "review.txt",
        }
        provenance = json.loads(package.read("delivery.json"))
        assert provenance["input_manifest_sha256"] == job.manifest_sha256
        assert provenance["input_manifest"] == job.manifest.model_dump(mode="json")
        assert provenance["observations"]["audio"]["lossless_equality"] is True
        assert provenance["observations"]["lossless_master"]["rational_pts_verified"] is True
        assert provenance["publication_state"] == "offline_candidate_not_published"
        for asset in provenance["assets"]:
            assert hashlib.sha256(package.read(asset["file"])).hexdigest() == asset["sha256"]
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "false")
    replay = export_client.post(BASE, json=request)
    assert replay.status_code == 202 and replay.json()["operation_id"] == job.operation_id
    assert export_client.get(f"{BASE}/{job.operation_id}").json()["state"] == "succeeded"
    renewed = export_client.post(f"{BASE}/{job.operation_id}/download-access").json()["ticket"]
    retained = export_client.get(
        f"{BASE}/{job.operation_id}/download", headers={"X-Fluctara-Export-Ticket": renewed}
    )
    assert retained.status_code == 200 and retained.content == delivered.content
    audio_request = {
        **request,
        "idempotency_key": "audio-after-audiovisual-rollback",
        "settings": {"format": "wav", "bit_depth": 24, "cycles": 1},
    }
    audio_response = export_client.post(BASE, json=audio_request)
    assert audio_response.status_code == 202, audio_response.text
    assert completed(export_client, audio_response.json()["operation_id"]).receipt is not None


def test_capabilities_follow_operator_admission_without_reserving_or_starting_output(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Current server scene choices and a disabled mode do not invent a ready export job."""
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "false")
    disabled = export_client.get(BASE + "/capabilities")
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["available"] is False
    assert {row["id"] for row in disabled.json()["figures"]} == {
        "faraday",
        "membrane",
        "spiral-right",
        "spiral-left",
        "double-spiral",
    }
    request = {**saved_request(export_client, "generator"), "settings": {"format": "audiovisual"}}
    assert export_client.post(BASE, json=request).status_code == 503
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    enabled = export_client.get(BASE + "/capabilities")
    assert enabled.status_code == 200 and enabled.json()["available"] is True
    assert enabled.json()["minimum_width"] == 640 and enabled.json()["minimum_height"] == 360
    assert export_client.get(BASE).json()["jobs"] == []


@pytest.mark.parametrize(
    "fault",
    ["low-resolution", "consent-gated", "live-only", "unknown", "outside-master", "invisible-cue"],
)
def test_unqualified_scene_input_refuses_before_job_admission(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Unsupported figure/geometry/cues cannot create a file or reserve an export operation."""
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    video: dict[str, object] = {
        "width": 640,
        "height": 360,
        "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 0}],
    }
    if fault == "low-resolution":
        video.update(width=128, height=72)
    elif fault in {"consent-gated", "live-only"}:
        video["scenes"] = [
            {"start_audio_frame": 0, "figure": "chladni" if fault == "consent-gated" else "wave"}
        ]
    elif fault == "unknown":
        video["scenes"] = [{"start_audio_frame": 0, "figure": "unknown-export-field"}]
    elif fault == "outside-master":
        video["scenes"] = [
            {"start_audio_frame": 0, "figure": "spiral-right"},
            {"start_audio_frame": 192000, "figure": "membrane"},
        ]
    else:
        video["scenes"] = [
            {"start_audio_frame": 0, "figure": "spiral-right"},
            {"start_audio_frame": 1, "figure": "spiral-left"},
            {"start_audio_frame": 2, "figure": "double-spiral"},
        ]
    request = {
        **saved_request(export_client, "generator"),
        "settings": {"format": "audiovisual", "video": video},
    }
    response = export_client.post(BASE, json=request)
    assert response.status_code == 422, response.text
    assert export_client.get(BASE).json()["jobs"] == []


@pytest.mark.parametrize("fault", ["probe", "flag", "package", "version"])
def test_unavailable_execution_is_reported_without_admitting_a_job(
    export_client: TestClient, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Unavailable tools or malformed operator settings produce fixed safe capability text."""
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    if fault == "probe":
        monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_FFPROBE", "missing-audiovisual-probe")
    elif fault == "flag":
        monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "invalid")
    elif fault == "package":
        monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_PACKAGE_BYTES", "1048575")
    else:
        monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_FFPROBE", "/usr/bin/true")
    capability = export_client.get(BASE + "/capabilities")
    assert capability.status_code == 200, capability.text
    assert capability.json()["available"] is False
    assert capability.json()["reason"] == (
        "Audiovisual export configuration or media execution is unavailable"
    )
    request = {**saved_request(export_client, "generator"), "settings": {"format": "audiovisual"}}
    refused = export_client.post(BASE, json=request)
    assert refused.status_code == 503, refused.text
    assert export_client.get(BASE).json()["jobs"] == []
