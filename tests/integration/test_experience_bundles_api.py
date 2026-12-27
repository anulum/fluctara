# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable experience bundle API qualification
"""Exercise saved native exports, portable import and matching rendered PCM."""

import hashlib
import json
import time
from io import BytesIO
from typing import Literal
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.contracts.experience_bundle import BundleProjection
from fluctara.contracts.studio_export import StudioExportJob
from fluctara.studio.experience_archive import read_experience_archive
from fluctara.studio.experience_identity import ExperienceIdentity
from fluctara.studio.experience_projection import project_for_experience_bundle
from tests.integration.test_studio_exports_api import (
    BASE as EXPORTS,
)
from tests.integration.test_studio_exports_api import (
    export_client as export_client,
)
from tests.integration.test_studio_exports_api import saved_request
from tests.unit.test_experience_identity import configured_identity

BUNDLES = "/api/v1/studio/experience-bundles"


def completed(client: TestClient, operation_id: str) -> StudioExportJob:
    """Observe real native completion within fifteen seconds without a fifty-Hz HTTP observer."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = client.get(f"{EXPORTS}/{operation_id}")
        assert response.status_code == 200, response.text
        job = StudioExportJob.model_validate_json(response.content)
        if job.state in {"failed", "cancelled", "succeeded"}:
            assert job.state == "succeeded", job.failure
            return job
        time.sleep(0.1)
    pytest.fail("Actual export did not complete within its original test execution budget")


def test_live_capabilities_preserve_readers_when_signing_and_writes_stop(
    export_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observe real mounted admission, retained issuer pins and safe operator refusals."""
    identity = configured_identity(monkeypatch)
    client = export_client
    response = client.get(f"{BUNDLES}/capabilities")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "schema_version": "fluctara.experience-capabilities.v1",
        "trusted_keys": dict(identity.trusted_keys),
        "export_enabled": False,
        "import_enabled": True,
        "maximum_bytes": 258 * 2**20,
    }
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "true")
    assert client.get(f"{BUNDLES}/capabilities").json()["export_enabled"] is True
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_KEY_ID")
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_SIGNING_KEY_B64")
    monkeypatch.setenv("FLUCTARA_STUDIO_WRITES_ENABLED", "false")
    state = client.get(f"{BUNDLES}/capabilities").json()
    assert state["trusted_keys"] == dict(identity.trusted_keys)
    assert state["export_enabled"] is False and state["import_enabled"] is False
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_TRUSTED_KEYS_JSON", "invalid operator configuration")
    refused = client.get(f"{BUNDLES}/capabilities")
    assert refused.status_code == 503
    assert "invalid operator" not in refused.text
    client.headers.pop("Authorization")
    assert client.get(f"{BUNDLES}/capabilities").status_code == 401


