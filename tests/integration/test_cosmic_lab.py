# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab public/runtime tests
"""Real API, persistence, BOLA, bounds and deterministic export tests of the Experimental Lab."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
from fluctara.api.v1.cosmic_lab import router
from fluctara.api.v1.deps import get_current_user_id
from fluctara.cosmic.lab_bundle import build_lab_bundle, inspect_bundle_manifest
from fluctara.cosmic.lab_contracts import LabExplorationContent
from fluctara.cosmic.lab_store import CosmicLabStore, LabPolicyError
from fluctara.cosmic.provenance import get_cosmic_record_store
from fluctara.cosmic.sonification import SonificationRenderError
from fluctara.db.deps import get_db
from fluctara.db.models import (
    Base,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
)
from fluctara.server import create_app


@pytest.fixture
def lab_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, dict[str, str], sessionmaker[Session]]]:
    """Create a real shared in-memory ORM and switchable authenticated owner."""

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "cosmic-lab-test-key")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    owner = {"id": "owner-alpha"}

    def database() -> Iterator[Session]:
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    def current_owner() -> str:
        return owner["id"]

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user_id] = current_owner
    with TestClient(app) as client:
        yield client, owner, sessions
    engine.dispose()


def _sonification(*, point_count: int = 2, frames_per_point: int = 800) -> dict[str, Any]:
    record = get_cosmic_record_store().get_record("catalogue:sirius:j2000")
    assert record is not None
    denominator = max(point_count - 1, 1)
    return {
        "schema_version": "fluctara.cosmic-sonification-request.v1",
        "compiled_at": "2026-08-26T12:00:00Z",
        "dataset": {
            "dataset_id": "lab-sirius-demo",
            "dataset_version": "1",
            "source_records": [record.model_dump(mode="json")],
            "points": [
                {
                    "time_offset_ns": index * 1_000_000_000,
                    "source_record_ids": ["catalogue:sirius:j2000"],
                    "values": {"brightness": index / denominator},
                }
                for index in range(point_count)
            ],
        },
        "config": {
            "sample_rate_hz": 8_000,
            "frames_per_point": frames_per_point,
            "mappings": [
                {
                    "mapping_id": "pitch",
                    "dimension_id": "brightness",
                    "parameter": "frequency_hz",
                    "input_minimum": 0.0,
                    "input_maximum": 1.0,
                    "output_minimum": 220.0,
                    "output_maximum": 440.0,
                }
            ],
        },
    }


def _content(
    *, title: str = "Sirius brightness mapping", point_count: int = 2, frames: int = 800
) -> dict[str, Any]:
    return {
        "title": title,
        "hypothesis": {
            "question": "Does brightness remain perceptually ordered after mapping?",
            "rationale": "A monotonic mapping should preserve ordering.",
            "falsification": "Listeners cannot identify the ascending order.",
            "limitations": "An audition is representation, not evidence of physical influence.",
        },
        "sonification_request": _sonification(point_count=point_count, frames_per_point=frames),
        "annotations": [],
    }


def _create(key: str = "lab-create-1", **content: Any) -> dict[str, Any]:
    return {"idempotency_key": key, "content": _content(**content)}


def test_contracts_reject_blank_unknown_and_excessive_content() -> None:
    blank = _content()
    blank["title"] = "   "
    with pytest.raises(ValidationError, match="title cannot be blank"):
        LabExplorationContent.model_validate(blank)

    blank_hypothesis = _content()
    blank_hypothesis["hypothesis"]["question"] = "\t"
    with pytest.raises(ValidationError, match="hypothesis text cannot be blank"):
        LabExplorationContent.model_validate(blank_hypothesis)

    annotation = _content()
    annotation["annotations"] = [
        {
            "annotation_id": "note-1",
            "kind": "note",
            "text": "  ",
            "observed_at": "2026-08-26T12:00:00Z",
        }
    ]
    with pytest.raises(ValidationError, match="annotation text cannot be blank"):
        LabExplorationContent.model_validate(annotation)

    unknown = _content()
    unknown["programme_id"] = "forbidden"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        LabExplorationContent.model_validate(unknown)

    with pytest.raises(ValidationError, match="at most 64 points"):
        LabExplorationContent.model_validate(_content(point_count=65))
    with pytest.raises(ValidationError, match="exceeds 480000 frames"):
        LabExplorationContent.model_validate(_content(point_count=6, frames=96_000))


def test_real_application_registry_exposes_the_owner_lab_routes() -> None:
    """Prove the production lazy-router registry includes every COS004 path."""

    anonymous = TestClient(create_app())
    root = "/api/v1/cosmic/lab/explorations"
    assert anonymous.get(root).status_code == 401
    assert anonymous.post(root, json={}).status_code == 401
    assert anonymous.get(f"{root}/lab.unknown").status_code == 401
    assert anonymous.get(f"{root}/lab.unknown/audition").status_code == 401
    assert anonymous.get(f"{root}/lab.unknown/bundle").status_code == 401


def test_owner_crud_revision_custody_and_bola(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    client, owner, _sessions = lab_runtime
    created = client.post("/api/v1/cosmic/lab/explorations", json=_create())
    assert created.status_code == 201
    first = created.json()
    exploration_id = first["exploration_id"]
    assert first["revision"] == first["revision_count"] == 1
    assert first["snapshot"]["evidence_label"] == "exploratory_not_validated"
    assert first["promotion_allowed"] is False
    assert first["public_sharing_allowed"] is False

    replay = client.post("/api/v1/cosmic/lab/explorations", json=_create())
    assert replay.status_code == 201
    assert replay.json() == first
    changed_replay = client.post(
        "/api/v1/cosmic/lab/explorations",
        json=_create(title="Changed idempotent content"),
    )
    assert changed_replay.status_code == 409

    listing = client.get("/api/v1/cosmic/lab/explorations?limit=1")
    assert listing.json()["items"] == [first]
    assert client.get("/api/v1/cosmic/lab/explorations?limit=0").status_code == 422
    assert client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}").json() == first

    owner["id"] = "owner-beta"
    assert client.get("/api/v1/cosmic/lab/explorations").json() == {"items": [], "count": 0}
    assert client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}").status_code == 404
    assert (
        client.put(
            f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=1",
            json={"idempotency_key": "foreign-revise", "content": _content()},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/bundle").status_code == 404

    owner["id"] = "owner-alpha"
    revised_content = _content(title="Revised mapping")
    revised_content["annotations"] = [
        {
            "annotation_id": "observation-1",
            "kind": "observation",
            "text": "  Ordering was audible in this audition.  ",
            "observed_at": "2026-08-26T12:05:00Z",
        }
    ]
    revision_request = {"idempotency_key": "lab-revise-2", "content": revised_content}
    revised = client.put(
        f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=1",
        json=revision_request,
    )
    assert revised.status_code == 200
    second = revised.json()
    assert second["revision"] == second["revision_count"] == 2
    assert second["snapshot"]["content"]["annotations"][0]["text"] == (
        "Ordering was audible in this audition."
    )
    assert (
        client.put(
            f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=1",
            json={"idempotency_key": "stale-revision", "content": revised_content},
        ).status_code
        == 409
    )
    replay_revision = client.put(
        f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=1",
        json=revision_request,
    )
    assert replay_revision.status_code == 200
    assert replay_revision.json() == second
    conflicting_replay = client.put(
        f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=2",
        json={
            "idempotency_key": "lab-revise-2",
            "content": _content(title="Conflicting revision replay"),
        },
    )
    assert conflicting_replay.status_code == 409


def test_audition_bundle_determinism_and_encrypted_storage(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    client, _owner, sessions = lab_runtime
    first = client.post("/api/v1/cosmic/lab/explorations", json=_create()).json()
    exploration_id = first["exploration_id"]
    client.put(
        f"/api/v1/cosmic/lab/explorations/{exploration_id}?expected_revision=1",
        json={
            "idempotency_key": "lab-revise-2",
            "content": _content(title="Second revision"),
        },
    )

    audition = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/audition")
    assert audition.status_code == 200
    assert audition.headers["x-fluctara-lab-evidence"] == "exploratory_not_validated"
    assert audition.headers["x-fluctara-lab-public-sharing"] == "forbidden"
    assert (
        hashlib.sha256(audition.content).hexdigest()
        == (audition.headers["x-fluctara-lab-package-sha256"])
    )
    with zipfile.ZipFile(io.BytesIO(audition.content)) as package:
        assert package.read("audition.wav").startswith(b"RIFF")

    bundle_a = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/bundle")
    bundle_b = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/bundle")
    assert bundle_a.status_code == 200
    assert bundle_a.content == bundle_b.content
    assert (
        bundle_a.headers["x-fluctara-lab-bundle-sha256"]
        == hashlib.sha256(bundle_a.content).hexdigest()
    )
    manifest = inspect_bundle_manifest(bundle_a.content)
    assert manifest["revision_count"] == 2
    assert manifest["promotion_allowed"] is False
    with zipfile.ZipFile(io.BytesIO(bundle_a.content)) as bundle:
        assert {"revisions/0001.json", "revisions/0002.json", "audition_package.zip"} <= set(
            bundle.namelist()
        )
        exported = json.loads(bundle.read("revisions/0002.json"))
        assert exported["snapshot"]["content"]["title"] == "Second revision"

    with sessions() as db:
        rows = tuple(db.scalars(select(CosmicLabRevisionRecord)))
        assert len(rows) == 2
        assert all(row.snapshot_ciphertext.startswith("phi1:") for row in rows)
        revisions = CosmicLabStore(db).revisions("owner-alpha", exploration_id)
        direct, digest = build_lab_bundle(revisions)
        assert direct == bundle_a.content
        assert digest == bundle_a.headers["x-fluctara-lab-bundle-sha256"]


def test_delete_erases_values_and_replays_value_free_receipt(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    client, _owner, sessions = lab_runtime
    created = client.post("/api/v1/cosmic/lab/explorations", json=_create()).json()
    exploration_id = created["exploration_id"]
    assert (
        client.request(
            "DELETE",
            f"/api/v1/cosmic/lab/explorations/{exploration_id}",
            json={"idempotency_key": "delete-stale", "expected_revision": 2},
        ).status_code
        == 409
    )
    request = {"idempotency_key": "delete-lab-1", "expected_revision": 1}
    deleted = client.request(
        "DELETE", f"/api/v1/cosmic/lab/explorations/{exploration_id}", json=request
    )
    assert deleted.status_code == 200
    receipt = deleted.json()
    assert receipt["deleted_revisions"] == 1
    assert receipt["retained_boundary"].startswith("value-free deletion evidence only")
    replay = client.request(
        "DELETE", f"/api/v1/cosmic/lab/explorations/{exploration_id}", json=request
    )
    assert replay.json() == receipt
    assert client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}").status_code == 404
    conflicting = client.request(
        "DELETE",
        f"/api/v1/cosmic/lab/explorations/{exploration_id}",
        json={"idempotency_key": "delete-lab-1", "expected_revision": 2},
    )
    assert conflicting.status_code == 409

    with sessions() as db:
        assert db.scalar(select(CosmicLabRevisionRecord)) is None
        tombstone = db.scalar(select(CosmicLabTombstoneRecord))
        assert tombstone is not None
        serialized = " ".join(str(value) for value in vars(tombstone).values())
        assert "Sirius" not in serialized
        assert "brightness" not in serialized


def test_policy_and_custody_fail_closed(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _owner, sessions = lab_runtime
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    response = client.post(
        "/api/v1/cosmic/lab/explorations", json=_create(key="unencrypted-create")
    )
    assert (response.status_code, response.json()) == (
        503,
        {"detail": "The Experimental Lab is temporarily unavailable. Please try again later."},
    )

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "cosmic-lab-test-key")
    created = client.post("/api/v1/cosmic/lab/explorations", json=_create()).json()
    with sessions() as db:
        db.execute(delete(CosmicLabRevisionRecord))
        db.commit()
        with pytest.raises(LabPolicyError, match="custody is incomplete"):
            CosmicLabStore(db).get("owner-alpha", created["exploration_id"])
    # Over HTTP the custody refusal keeps its authored sentence and its 503.
    broken = client.get(f"/api/v1/cosmic/lab/explorations/{created['exploration_id']}")
    assert (broken.status_code, broken.json()) == (
        503,
        {"detail": "Lab revision custody is incomplete"},
    )


def test_stale_audition_is_rejected_at_the_public_runtime(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    client, _owner, _sessions = lab_runtime
    body = _create(key="stale-create")
    freshness = body["content"]["sonification_request"]["dataset"]["source_records"][0]["freshness"]
    freshness["valid_until"] = "2026-08-25T00:00:00Z"
    created = client.post("/api/v1/cosmic/lab/explorations", json=body)
    assert created.status_code == 201
    exploration_id = created.json()["exploration_id"]
    response = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/audition")
    assert response.status_code == 422
    assert "stale source records rejected" in response.json()["detail"]
    bundle = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/bundle")
    assert bundle.status_code == 422
    assert "stale source records rejected" in bundle.json()["detail"]


def test_renderer_unavailability_maps_to_a_bounded_service_error(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inject the real compiler's documented unavailability failure at the API edge."""

    client, _owner, _sessions = lab_runtime
    created = client.post("/api/v1/cosmic/lab/explorations", json=_create()).json()
    exploration_id = created["exploration_id"]

    def unavailable(_request: object) -> object:
        raise SonificationRenderError("Rust renderer returned an unexpected PCM shape")

    engine_sentence = {"detail": ENGINE_UNAVAILABLE}
    monkeypatch.setattr("fluctara.api.v1.cosmic_lab.compile_sonification", unavailable)
    audition = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/audition")
    # The renderer diagnostic names native internals; the caller reads the engine sentence.
    assert (audition.status_code, audition.json()) == (503, engine_sentence)

    monkeypatch.setattr("fluctara.cosmic.lab_bundle.compile_sonification", unavailable)
    bundle = client.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/bundle")
    assert (bundle.status_code, bundle.json()) == (503, engine_sentence)

    def unrelated(_request: object) -> object:
        raise RuntimeError("internal-fault-marker")

    monkeypatch.setattr("fluctara.api.v1.cosmic_lab.compile_sonification", unrelated)
    faulting = TestClient(client.app, headers=dict(client.headers), raise_server_exceptions=False)
    try:
        fault = faulting.get(f"/api/v1/cosmic/lab/explorations/{exploration_id}/audition")
    finally:
        faulting.close()
    # Only the renderer's own error class is a 503; another fault stays a server error.
    assert fault.status_code == 500
    assert "internal-fault-marker" not in fault.text


