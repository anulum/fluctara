# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Build Tests
"""Failure-closed tests for the offline atomic programme builder."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.claims.contracts import (
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
)
from fluctara.claims.store import ClaimLifecycleStore
from fluctara.contracts.programme_passport import (
    BuildGateResult,
    BuildGateStatus,
    ReproducibilityMode,
    seal_programme_passport,
)
from fluctara.programmes.build import (
    MANIFEST_FILENAME,
    PASSPORT_FILENAME,
    PUBLIC_PROJECTION_FILENAME,
    ProgrammeBuildViolation,
    build_programme_candidate,
    load_programme_candidate,
)
from tests.fixtures.programme_build_test_support import (
    ProgrammeBuildFixture,
    create_programme_build_fixture,
)


def _build(
    fixture: ProgrammeBuildFixture,
    *,
    build_id: str = "build.alpha-focus.1",
    claim_authority: ClaimLifecycleStore | None = None,
) -> Path:
    return build_programme_candidate(
        build_id=build_id,
        built_at=datetime(2026, 8, 26, tzinfo=UTC),
        passport=fixture.passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=fixture.release_root,
        gate_results=fixture.gates,
        output_root=fixture.output_root,
        claim_authority=claim_authority,
    )


def _product_claim(store: ClaimLifecycleStore) -> dict[str, object]:
    expires_at = datetime(2027, 8, 26, tzinfo=UTC)
    current = store.submit_claim(
        "owner",
        ClaimSubmission.model_validate(
            {
                "idempotency_key": "programme-product-claim",
                "statement": "This programme has passed its bounded evidence review.",
                "origin": "evidence_review",
                "intended_use": "product_claim",
                "stage": "speculative",
                "source": {
                    "source_id": "source.alpha-focus",
                    "source_version": "1.0.0",
                    "source_sha256": f"sha256:{'1' * 64}",
                },
                "evidence": (
                    {
                        "graph_id": "graph.alpha-focus.1",
                        "graph_revision": 1,
                        "graph_sha256": f"sha256:{'2' * 64}",
                    },
                ),
                "expires_at": expires_at,
            }
        ),
    )
    for stage in ("exploratory", "measured", "analysed", "replicated", "product_supported"):
        revision = current.revision + 1
        current = store.promote_claim(
            "reviewer",
            current.claim_id,
            ClaimPromotion.model_validate(
                {
                    "expected_revision": current.revision,
                    "target_stage": stage,
                    "evidence": (
                        {
                            "graph_id": f"graph.alpha-focus.{revision}",
                            "graph_revision": revision,
                            "graph_sha256": f"sha256:{revision:064x}",
                        },
                    ),
                    "reason": f"Accountable review for {stage}",
                    "expires_at": expires_at,
                    "reviewer_kind": "accountable_human",
                }
            ),
            evidence_clear=True,
        )
    return {
        "claim_id": current.claim_id,
        "status": "product_supported",
        "evidence_graph_id": current.evidence[0].graph_id,
        "evidence_graph_revision": current.evidence[0].graph_revision,
        "evidence_graph_sha256": current.evidence[0].graph_sha256.removeprefix("sha256:"),
        "claim_object_sha256": "3" * 64,
        "expires_at": expires_at,
        "intended_use": "product_claim",
        "claim_lifecycle_revision": current.revision,
        "claim_lifecycle_sha256": current.record_sha256,
        "claim_lifecycle_mac": current.integrity_mac,
    }


def test_deterministic_build_is_exact_atomic_and_public_safe(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    candidate = _build(fixture)
    manifest = load_programme_candidate(candidate)

    assert manifest.build_id == "build.alpha-focus.1"
    assert manifest.reproducibility.confirmation_inventory_sha256 is not None
    assert manifest.passport.passport_sha256 == fixture.passport.passport_sha256
    observed_files = {
        path.relative_to(candidate).as_posix() for path in candidate.rglob("*") if path.is_file()
    }
    assert observed_files == {
        MANIFEST_FILENAME,
        PASSPORT_FILENAME,
        PUBLIC_PROJECTION_FILENAME,
        "media/master.wav",
        "source/source.bin",
        "release-evidence/asset.alpha-focus.master.json",
    }
    public_text = (candidate / PUBLIC_PROJECTION_FILENAME).read_text()
    assert "source/source.bin" not in public_text
    assert manifest.build_state == "candidate_not_published"


def test_product_build_requires_current_accountable_claim_authority(tmp_path: Path) -> None:
    store = ClaimLifecycleStore(
        ":memory:",
        integrity_key=b"programme-build-claim-authority-key" * 2,
        clock=lambda: datetime(2026, 8, 26, tzinfo=UTC),
    )
    claim_state = _product_claim(store)
    fixture = create_programme_build_fixture(tmp_path, claim_state=claim_state)

    with pytest.raises(ProgrammeBuildViolation, match="claim authority failed closed"):
        _build(fixture)
    assert _build(fixture, claim_authority=store).is_dir()

    claim_revision = claim_state["claim_lifecycle_revision"]
    assert isinstance(claim_revision, int)
    store.revoke_claim(
        "owner",
        str(claim_state["claim_id"]),
        ClaimRevocation(
            expected_revision=claim_revision,
            reason="Evidence withdrawn after assembly",
        ),
    )
    with pytest.raises(ProgrammeBuildViolation, match="claim authority failed closed"):
        _build(fixture, build_id="build.alpha-focus.revoked", claim_authority=store)


def test_product_build_rejects_a_fabricated_lifecycle_receipt(tmp_path: Path) -> None:
    store = ClaimLifecycleStore(
        ":memory:",
        integrity_key=b"programme-build-claim-authority-key" * 2,
        clock=lambda: datetime(2026, 8, 26, tzinfo=UTC),
    )
    claim_state = _product_claim(store)
    claim_state["claim_lifecycle_mac"] = "0" * 64
    fixture = create_programme_build_fixture(tmp_path, claim_state=claim_state)

    with pytest.raises(ProgrammeBuildViolation, match="claim authority failed closed"):
        _build(fixture, claim_authority=store)


def test_retained_source_build_records_custody_without_false_rebuild(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(
        tmp_path,
        mode=ReproducibilityMode.RETAINED_NONDETERMINISTIC_SOURCE,
    )
    manifest = load_programme_candidate(_build(fixture))

    assert manifest.reproducibility.confirmation_inventory_sha256 is None
    assert manifest.reproducibility.retained_source_ids == ("source.alpha-focus",)


@pytest.mark.parametrize("mutation", ["missing", "tampered", "symlink", "directory"])
def test_primary_asset_failures_leave_no_candidate(tmp_path: Path, mutation: str) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    asset = fixture.primary_root / "source" / "source.bin"
    if mutation == "missing":
        asset.unlink()
    elif mutation == "tampered":
        asset.write_bytes(b"tampered")
    elif mutation == "symlink":
        target = tmp_path / "outside.bin"
        target.write_bytes(asset.read_bytes())
        asset.unlink()
        asset.symlink_to(target)
    else:
        asset.unlink()
        asset.mkdir()

    with pytest.raises(ProgrammeBuildViolation):
        _build(fixture)
    assert not fixture.output_root.exists()


def test_symlink_asset_root_is_rejected(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    linked = tmp_path / "linked-primary"
    linked.symlink_to(fixture.primary_root, target_is_directory=True)

    with pytest.raises(ProgrammeBuildViolation, match="asset root cannot be a symlink"):
        build_programme_candidate(
            build_id="build.alpha-focus.1",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=fixture.passport,
            primary_root=linked,
            confirmation_root=fixture.confirmation_root,
            release_root=fixture.release_root,
            gate_results=fixture.gates,
            output_root=fixture.output_root,
        )


def test_asset_root_must_be_a_directory(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    root_file = tmp_path / "root-file"
    root_file.write_bytes(b"not-a-directory")
    with pytest.raises(ProgrammeBuildViolation, match="asset root must be a directory"):
        build_programme_candidate(
            build_id="build.alpha-focus.1",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=fixture.passport,
            primary_root=root_file,
            confirmation_root=fixture.confirmation_root,
            release_root=fixture.release_root,
            gate_results=fixture.gates,
            output_root=fixture.output_root,
        )


def test_reproducibility_claims_fail_closed(tmp_path: Path) -> None:
    deterministic = create_programme_build_fixture(tmp_path / "deterministic")
    with pytest.raises(ProgrammeBuildViolation, match="requires a confirmation root"):
        build_programme_candidate(
            build_id="build.missing-confirmation",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=deterministic.passport,
            primary_root=deterministic.primary_root,
            confirmation_root=None,
            release_root=deterministic.release_root,
            gate_results=deterministic.gates,
            output_root=deterministic.output_root,
        )
    retained = create_programme_build_fixture(
        tmp_path / "retained",
        mode=ReproducibilityMode.RETAINED_NONDETERMINISTIC_SOURCE,
    )
    with pytest.raises(ProgrammeBuildViolation, match="cannot claim a confirmation root"):
        build_programme_candidate(
            build_id="build.false-confirmation",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=retained.passport,
            primary_root=retained.primary_root,
            confirmation_root=retained.primary_root,
            release_root=retained.release_root,
            gate_results=retained.gates,
            output_root=retained.output_root,
        )


def test_divergent_rebuild_and_gate_failures_are_atomic(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    assert fixture.confirmation_root is not None
    (fixture.confirmation_root / "source" / "source.bin").write_bytes(b"different")
    with pytest.raises(ProgrammeBuildViolation):
        _build(fixture)
    assert not fixture.output_root.exists()

    fresh = create_programme_build_fixture(tmp_path / "gates")
    missing = fresh.gates[:-1]
    with pytest.raises(ProgrammeBuildViolation, match="manifest failed closed"):
        build_programme_candidate(
            build_id="build.missing-gate",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=fresh.passport,
            primary_root=fresh.primary_root,
            confirmation_root=fresh.confirmation_root,
            release_root=fresh.release_root,
            gate_results=missing,
            output_root=fresh.output_root,
        )
    failing = list(fresh.gates)
    failing[0] = BuildGateResult(
        gate_id=failing[0].gate_id,
        status=BuildGateStatus.FAIL,
        evidence_sha256=failing[0].evidence_sha256,
        reason_code="fixture_failure",
    )
    with pytest.raises(ProgrammeBuildViolation, match="manifest failed closed"):
        build_programme_candidate(
            build_id="build.failed-gate",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=fresh.passport,
            primary_root=fresh.primary_root,
            confirmation_root=fresh.confirmation_root,
            release_root=fresh.release_root,
            gate_results=failing,
            output_root=fresh.output_root,
        )


@pytest.mark.parametrize("mutation", ["missing", "bytes", "links", "passport_link"])
def test_release_evidence_failures_are_rejected(tmp_path: Path, mutation: str) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    release = fixture.release_root / "release.alpha-focus.1"
    if mutation == "missing":
        (release / "release-receipt.json").unlink()
    elif mutation == "bytes":
        (release / "artifact.wav").write_bytes(b"not-the-master")
    elif mutation == "links":
        receipt_path = release / "release-receipt.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["programme_id"] = "programme.wrong"
        receipt_path.write_text(json.dumps(receipt))

    passport = fixture.passport
    if mutation == "passport_link":
        body = passport.model_dump(mode="json", by_alias=True)
        body.pop("passport_sha256")
        body["programme_version"] = "2.0.0"
        passport = seal_programme_passport(body)

    with pytest.raises(ProgrammeBuildViolation, match="release"):
        build_programme_candidate(
            build_id="build.alpha-focus.1",
            built_at=datetime(2026, 8, 26, tzinfo=UTC),
            passport=passport,
            primary_root=fixture.primary_root,
            confirmation_root=fixture.confirmation_root,
            release_root=fixture.release_root,
            gate_results=fixture.gates,
            output_root=fixture.output_root,
        )


def test_existing_destination_is_not_overwritten(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    candidate = _build(fixture)
    marker = candidate / "owner-marker"
    marker.write_text("preserve")

    with pytest.raises(ProgrammeBuildViolation, match="already exists"):
        _build(fixture)
    assert marker.read_text() == "preserve"


def test_build_id_cannot_select_a_nested_or_escaping_destination(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    with pytest.raises(ProgrammeBuildViolation, match="single safe directory component"):
        _build(fixture, build_id="nested/build")
    assert not fixture.output_root.exists()


def test_atomic_rename_race_preserves_competing_destination(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    destination = fixture.output_root / "build.alpha-focus.1"
    marker = destination / "owner-marker"
    competitor_finished = threading.Event()

    def create_competing_destination() -> None:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if fixture.output_root.exists() and any(
                fixture.output_root.glob(".build.alpha-focus.1.*")
            ):
                destination.mkdir()
                marker.write_text("preserve")
                competitor_finished.set()
                return
            time.sleep(0.001)

    competitor = threading.Thread(target=create_competing_destination)
    competitor.start()
    with pytest.raises(OSError):
        _build(fixture)
    competitor.join(timeout=120)

    assert competitor_finished.is_set()
    assert marker.read_text() == "preserve"
    assert not tuple(fixture.output_root.glob(".build.alpha-focus.1.*"))


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("extra", "missing or unexpected"),
        ("asset", "bytes do not match"),
        ("metadata", "metadata is invalid"),
        ("public", "metadata is invalid"),
        ("receipt", "release evidence"),
        ("receipt-json", "release evidence is unreadable"),
        ("receipt-content", "release evidence verification failed"),
        ("coherent-passport", "metadata projections disagree"),
        ("symlink", "cannot contain symlinks"),
    ],
)
def test_loaded_candidate_detects_every_tamper(
    tmp_path: Path,
    mutation: str,
    message: str,
) -> None:
    fixture = create_programme_build_fixture(tmp_path)
    candidate = _build(fixture)
    if mutation == "extra":
        (candidate / "extra.bin").write_bytes(b"extra")
    elif mutation == "asset":
        (candidate / "source" / "source.bin").write_bytes(b"tampered")
    elif mutation == "metadata":
        (candidate / PASSPORT_FILENAME).write_text("{}")
    elif mutation == "public":
        payload = json.loads((candidate / PUBLIC_PROJECTION_FILENAME).read_text())
        payload["programme_version"] = "2.0.0"
        (candidate / PUBLIC_PROJECTION_FILENAME).write_text(json.dumps(payload))
    elif mutation == "receipt":
        receipt = candidate / "release-evidence" / "asset.alpha-focus.master.json"
        payload = json.loads(receipt.read_text())
        payload["release_receipt_sha256"] = "0" * 64
        receipt.write_text(json.dumps(payload))
    elif mutation == "receipt-json":
        receipt = candidate / "release-evidence" / "asset.alpha-focus.master.json"
        receipt.write_text("{")
    elif mutation == "receipt-content":
        receipt = candidate / "release-evidence" / "asset.alpha-focus.master.json"
        payload = json.loads(receipt.read_text())
        payload["programme_id"] = "programme.tampered"
        receipt.write_text(json.dumps(payload))
    elif mutation == "coherent-passport":
        passport_path = candidate / PASSPORT_FILENAME
        payload = json.loads(passport_path.read_text())
        payload.pop("passport_sha256")
        payload["programme_version"] = "2.0.0"
        passport = seal_programme_passport(payload)
        passport_path.write_text(passport.model_dump_json(by_alias=True))
    else:
        target = tmp_path / "outside"
        target.write_bytes(b"outside")
        (candidate / "unexpected-link").symlink_to(target)

    with pytest.raises(ProgrammeBuildViolation, match=message):
        load_programme_candidate(candidate)


@pytest.mark.parametrize("kind", ["missing", "file", "symlink"])
def test_candidate_root_must_be_a_real_directory(tmp_path: Path, kind: str) -> None:
    candidate = tmp_path / "candidate"
    if kind == "file":
        candidate.write_text("not a directory")
    elif kind == "symlink":
        target = tmp_path / "target"
        target.mkdir()
        candidate.symlink_to(target, target_is_directory=True)

    with pytest.raises(ProgrammeBuildViolation):
        load_programme_candidate(candidate)