@pytest.mark.parametrize("projection", ["private", "teaching"])
@pytest.mark.parametrize(
    "generator,format_name",
    [
        (generator, "wav")
        for generator in (
            "binaural",
            "isochronic",
            "noise",
            "chaos",
            "binaural/chaos",
            "isochronic/chaos",
            "timeline",
        )
    ]
    + [
        (generator, format_name)
        for generator in ("binaural", "timeline")
        for format_name in ("flac", "mp3", "audiovisual")
    ],
)
def test_bundle_imports_a_new_project_with_matching_native_pcm(
    export_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    generator: str,
    format_name: str,
    projection: BundleProjection,
) -> None:
    """Round-trip actual stored audio and rerender the imported independent project."""
    configured_identity(monkeypatch)
    client = export_client
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "true")
    monkeypatch.setenv("FLUCTARA_STUDIO_AUDIOVISUAL_EXPORTS_ENABLED", "true")
    if generator in {"binaural", "timeline"}:
        kind: Literal["generator", "timeline"] = (
            "timeline" if generator == "timeline" else "generator"
        )
        saved = saved_request(client, kind)
    else:
        created = client.post(
            "/api/v1/studio/projects",
            json={
                "idempotency_key": "saved-original",
                "content": {
                    "title": "Private original generator",
                    "settings": {"generator": generator, "parameters": {"duration_s": 0.2}},
                },
            },
        )
        assert created.status_code == 201, created.text
        revision = created.json()
        saved = {
            "idempotency_key": "saved-original-export",
            "project_id": revision["project_id"],
            "revision": revision["revision"],
            "content_sha256": revision["sha256"],
        }
    settings: dict[str, object] = {"format": format_name, "bit_depth": 24}
    if format_name == "audiovisual":
        settings["video"] = {
            "width": 640,
            "height": 360,
            "frame_rate": {"numerator": 30000, "denominator": 1001},
            "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 42}],
        }
    submitted = client.post(EXPORTS, json={**saved, "settings": settings})
    assert submitted.status_code == 202, submitted.text
    job = completed(client, submitted.json()["operation_id"])
    assert job.receipt is not None
    access = client.post(f"{EXPORTS}/{job.operation_id}/download-access")
    assert access.status_code == 200, access.text
    exported = client.post(
        f"{BUNDLES}/export",
        json={"operation_id": job.operation_id, "projection": projection},
        headers={"X-Fluctara-Export-Ticket": access.json()["ticket"]},
    )
    assert exported.status_code == 200, exported.text
    assert exported.headers["cache-control"] == "private, no-store"
    with ZipFile(BytesIO(exported.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["schema_version"] == "fluctara.experience-bundle.v1"
        assert manifest["projection"] == projection
        project = json.loads(archive.read("project.json"))
        expected = project_for_experience_bundle(job.manifest.portable.content(), projection)
        assert project["sha256"] == expected.sha256
        if format_name != "audiovisual":
            assert (
                hashlib.sha256(archive.read(f"audio.{format_name}")).hexdigest()
                == job.receipt.artifact.artifact_sha256
            )
        else:
            original = client.get(
                f"{EXPORTS}/{job.operation_id}/download",
                headers={"X-Fluctara-Export-Ticket": access.json()["ticket"]},
            )
            assert original.status_code == 200, original.text
            assert (
                hashlib.sha256(original.content).hexdigest() == job.receipt.artifact.artifact_sha256
            )
            with ZipFile(BytesIO(original.content)) as source:
                for name in ("audio.wav", "master.nut", "upload.mp4", "preview.mp4", "poster.png"):
                    assert (
                        hashlib.sha256(archive.read(name)).digest()
                        == hashlib.sha256(source.read(name)).digest()
                    )
        if projection == "teaching":
            for name in ("project.json", "rights.json", "README.txt"):
                assert job.manifest.portable.content().title.encode() not in archive.read(name)
    independent = read_experience_archive(
        BytesIO(exported.content), ExperienceIdentity.from_environment()
    )
    assert independent.receipt.canonical_pcm_sha256 == job.receipt.canonical_pcm_sha256
    assert independent.receipt.settings == job.manifest.settings
    assert independent.receipt.renderer == job.manifest.renderer
    imported = client.post(
        f"{BUNDLES}/import",
        content=exported.content,
        headers={"Content-Type": "application/zip", "Idempotency-Key": "bundle-import"},
    )
    assert imported.status_code == 201, imported.text
    revision = imported.json()
    assert revision["project_id"] != saved["project_id"]
    assert revision["revision"] == 1
    assert revision["sha256"] == expected.sha256
    assert (
        client.post(
            f"{BUNDLES}/import",
            content=exported.content,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "bundle-import"},
        ).json()
        == revision
    )
    rerender = client.post(
        EXPORTS,
        json={
            "idempotency_key": "bundle-import-render",
            "project_id": revision["project_id"],
            "revision": revision["revision"],
            "content_sha256": revision["sha256"],
            "settings": job.manifest.settings.model_dump(mode="json"),
        },
    )
    assert rerender.status_code == 202, rerender.text
    result = completed(client, rerender.json()["operation_id"])
    assert result.receipt is not None
    assert result.receipt.canonical_pcm_sha256 == job.receipt.canonical_pcm_sha256


@pytest.mark.parametrize("claim_classification", ["exploratory", "cultural"])
def test_bundle_claim_classification_roundtrips_and_vetoes_unsafe_claims_or_tampered_pcm(
    export_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    claim_classification: Literal["exploratory", "cultural"],
) -> None:
    """Sign explicit claim classifications and refuse unsafe modulation or tampered PCM."""
    from datetime import UTC, datetime
    from functools import partial

    from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream
    from fluctara.contracts.experience_bundle import (
        ExperienceFile,
        ExperienceManifest,
        ExperienceRights,
        SignedExperienceManifest,
    )
    from fluctara.contracts.programme_passport import canonical_programme_build_json
    from fluctara.contracts.studio_project import (
        PortableStudioProject,
        StudioProjectContent,
        StudioSettings,
    )
    from fluctara.studio.experience_content import experience_explanation

    identity = configured_identity(monkeypatch)
    client = export_client
    monkeypatch.setenv("FLUCTARA_EXPERIENCE_BUNDLES_ENABLED", "true")

    saved = saved_request(client, "generator")
    submitted = client.post(EXPORTS, json={**saved, "settings": {"format": "wav", "bit_depth": 24}})
    assert submitted.status_code == 202, submitted.text
    job = completed(client, submitted.json()["operation_id"])
    assert job.receipt is not None
    access = client.post(f"{EXPORTS}/{job.operation_id}/download-access")
    assert access.status_code == 200, access.text

    exported = client.post(
        f"{BUNDLES}/export",
        json={
            "operation_id": job.operation_id,
            "projection": "private",
            "claim_classification": claim_classification,
        },
        headers={"X-Fluctara-Export-Ticket": access.json()["ticket"]},
    )
    assert exported.status_code == 200, exported.text
    with ZipFile(BytesIO(exported.content)) as zf:
        rights_json = json.loads(zf.read("rights.json"))
        assert rights_json["claim_classification"] == claim_classification
        readme_text = zf.read("README.txt").decode("utf-8")
        assert f"Claim classification: {claim_classification}\n" in readme_text
        raw_members = {name: zf.read(name) for name in zf.namelist()}

    imported = client.post(
        f"{BUNDLES}/import",
        content=exported.content,
        headers={
            "Content-Type": "application/zip",
            "Idempotency-Key": f"bundle-claim-{claim_classification}",
        },
    )
    assert imported.status_code == 201, imported.text
    projects_before = len(client.get("/api/v1/studio/projects").json())

    # 1. Tamper 1 PCM byte inside audio.wav and re-sign manifest -> refused 422 on PCM digest.
    tampered_wav = bytearray(raw_members["audio.wav"])
    tampered_wav[64] ^= 0xFF
    tampered_members = {**raw_members, "audio.wav": bytes(tampered_wav)}
    orig_manifest = SignedExperienceManifest.model_validate_json(
        tampered_members["manifest.json"]
    ).manifest()
    re_signed = identity.sign(
        ExperienceManifest(
            projection=orig_manifest.projection,
            issued_at=orig_manifest.issued_at,
            project_sha256=orig_manifest.project_sha256,
            files=tuple(
                ExperienceFile(
                    file=item.file,
                    byte_length=len(tampered_members[item.file]),
                    sha256=hashlib.sha256(tampered_members[item.file]).hexdigest(),
                )
                for item in orig_manifest.files
            ),
        )
    )
    tampered_members["manifest.json"] = canonical_programme_build_json(re_signed).encode()
    tampered_zip = b"".join(
        StoredZipStream(
            [
                ArchiveEntry(
                    name,
                    len(tampered_members[name]),
                    partial(lambda b: (b,), tampered_members[name]),
                )
                for name in [
                    "manifest.json",
                    *sorted(k for k in tampered_members if k != "manifest.json"),
                ]
            ]
        ).iter_bytes()
    )
    pcm_refused = client.post(
        f"{BUNDLES}/import",
        content=tampered_zip,
        headers={"Content-Type": "application/zip", "Idempotency-Key": "tampered-pcm"},
    )
    assert pcm_refused.status_code == 422, pcm_refused.text

    # 2. Signed bundle with unverified cure claim -> 422 safety veto with zero DB writes.
    base_content = job.manifest.portable.content()
    assert isinstance(base_content, StudioProjectContent)
    unsafe_portable = PortableStudioProject.from_content(
        StudioProjectContent(
            title="Clinically proven therapy that cures tinnitus",
            settings=StudioSettings(
                generator="binaural",
                parameters=dict(base_content.settings.parameters),
            ),
        )
    )
    unsafe_receipt = json.loads(raw_members["receipt.json"])
    unsafe_receipt["project_sha256"] = unsafe_portable.sha256
    unsafe_rights = ExperienceRights(
        projection="private", claim_classification=claim_classification
    )
    unsafe_members = {
        **raw_members,
        "project.json": canonical_programme_build_json(unsafe_portable).encode(),
        "receipt.json": json.dumps(
            unsafe_receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode(),
        "rights.json": canonical_programme_build_json(unsafe_rights).encode(),
        "README.txt": experience_explanation(unsafe_rights).encode(),
    }
    unsafe_signed = identity.sign(
        ExperienceManifest(
            projection="private",
            issued_at=datetime.now(UTC),
            project_sha256=unsafe_portable.sha256,
            files=tuple(
                ExperienceFile(
                    file=item.file,
                    byte_length=len(unsafe_members[item.file]),
                    sha256=hashlib.sha256(unsafe_members[item.file]).hexdigest(),
                )
                for item in orig_manifest.files
            ),
        )
    )
    unsafe_members["manifest.json"] = canonical_programme_build_json(unsafe_signed).encode()
    unsafe_zip = b"".join(
        StoredZipStream(
            [
                ArchiveEntry(
                    name,
                    len(unsafe_members[name]),
                    partial(lambda b: (b,), unsafe_members[name]),
                )
                for name in [
                    "manifest.json",
                    *sorted(k for k in unsafe_members if k != "manifest.json"),
                ]
            ]
        ).iter_bytes()
    )
    vetoed = client.post(
        f"{BUNDLES}/import",
        content=unsafe_zip,
        headers={"Content-Type": "application/zip", "Idempotency-Key": "unsafe-claim"},
    )
    assert vetoed.status_code == 422, vetoed.text
    assert vetoed.json() == {
        "detail": (
            "Experience bundle contains an unverified clinical claim or unsafe sensory modulation"
        )
    }
    assert len(client.get("/api/v1/studio/projects").json()) == projects_before
