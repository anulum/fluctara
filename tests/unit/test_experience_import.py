# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Independent experience import SQL qualification
"""Exercise real project SQL, whole-file replay and refusal before independent saves."""

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from sqlalchemy import Table, create_engine, func, select
from sqlalchemy.orm import Session

from fluctara.contracts.experience_bundle import (
    ExperiencePurchaseReference,
    ExperienceRights,
    ExperienceWorkspaceReference,
)
from fluctara.contracts.purchase_access import PurchaseAsset
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.experience_archive import build_experience_archive, read_experience_archive
from fluctara.studio.experience_bundle import ExperienceDeadlineExceeded
from fluctara.studio.experience_identity import ExperienceIdentity
from fluctara.studio.experience_import import import_experience_project
from fluctara.studio.export_lifecycle import StudioExportStores, open_studio_export_stores
from fluctara.studio.store import StudioConflict, StudioNotFound, StudioPolicyError, StudioStore
from fluctara.workspaces.references import (
    ReferenceNotFoundError,
    ReferenceWithdrawnError,
    discover_reference,
)
from tests.unit.test_experience_archive import archive_case


@pytest.fixture
def custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Session, StudioExportStores]]:
    """Use genuine original SQL models and account fences without unrelated route boot."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-independent-import-key")
    stores = open_studio_export_stores(FastAPI())
    engine = create_engine("sqlite://")
    for model in (StudioProjectRecord, StudioRevisionRecord):
        table = model.__table__
        assert isinstance(table, Table)
        table.create(engine)
    try:
        with Session(engine) as session:
            yield session, stores
    finally:
        stores.close()
        engine.dispose()


def admitted() -> None:
    """Leave this caller's valid verification operation admitted."""