def test_workspace_reference_reads_exact_revision_without_cross_owner_disclosure(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    """Project pointers survive edits and refuse foreign, absent and deleted roots."""
    from fluctara.api.v1.workspace_references import router as reference_router

    client, owner, _ = lab_runtime
    cast(FastAPI, client.app).include_router(reference_router)
    created = client.post("/api/v1/cosmic/lab/explorations", json=_create()).json()
    identity = created["exploration_id"]
    path = f"/api/v1/workspace-references/cosmic-lab/{identity}"
    first = client.get(path, params={"version": "1"})
    assert first.status_code == 200
    reference = first.json()["reference"]
    assert reference["sha256"] == created["content_sha256"]
    changed = client.put(
        f"/api/v1/cosmic/lab/explorations/{identity}",
        params={"expected_revision": 1},
        json={"idempotency_key": "revise-pointer", "content": _content(title="Revised")},
    )
    assert changed.status_code == 200
    assert client.get(path, params={"version": "1"}).json() == first.json()
    assert (
        client.get(path, params={"version": "2"}).json()["reference"]["sha256"]
        != reference["sha256"]
    )
    assert client.get(path, params={"version": "3"}).status_code == 404
    assert client.get(path, params={"version": "01"}).status_code == 422
    assert client.post("/api/v1/workspace-references/resolve", json=reference).status_code == 200
    owner["id"] = "other-owner"
    denied = client.post("/api/v1/workspace-references/resolve", json=reference)
    missing = client.post(
        "/api/v1/workspace-references/resolve", json={**reference, "id": "missing"}
    )
    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()
    owner["id"] = "owner-alpha"
    removed = client.request(
        "DELETE",
        f"/api/v1/cosmic/lab/explorations/{identity}",
        json={"idempotency_key": "delete-pointer", "expected_revision": 2},
    )
    assert removed.status_code == 200
    assert client.post("/api/v1/workspace-references/resolve", json=reference).status_code == 404


def test_reference_rollout_rollback_reupgrade_preserves_legacy_project_custody(
    lab_runtime: tuple[TestClient, dict[str, str], sessionmaker[Session]],
) -> None:
    """Old and new router compositions retain the same persisted project revisions."""
    from fluctara.api.v1.workspace_references import router as reference_router

    legacy, _, _ = lab_runtime
    created = legacy.post(
        "/api/v1/cosmic/lab/explorations", json=_create("legacy-reference")
    ).json()
    identity = created["exploration_id"]
    source_path = f"/api/v1/cosmic/lab/explorations/{identity}"
    reference_path = f"/api/v1/workspace-references/cosmic-lab/{identity}?version=1"
    assert legacy.get(reference_path).status_code == 404

    upgraded = FastAPI()
    upgraded.include_router(router)
    upgraded.include_router(reference_router)
    upgraded.dependency_overrides.update(cast(FastAPI, legacy.app).dependency_overrides)
    with TestClient(upgraded) as current:
        response = current.get(reference_path)
        assert response.status_code == 200
        pinned = response.json()["reference"]
        assert pinned["sha256"] == created["content_sha256"]

    # The previous application still reads and writes its existing format.
    assert legacy.get(source_path).json()["content_sha256"] == created["content_sha256"]
    revised = legacy.put(
        source_path,
        params={"expected_revision": 1},
        json={"idempotency_key": "legacy-edit", "content": _content(title="Edited after rollback")},
    )
    assert revised.status_code == 200
    assert legacy.post("/api/v1/workspace-references/resolve", json=pinned).status_code == 404
    with TestClient(upgraded) as current:
        restored = current.post("/api/v1/workspace-references/resolve", json=pinned)
        assert restored.status_code == 200
        assert restored.json()["reference"] == pinned
        assert current.get(source_path).json()["revision"] == 2
