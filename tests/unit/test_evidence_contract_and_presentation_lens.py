# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for shared seven-class evidence contract and persisted presentation lens
"""Contract, cross-repo parity, and authenticated API tests for evidence and lens."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient
from tools.check_evidence_contract import live_evidence_contract, verify_evidence_contract
from tools.check_evidence_contract import main as check_contract_main

from fluctara.claims.contracts import ClaimEvidenceStage, ClaimOrigin
from fluctara.claims.policy import (
    CLAIM_STAGE_TO_EVIDENCE_CLASS,
    EVIDENCE_CLASSES,
    EVIDENCE_LABELS,
    ClaimPolicyViolation,
    EvidenceClass,
    evidence_class_for_claim,
    evidence_contract_table,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.i18n.suite import (
    AccessibilityProfile,
    I18nAccessibilitySuite,
    I18nValidationError,
    PresentationLens,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONTRACT_PATH = _REPO_ROOT / "schemas" / "evidence-contract.json"


class TestSharedEvidenceContract:
    """Verify canonical backend-to-app seven-class epistemic contract and JSON parity."""

    def test_live_policy_matches_committed_evidence_contract_json(self) -> None:
        """Live policy enum, labels, and stage map equal schemas/evidence-contract.json."""
        committed = json.loads(_CONTRACT_PATH.read_text(encoding="utf-8"))
        table = evidence_contract_table()
        assert table == committed
        assert table["schema"] == "fluctara.evidence-contract.v1"
        assert [item.value for item in EVIDENCE_CLASSES] == committed["classes"]
        assert {item.value: EVIDENCE_LABELS[item] for item in EVIDENCE_CLASSES} == committed[
            "labels"
        ]
        assert set(CLAIM_STAGE_TO_EVIDENCE_CLASS.keys()) == set(ClaimEvidenceStage)
        assert set(table["stage_mapping"].values()).issubset(set(committed["classes"]))

    def test_script_mode_puts_this_checkout_src_first_and_returns_live_policy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Run as a plain script, the verifier adds its own src tree once and reads live policy."""
        src_dir = str(Path(__file__).resolve().parents[2] / "src")
        monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry != src_dir])
        assert live_evidence_contract() == evidence_contract_table()
        assert sys.path[0] == src_dir
        monkeypatch.setattr(sys, "path", ["/elsewhere/src", *sys.path[1:], src_dir])
        assert live_evidence_contract() == evidence_contract_table()
        assert sys.path[0] == src_dir
        assert sys.path.count(src_dir) == 1

    def test_plain_script_reads_its_own_checkout_when_another_src_is_listed_first(
        self, tmp_path: Path
    ) -> None:
        """With a foreign checkout ahead on PYTHONPATH, the script still verifies its own policy."""
        repo_root = Path(__file__).resolve().parents[2]
        foreign_policy = tmp_path / "foreign" / "src" / "fluctara" / "claims"
        foreign_policy.mkdir(parents=True)
        (foreign_policy.parent / "__init__.py").write_text("", encoding="utf-8")
        (foreign_policy / "__init__.py").write_text("", encoding="utf-8")
        (foreign_policy / "policy.py").write_text(
            "def evidence_contract_table():\n    return {'schema': 'foreign'}\n", encoding="utf-8"
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONPATH", "PYTHONHOME"}
        }
        env["PYTHONPATH"] = os.pathsep.join(
            [str(tmp_path / "foreign" / "src"), str(repo_root / "src")]
        )
        result = subprocess.run(
            [sys.executable, str(repo_root / "tools" / "check_evidence_contract.py")],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.startswith("PASS: evidence contract matches live policy")

    def test_cross_repository_contract_verifier_detects_drift(self, tmp_path: Path) -> None:
        """Cross-repo verifier passes on matching copies and fails closed on drift."""
        fake_app = tmp_path / "app"
        (fake_app / "config").mkdir(parents=True)
        (fake_app / "config" / "evidence-contract.json").write_text(
            _CONTRACT_PATH.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        assert verify_evidence_contract(_REPO_ROOT, fake_app) == []
        assert check_contract_main(["--repo-root", str(_REPO_ROOT), "--app", str(fake_app)]) == 0

        # Mutate the app copy with an unmapped eighth evidence tag -> verifier fails closed.
        drifted = json.loads(_CONTRACT_PATH.read_text(encoding="utf-8"))
        drifted["classes"].append("invented_tier")
        (fake_app / "config" / "evidence-contract.json").write_text(
            json.dumps(drifted, indent=2) + "\n",
            encoding="utf-8",
        )
        errors = verify_evidence_contract(_REPO_ROOT, fake_app)
        assert len(errors) == 1
        assert "drifted" in errors[0]
        assert check_contract_main(["--repo-root", str(_REPO_ROOT), "--app", str(fake_app)]) == 1

        # Restore matching JSON but plant a detached EvidencePill without contract import.
        (fake_app / "config" / "evidence-contract.json").write_text(
            _CONTRACT_PATH.read_text(encoding="utf-8"), encoding="utf-8"
        )
        (fake_app / "src" / "components").mkdir(parents=True)
        (fake_app / "src" / "components" / "EvidencePill.tsx").write_text(
            "export const EVIDENCE_LABELS = {};\n", encoding="utf-8"
        )
        pill_errors = verify_evidence_contract(_REPO_ROOT, fake_app)
        assert len(pill_errors) == 1 and "evidence-contract.json" in pill_errors[0]
        (fake_app / "src" / "components" / "EvidencePill.tsx").write_text(
            "import contract from '../../config/evidence-contract.json';\n",
            encoding="utf-8",
        )
        assert verify_evidence_contract(_REPO_ROOT, fake_app) == []

    def test_evidence_class_for_claim_resolves_cultural_esoteric_and_scientific_stages(
        self,
    ) -> None:
        """Cultural, esoteric, investigational, and replicated stages resolve deterministically."""
        assert (
            evidence_class_for_claim(ClaimOrigin.CULTURAL_RECORD, ClaimEvidenceStage.CULTURAL)
            is EvidenceClass.CULTURAL_TRADITION
        )
        assert (
            evidence_class_for_claim(
                ClaimOrigin.CULTURAL_RECORD, ClaimEvidenceStage.CULTURAL, esoteric=True
            )
            is EvidenceClass.ESOTERIC_TRADITION
        )
        for investigational in (
            ClaimEvidenceStage.SPECULATIVE,
            ClaimEvidenceStage.EXPLORATORY,
            ClaimEvidenceStage.MEASURED,
            ClaimEvidenceStage.ANALYSED,
        ):
            assert (
                evidence_class_for_claim(ClaimOrigin.EVIDENCE_REVIEW, investigational)
                is EvidenceClass.CONTESTED_RESEARCH
            )
        assert (
            evidence_class_for_claim(ClaimOrigin.EVIDENCE_REVIEW, ClaimEvidenceStage.REPLICATED)
            is EvidenceClass.ESTABLISHED_SCIENCE
        )
        assert (
            evidence_class_for_claim(
                ClaimOrigin.EVIDENCE_REVIEW, ClaimEvidenceStage.PRODUCT_SUPPORTED
            )
            is EvidenceClass.ESTABLISHED_SCIENCE
        )

    def test_unmapped_evidence_stage_fails_closed(self) -> None:
        """An unmapped stage value raises ClaimPolicyViolation instead of inventing a tier."""
        with pytest.raises(ClaimPolicyViolation, match="unmapped claim evidence stage"):
            evidence_class_for_claim(
                ClaimOrigin.EVIDENCE_REVIEW,
                cast(ClaimEvidenceStage, "invented_stage"),
            )


class TestPresentationLensProfilePersistence:
    """Verify account-persisted presentation_lens validation, defaults, and real-app API routes."""

    def test_suite_defaults_updates_and_rejects_invalid_lens(self) -> None:
        """AccessibilityProfile defaults to contemplative, updates cleanly, and rejects junk."""
        default_profile = AccessibilityProfile(profile_id="p1", user_id="u1")
        assert default_profile.presentation_lens == PresentationLens.CONTEMPLATIVE.value

        suite = I18nAccessibilitySuite(db=None)
        assert suite.get_profile("u1") is None

        created = suite.set_profile("u1", {"presentation_lens": "instrumentation"})
        assert created.presentation_lens == "instrumentation"
        stored = suite.get_profile("u1")
        assert stored is not None
        assert stored["presentation_lens"] == "instrumentation"

        updated = suite.set_profile(
            "u1", {"presentation_lens": "contemplative", "high_contrast": True}
        )
        assert updated.presentation_lens == "contemplative"
        assert updated.high_contrast is True

        with pytest.raises(I18nValidationError, match="Invalid presentation_lens"):
            suite.set_profile("u1", {"presentation_lens": "mystic_mode"})

    def test_legacy_stored_profile_without_lens_defaults_to_contemplative(self) -> None:
        """A legacy persisted profile row missing presentation_lens backfills contemplative."""
        suite = I18nAccessibilitySuite(db=None)
        suite._store(
            "profile",
            "legacy-user",
            {
                "profile_id": "leg1",
                "user_id": "legacy-user",
                "screen_reader": False,
                "keyboard_nav": False,
                "high_contrast": True,
                "reduced_motion": False,
                "dyslexia_friendly": False,
                "color_blind_mode": "none",
                "contrast_mode": "normal",
                "font_scale": 1.0,
                "updated_at": "",
            },
            user_id="legacy-user",
        )
        loaded = suite.get_profile("legacy-user")
        assert loaded is not None
        assert loaded["presentation_lens"] == "contemplative"

    def test_i18n_profile_routes_roundtrip_and_refuse_invalid_lens_via_create_app(self) -> None:
        """Real create_app() with bearer token enforces auth and persists presentation_lens."""
        app = create_app()
        unauth = TestClient(app)
        assert unauth.get("/api/v1/i18n/profiles").status_code == 401

        client = TestClient(app)
        client.headers["Authorization"] = f"Bearer {create_token('lens-api-user', _AUTH_SECRET)}"

        r_set = client.post(
            "/api/v1/i18n/profiles",
            json={"settings": {"presentation_lens": "instrumentation"}},
        )
        assert r_set.status_code == 200
        assert r_set.json()["presentation_lens"] == "instrumentation"

        r_get = client.get("/api/v1/i18n/profiles")
        assert r_get.status_code == 200
        assert r_get.json()["presentation_lens"] == "instrumentation"

        r_bad = client.post(
            "/api/v1/i18n/profiles",
            json={"settings": {"presentation_lens": "unapproved_tier"}},
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["detail"] == "Invalid presentation_lens"

    def test_create_app_builds_generic_store_when_the_engine_was_bound_without_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A pre-bound empty engine still lets the profile route persist.

        Coverage shard 7 reaches this route after another test has installed the
        process engine without creating ``generic_store``. The old session factory
        reused that engine and the insert raised ``OperationalError``.
        """
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from fluctara.db import engine as engine_mod

        database = tmp_path / "prebound.db"
        url = sqlite_url_for_path(database)
        monkeypatch.setenv("FLUCTARA_DB_URL", url)
        saved_engine = engine_mod._engine
        saved_factory = engine_mod._SessionLocal
        saved_ready = set(engine_mod._schema_ready)
        bare = create_engine(url, connect_args={"check_same_thread": False})
        engine_mod._engine = bare
        engine_mod._SessionLocal = sessionmaker(bind=bare, autoflush=False, expire_on_commit=False)
        engine_mod._schema_ready.discard(bare)
        try:
            app = create_app()
            client = TestClient(app)
            client.headers["Authorization"] = (
                f"Bearer {create_token('prebound-user', _AUTH_SECRET)}"
            )
            response = client.post(
                "/api/v1/i18n/profiles",
                json={"settings": {"presentation_lens": "instrumentation"}},
            )
            assert response.status_code == 200
            assert response.json()["presentation_lens"] == "instrumentation"
        finally:
            bare.dispose()
            engine_mod._engine = saved_engine
            engine_mod._SessionLocal = saved_factory
            engine_mod._schema_ready.clear()
            engine_mod._schema_ready.update(saved_ready)

    def test_collected_engine_does_not_mark_the_next_empty_engine_ready(
        self, tmp_path: Path
    ) -> None:
        """A collected engine must not leave the next empty engine looking ready."""
        import gc

        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        from fluctara.db import engine as engine_mod

        saved_engine = engine_mod._engine
        saved_factory = engine_mod._SessionLocal
        saved_ready = set(engine_mod._schema_ready)
        first = create_engine(
            sqlite_url_for_path(tmp_path / "first.db"),
            connect_args={"check_same_thread": False},
        )
        engine_mod._schema_ready.add(first)
        assert first in engine_mod._schema_ready
        del first
        gc.collect()
        second = create_engine(
            sqlite_url_for_path(tmp_path / "second.db"),
            connect_args={"check_same_thread": False},
        )
        engine_mod._engine = second
        engine_mod._SessionLocal = sessionmaker(
            bind=second, autoflush=False, expire_on_commit=False
        )
        try:
            session = engine_mod.get_session()
            try:
                assert session.execute(text("SELECT COUNT(*) FROM generic_store")).scalar() == 0
            finally:
                session.close()
            assert all(not isinstance(item, int) for item in engine_mod._schema_ready)
        finally:
            second.dispose()
            engine_mod._engine = saved_engine
            engine_mod._SessionLocal = saved_factory
            engine_mod._schema_ready.clear()
            engine_mod._schema_ready.update(saved_ready)

    def test_concurrent_sessions_create_generic_store_once(self, tmp_path: Path) -> None:
        """Several threads can open the first session on an empty engine."""
        from threading import Thread

        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        from fluctara.db import engine as engine_mod

        saved_engine = engine_mod._engine
        saved_factory = engine_mod._SessionLocal
        saved_ready = set(engine_mod._schema_ready)
        bare = create_engine(
            sqlite_url_for_path(tmp_path / "threaded.db"),
            connect_args={"check_same_thread": False},
        )
        engine_mod._engine = bare
        engine_mod._SessionLocal = sessionmaker(bind=bare, autoflush=False, expire_on_commit=False)
        engine_mod._schema_ready.discard(bare)
        errors: list[BaseException] = []

        def _open() -> None:
            try:
                session = engine_mod.get_session()
                try:
                    session.execute(text("SELECT COUNT(*) FROM generic_store"))
                finally:
                    session.close()
            except BaseException as exc:
                errors.append(exc)

        threads = [Thread(target=_open) for _ in range(8)]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            assert errors == []
        finally:
            bare.dispose()
            engine_mod._engine = saved_engine
            engine_mod._SessionLocal = saved_factory
            engine_mod._schema_ready.clear()
            engine_mod._schema_ready.update(saved_ready)


class TestLiveClaimDisclosuresRoute:
    """Verify GET /api/v1/claims/disclosures consumes evidence_class_for_claim() at runtime."""

    def test_disclosures_route_projects_reviewed_stages_and_filters_by_source_and_graph(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Exercise evidence graphs, claim promotions, revocations, and live disclosures."""
        from datetime import UTC, datetime, timedelta

        from fluctara.api.v1.claims import reset_claim_lifecycle_store
        from fluctara.api.v1.evidence_graph import reset_evidence_graph_store
        from fluctara.claims.policy import disclosure_for_claim

        monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "evidence.db"))
        monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(tmp_path / "claims.db"))
        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "reviewer-1")
        reset_evidence_graph_store()
        reset_claim_lifecycle_store()

        app = create_app()
        assert TestClient(app).get("/api/v1/claims/disclosures").status_code == 401

        owner_headers = {"Authorization": f"Bearer {create_token('claim-owner', _AUTH_SECRET)}"}
        reviewer_headers = {"Authorization": f"Bearer {create_token('reviewer-1', _AUTH_SECRET)}"}
        client = TestClient(app)

        now = datetime.now(UTC)
        future = (now + timedelta(days=30)).isoformat().replace("+00:00", "Z")
        digest_a = "sha256:" + ("a" * 64)
        digest_b = "sha256:" + ("b" * 64)

        g_resp = client.post(
            "/api/v1/evidence-graphs",
            headers=owner_headers,
            json={
                "subject_id": "subject-1",
                "idempotency_key": "graph-disclosures-1",
                "purpose_id": "claim-review",
                "objects": [
                    {
                        "object_id": "cit-1",
                        "kind": "measure",
                        "version": "1",
                        "state": "present",
                        "digest": digest_a,
                        "recorded_at": now.isoformat().replace("+00:00", "Z"),
                        "metadata": {"doi": "10.1000/test"},
                    }
                ],
                "relations": [],
            },
        )
        assert g_resp.status_code == 201, g_resp.text
        graph_env = g_resp.json()
        graph_id = graph_env["graph"]["graph_id"]
        graph_rev = graph_env["graph"]["revision"]
        graph_sha = graph_env["revision_digest"]

        # 1. Submit cultural claim -> cultural_tradition
        c1 = client.post(
            "/api/v1/claims",
            headers=owner_headers,
            json={
                "idempotency_key": "k-cult-1",
                "statement": "Traditional meditative acoustic framing.",
                "origin": "cultural_record",
                "intended_use": "cultural_context",
                "stage": "cultural",
                "source": {
                    "source_id": "plan-solfeggio",
                    "source_version": "1.0",
                    "source_sha256": digest_a,
                },
                "evidence": [
                    {
                        "graph_id": graph_id,
                        "graph_revision": graph_rev,
                        "graph_sha256": graph_sha,
                    }
                ],
                "expires_at": future,
            },
        )
        assert c1.status_code == 201, c1.text

        # 2. Submit evidence-review claim (contested_research), then promote to replicated
        c2 = client.post(
            "/api/v1/claims",
            headers=owner_headers,
            json={
                "idempotency_key": "k-exp-1",
                "statement": "0.1 Hz paced breathing increases HRV amplitude.",
                "origin": "evidence_review",
                "intended_use": "evidence_statement",
                "stage": "speculative",
                "source": {
                    "source_id": "rsa_baroreflex",
                    "source_version": "1.0",
                    "source_sha256": digest_b,
                },
                "evidence": [
                    {
                        "graph_id": graph_id,
                        "graph_revision": graph_rev,
                        "graph_sha256": graph_sha,
                    }
                ],
                "expires_at": future,
            },
        )
        assert c2.status_code == 201, c2.text
        c2_id = c2.json()["claim_id"]

        d_initial = client.get(
            "/api/v1/claims/disclosures",
            headers=owner_headers,
            params={"source_id": "rsa_baroreflex"},
        )
        assert d_initial.status_code == 200
        assert d_initial.json()["schema"] == "fluctara.claim-disclosures.v1"
        assert len(d_initial.json()["items"]) == 1
        assert d_initial.json()["items"][0]["evidence_class"] == "contested_research"
        assert d_initial.json()["items"][0]["revision"] == 1
        assert d_initial.json()["items"][0]["active_for_disclosure"] is True

        # Promote through exploratory -> measured -> analysed -> replicated via fresh graphs
        rev = 1
        latest_graph_id = graph_id
        for idx, stage in enumerate(("exploratory", "measured", "analysed", "replicated"), start=1):
            step_g = client.post(
                "/api/v1/evidence-graphs",
                headers=owner_headers,
                json={
                    "subject_id": "subject-1",
                    "idempotency_key": f"graph-promo-{idx}-{stage}",
                    "purpose_id": "claim-review",
                    "objects": [
                        {
                            "object_id": f"measure-{idx}",
                            "kind": "measure",
                            "version": "1",
                            "state": "present",
                            "digest": digest_b,
                            "recorded_at": now.isoformat().replace("+00:00", "Z"),
                            "metadata": {"stage": stage},
                        },
                        {
                            "object_id": c2_id,
                            "kind": "claim_state",
                            "version": "1",
                            "state": "present",
                            "digest": digest_b,
                            "recorded_at": now.isoformat().replace("+00:00", "Z"),
                            "metadata": {},
                        },
                    ],
                    "relations": [
                        {
                            "relation_id": f"rel-{idx}-{stage}",
                            "source_object_id": f"measure-{idx}",
                            "target_object_id": c2_id,
                            "relation_type": "supports_claim",
                        }
                    ],
                },
            )
            assert step_g.status_code == 201, step_g.text
            step_env = step_g.json()
            latest_graph_id = step_env["graph"]["graph_id"]
            prom = client.post(
                f"/api/v1/claims/{c2_id}/promotions",
                headers=reviewer_headers,
                json={
                    "expected_revision": rev,
                    "target_stage": stage,
                    "evidence": [
                        {
                            "graph_id": latest_graph_id,
                            "graph_revision": step_env["graph"]["revision"],
                            "graph_sha256": step_env["revision_digest"],
                        }
                    ],
                    "reason": f"Reviewed promotion to {stage}",
                    "expires_at": future,
                    "reviewer_kind": "accountable_human",
                },
            )
            assert prom.status_code == 201, prom.text
            rev = prom.json()["revision"]

        d_promoted = client.get(
            "/api/v1/claims/disclosures",
            headers=owner_headers,
            params={"source_id": "rsa_baroreflex"},
        )
        assert d_promoted.status_code == 200
        item = d_promoted.json()["items"][0]
        assert item["evidence_class"] == "established_science"
        assert item["evidence_label"] == "Established science"
        assert item["revision"] == rev
        assert item["active_for_disclosure"] is True

        # Graph filters match each claim by its current head evidence graph
        d_graph_c1 = client.get(
            "/api/v1/claims/disclosures",
            headers=owner_headers,
            params={"evidence_graph_id": graph_id},
        )
        assert d_graph_c1.status_code == 200
        assert [x["evidence_class"] for x in d_graph_c1.json()["items"]] == ["cultural_tradition"]
        d_graph_c2 = client.get(
            "/api/v1/claims/disclosures",
            headers=owner_headers,
            params={"evidence_graph_id": latest_graph_id},
        )
        assert d_graph_c2.status_code == 200
        assert [x["evidence_class"] for x in d_graph_c2.json()["items"]] == ["established_science"]

        # Revoking c1 marks active_for_disclosure=False
        c1_id = c1.json()["claim_id"]
        rev_resp = client.post(
            f"/api/v1/claims/{c1_id}/revocations",
            headers=owner_headers,
            json={"expected_revision": 1, "reason": "Withdrawn by owner"},
        )
        assert rev_resp.status_code == 201, rev_resp.text
        d_after = client.get(
            "/api/v1/claims/disclosures",
            headers=owner_headers,
            params={"source_id": "plan-solfeggio"},
        )
        assert d_after.status_code == 200
        assert d_after.json()["items"][0]["active_for_disclosure"] is False

        # Direct disclosure_for_claim helper confirms expiry flag
        from fluctara.claims.contracts import ClaimLifecycleRevision

        parsed = ClaimLifecycleRevision.model_validate(c2.json())
        expired_disc = disclosure_for_claim(parsed, now=now + timedelta(days=90))
        assert expired_disc.expired is True
        assert expired_disc.active_for_disclosure is False

        reset_evidence_graph_store()
        reset_claim_lifecycle_store()