def test_original_file_replay_new_account_and_changed_whole_bundle(
    custody: tuple[Session, StudioExportStores],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bind replay to every actual file byte, while a different account saves independently."""
    db, stores = custody
    case = archive_case(monkeypatch)
    now = datetime.now(UTC)
    changed = b"".join(
        build_experience_archive(
            case.portable,
            case.receipt,
            case.rights,
            case.media,
            case.identity,
            issued_at=now + timedelta(seconds=1),
        ).iter_bytes()
    )
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_KEY_ID")
    monkeypatch.delenv("FLUCTARA_EXPERIENCE_SIGNING_KEY_B64")
    reader = ExperienceIdentity.from_environment()
    first = import_experience_project(
        BytesIO(case.raw),
        hashlib.sha256(case.raw).hexdigest(),
        "original-file",
        "alice",
        db,
        stores,
        reader,
        admitted,
        merchant_id="",
        writes_enabled=True,
    )
    assert first.revision == 1 and first.sha256 == case.portable.sha256
    assert (
        import_experience_project(
            BytesIO(case.raw),
            hashlib.sha256(case.raw).hexdigest(),
            "original-file",
            "alice",
            db,
            stores,
            reader,
            admitted,
            merchant_id="",
            writes_enabled=True,
        )
        == first
    )
    assert db.scalar(select(func.count()).select_from(StudioProjectRecord)) == 1
    with pytest.raises(StudioConflict):
        import_experience_project(
            BytesIO(changed),
            hashlib.sha256(changed).hexdigest(),
            "original-file",
            "alice",
            db,
            stores,
            reader,
            admitted,
            merchant_id="",
            writes_enabled=True,
        )
    second = import_experience_project(
        BytesIO(case.raw),
        hashlib.sha256(case.raw).hexdigest(),
        "original-file",
        "bob",
        db,
        stores,
        reader,
        admitted,
        merchant_id="",
        writes_enabled=True,
    )
    assert second.project_id != first.project_id
    assert StudioStore(db).get("alice", first.project_id) == first
    assert db.scalar(select(func.count()).select_from(StudioProjectRecord)) == 2
    with pytest.raises(StudioNotFound):
        StudioStore(db).get("bob", first.project_id)


def test_read_only_rollback_keeps_original_file_and_project_readable(
    custody: tuple[Session, StudioExportStores],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop new writes without generating a signing key or losing independent file readers."""
    db, stores = custody
    case = archive_case(monkeypatch)
    first = import_experience_project(
        BytesIO(case.raw),
        hashlib.sha256(case.raw).hexdigest(),
        "original-file",
        "alice",
        db,
        stores,
        case.identity,
        admitted,
        merchant_id="",
        writes_enabled=True,
    )
    with pytest.raises(StudioPolicyError):
        import_experience_project(
            BytesIO(case.raw),
            hashlib.sha256(case.raw).hexdigest(),
            "new-disabled",
            "alice",
            db,
            stores,
            case.identity,
            admitted,
            merchant_id="",
            writes_enabled=False,
        )
    assert read_experience_archive(BytesIO(case.raw), case.identity).portable.sha256 == first.sha256
    assert StudioStore(db, writes_enabled=False).get("alice", first.project_id) == first
    assert db.scalar(select(func.count()).select_from(StudioProjectRecord)) == 1


def test_invalid_and_abandoned_files_never_create_a_project(
    custody: tuple[Session, StudioExportStores],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actual changed bytes and caller cancellation refuse before any original SQL save."""
    db, stores = custody
    case = archive_case(monkeypatch)
    altered = b"\x00" + case.raw[1:]
    with pytest.raises(ValueError):
        import_experience_project(
            BytesIO(altered),
            hashlib.sha256(altered).hexdigest(),
            "invalid-file",
            "alice",
            db,
            stores,
            case.identity,
            admitted,
            merchant_id="",
            writes_enabled=True,
        )

    def cancelled() -> None:
        """Signal the caller's actual supported cancellation/deadline boundary."""
        raise ExperienceDeadlineExceeded("Import caller stopped verification")

    with pytest.raises(ExperienceDeadlineExceeded):
        import_experience_project(
            BytesIO(case.raw),
            hashlib.sha256(case.raw).hexdigest(),
            "abandoned-file",
            "alice",
            db,
            stores,
            case.identity,
            cancelled,
            merchant_id="",
            writes_enabled=True,
        )
    assert db.scalar(select(func.count()).select_from(StudioProjectRecord)) == 0


@pytest.mark.parametrize("refusal", ["missing", "withdrawn", "expired"])
def test_signed_companions_need_current_permission_before_independent_save(
    custody: tuple[Session, StudioExportStores], monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Genuine complete signed files cannot replace missing, withdrawn or expired authority."""
    db, stores = custody
    case = archive_case(monkeypatch)
    original = discover_reference(
        "soundscape", "procedural-gentle-rain", "1.0.0", "alice", db
    ).reference
    if refusal == "expired":
        rights = ExperienceRights(
            projection="private",
            references=(
                ExperiencePurchaseReference(
                    purchase_id="original-purchase",
                    asset=PurchaseAsset(
                        asset_id="original-asset",
                        artifact_sha256="a" * 64,
                        byte_length=16,
                        media_type="audio/flac",
                    ),
                    media_licence_version="1.0.0",
                    expires_at=datetime.now(UTC) - timedelta(seconds=1),
                ),
            ),
        )
    else:
        reference = (
            original.model_copy(update={"id": "missing-source"})
            if refusal == "missing"
            else discover_reference(
                "soundscape", "procedural-gentle-rain", "0.9.0", "alice", db
            ).reference
        )
        rights = ExperienceRights(
            projection="private", references=(ExperienceWorkspaceReference(reference=reference),)
        )
    raw = b"".join(
        build_experience_archive(
            case.portable,
            case.receipt,
            rights,
            case.media,
            case.identity,
            issued_at=datetime.now(UTC),
        ).iter_bytes()
    )
    assert read_experience_archive(BytesIO(raw), case.identity).rights == rights
    with pytest.raises(ReferenceNotFoundError if refusal == "missing" else ReferenceWithdrawnError):
        import_experience_project(
            BytesIO(raw),
            hashlib.sha256(raw).hexdigest(),
            refusal,
            "alice",
            db,
            stores,
            case.identity,
            admitted,
            merchant_id="merchant",
            writes_enabled=True,
        )
    assert db.scalar(select(func.count()).select_from(StudioProjectRecord)) == 0