def test_disclosures_check_live_evidence_integrity_and_filter_before_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Withdrawn evidence revokes disclosure; tampering returns 503; filters precede limit."""
    import sqlite3
    from datetime import UTC, datetime, timedelta

    from fluctara.api.v1 import claims as claims_api
    from fluctara.api.v1 import evidence_graph as evidence_api

    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", str(_AUTH_SECRET))
    monkeypatch.setenv("FLUCTARA_CLAIM_LIFECYCLE_DB_PATH", str(tmp_path / "claims_v4.db"))
    monkeypatch.setenv("FLUCTARA_EVIDENCE_GRAPH_DB_PATH", str(tmp_path / "evidence_v4.db"))
    monkeypatch.setenv("FLUCTARA_CLAIM_INTEGRITY_KEY", "claim-mac-key-0123456789abcdef")
    monkeypatch.setenv("FLUCTARA_EVIDENCE_INTEGRITY_KEY", "evidence-mac-key-0123456789abcdef")
    claims_api.reset_claim_lifecycle_store()
    evidence_api.reset_evidence_graph_store()

    try:
        app = create_app()
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {create_token('claims-v4-owner', _AUTH_SECRET)}"}
        now = datetime.now(UTC)
        now_iso = now.isoformat().replace("+00:00", "Z")
        future = (now + timedelta(days=30)).isoformat().replace("+00:00", "Z")
        digest_a = "sha256:" + ("a" * 64)
        digest_b = "sha256:" + ("b" * 64)
        digest_c = "sha256:" + ("c" * 64)

        # 1. Create an evidence graph (rev 1) with one PRESENT object.
        g_resp = client.post(
            "/api/v1/evidence-graphs",
            headers=headers,
            json={
                "subject_id": "subject-v4",
                "idempotency_key": "ev-g1-create",
                "purpose_id": "claim-review",
                "objects": [
                    {
                        "object_id": "cit-1",
                        "kind": "measure",
                        "version": "1",
                        "state": "present",
                        "digest": digest_a,
                        "recorded_at": now_iso,
                        "metadata": {"doi": "10.1000/v4"},
                    }
                ],
                "relations": [],
            },
        )
        assert g_resp.status_code == 201, g_resp.text
        g_rev1 = g_resp.json()
        graph_id = g_rev1["graph"]["graph_id"]
        ev_ref = {
            "graph_id": graph_id,
            "graph_revision": g_rev1["graph"]["revision"],
            "graph_sha256": g_rev1["revision_digest"],
        }

        # 2. Submit target claim bound to source_id="server_macro" and rev 1 of the graph.
        c_target = client.post(
            "/api/v1/claims",
            headers=headers,
            json={
                "idempotency_key": "cl-target-1",
                "statement": "Server macro traditional reference",
                "origin": "cultural_record",
                "intended_use": "cultural_context",
                "stage": "cultural",
                "source": {
                    "source_id": "server_macro",
                    "source_version": "1.0.0",
                    "source_sha256": digest_b,
                },
                "evidence": [ev_ref],
                "expires_at": future,
            },
        )
        assert c_target.status_code == 201, c_target.text
        target_id = c_target.json()["claim_id"]

        # 3. Submit 105 newer unrelated claims bound to the valid graph revision.
        for idx in range(105):
            r = client.post(
                "/api/v1/claims",
                headers=headers,
                json={
                    "idempotency_key": f"cl-noise-{idx}",
                    "statement": f"Unrelated claim {idx}",
                    "origin": "cultural_record",
                    "intended_use": "cultural_context",
                    "stage": "cultural",
                    "source": {
                        "source_id": f"unrelated.{idx}",
                        "source_version": "1.0.0",
                        "source_sha256": digest_c,
                    },
                    "evidence": [ev_ref],
                    "expires_at": future,
                },
            )
            assert r.status_code == 201, r.text

        # P2 check A: Unfiltered limit=100 reports truncated=True.
        unfiltered = client.get("/api/v1/claims/disclosures?limit=100", headers=headers)
        assert unfiltered.status_code == 200
        assert len(unfiltered.json()["items"]) == 100
        assert unfiltered.json()["truncated"] is True

        # P2 check B: Filtered source_id/source_ids with limit=100 still finds the old claim.
        for qs in (
            "limit=100&source_id=server_macro",
            "limit=100&source_ids=server_macro&source_ids=closedloop:server_macro",
        ):
            filtered = client.get(f"/api/v1/claims/disclosures?{qs}", headers=headers)
            assert filtered.status_code == 200, filtered.text
            body = filtered.json()
            assert body["truncated"] is False
            assert len(body["items"]) == 1
            assert body["items"][0]["claim_id"] == target_id
            assert body["items"][0]["active_for_disclosure"] is True

        # P1 check A: Advance graph to rev 2 withdrawing object -> disclosure flips inactive.
        corr = client.post(
            f"/api/v1/evidence-graphs/{graph_id}/revisions",
            headers=headers,
            json={
                "expected_revision": 1,
                "correction_reason": "Citation withdrawn",
                "objects": [
                    {
                        "object_id": "cit-1",
                        "kind": "measure",
                        "version": "1",
                        "state": "withdrawn",
                        "digest": digest_a,
                        "recorded_at": now_iso,
                        "metadata": {"doi": "10.1000/v4"},
                    }
                ],
                "relations": [],
            },
        )
        assert corr.status_code == 201, corr.text

        after_withdraw = client.get(
            "/api/v1/claims/disclosures?limit=100&source_id=server_macro",
            headers=headers,
        )
        assert after_withdraw.status_code == 200, after_withdraw.text
        item_after = after_withdraw.json()["items"][0]
        assert item_after["claim_id"] == target_id
        assert item_after["disposition"] == "active"
        assert item_after["active_for_disclosure"] is False

        # P1 check B: Tampered evidence DB integrity fails closed with HTTP 503.
        with closing(sqlite3.connect(tmp_path / "evidence_v4.db")) as econn, econn:
            econn.execute("UPDATE evidence_graph_revisions SET revision_mac = 'tampered'")
            econn.commit()
        tampered = client.get(
            "/api/v1/claims/disclosures?limit=100&source_id=server_macro",
            headers=headers,
        )
        assert tampered.status_code == 503
    finally:
        claims_api.reset_claim_lifecycle_store()
        evidence_api.reset_evidence_graph_store()
