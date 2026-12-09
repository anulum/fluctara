# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable actual evidence findings runtime
"""Serve real finding, graph, SQL and cookie-auth routes for browser qualification."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from copy import deepcopy
from pathlib import Path

from fluctara.db.engine import sqlite_url_for_path


def main() -> None:
    """Seed explicitly synthetic evidence in three isolated actual owner accounts.

    Routes, source verification, relational persistence, integrity, reports,
    authentication and CSRF are the production implementations. Generated
    disposable session values are written only to the supplied ignored 0600
    state file; provider credentials are removed and no secrets are printed.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.e2e.disposable_runtime import disposable_runtime

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8817)
    args = parser.parse_args()
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with disposable_runtime(args.state, prefix="findings-real-") as (temp, state):
        secret = secrets.token_urlsafe(48)
        os.environ.update(
            {
                "FLUCTARA_AUTH_SECRET": secret,
                "FLUCTARA_PRODUCTION": "false",
                "FLUCTARA_AUTH_DB_PATH": str(temp / "auth.db"),
                "FLUCTARA_RIGHTS_DB_PATH": str(temp / "rights.db"),
                "FLUCTARA_BILLING_DB_PATH": str(temp / "billing.db"),
                "FLUCTARA_EVIDENCE_GRAPH_DB_PATH": str(temp / "graphs.db"),
                "FLUCTARA_DB_PATH": str(temp / "runtime.db"),
                "FLUCTARA_DB_URL": sqlite_url_for_path(temp / "runtime.db"),
                "FLUCTARA_PRIVACY_HMAC_KEY": secrets.token_urlsafe(48),
                "FLUCTARA_PHI_ENCRYPTION_KEY": secrets.token_urlsafe(48),
                "FLUCTARA_CORS_ORIGINS": "http://127.0.0.1:3117",
            }
        )
        for provider_key in ("POLAR_ACCESS_TOKEN", "STRIPE_SECRET_KEY"):
            os.environ.pop(provider_key, None)

        import uvicorn

        from fluctara.api.v1.evidence_graph import get_evidence_graph_store
        from fluctara.contracts.evidence_findings import EvidenceFindingCreate
        from fluctara.contracts.evidence_graph import EvidenceGraphRevision
        from fluctara.db.engine import get_session
        from fluctara.evidence_findings.service import EvidenceFindingService
        from fluctara.evidence_findings.store import EvidenceFindingStore
        from fluctara.platform.auth import create_token
        from fluctara.platform.user_store_provider import get_user_store
        from fluctara.server import create_app

        fixtures = Path(__file__).resolve().parents[2] / "tests/fixtures"
        graph_template = EvidenceGraphRevision.model_validate(
            json.loads((fixtures / "evidence_graph_v1_examples.json").read_text())["graph"]
        )
        finding_template = json.loads(
            (fixtures / "evidence_findings_v1_examples.json").read_text()
        )["null_result"]
        graphs = get_evidence_graph_store()
        sessions = []
        for name in ("alice", "bob", "cara"):
            user = get_user_store().create_user(
                f"findings-{name}@fluctara.test", f"Findings {name}", secrets.token_urlsafe(32)
            )
            db = get_session()
            try:
                service = EvidenceFindingService(
                    EvidenceFindingStore(db), graphs, minimum_distinct_subjects=5
                )
                if name != "bob":
                    for index in range(1 if name == "alice" else 10):
                        graph = graphs.create_graph(
                            user.id,
                            f"synthetic-{name}-subject-{index}",
                            f"synthetic-{name}-graph-{index}",
                            "synthetic_browser_qualification",
                            graph_template.objects,
                            graph_template.relations,
                        )
                        request = deepcopy(finding_template)
                        request.update(
                            finding_id=f"finding.{name}.{index}",
                            idempotency_key=f"synthetic-{name}-finding-{index}",
                            subject_ref=graph["graph"]["subject_ref"],
                            source={
                                "object_id": "adverse_event-1",
                                "version": "v1",
                                "source_type": "evidence_graph_object",
                                "sha256": f"sha256:{'a' * 64}",
                            },
                            evidence_graph={
                                "graph_id": graph["graph"]["graph_id"],
                                "revision": 1,
                                "sha256": graph["revision_digest"],
                            },
                        )
                        if index >= 5:
                            request["kind"] = (
                                "safety_signal",
                                "non_adherence",
                                "protocol_deviation",
                                "contradictory_replication",
                                "device_artifact",
                            )[index - 5]
                            request["observation"]["direction"] = "not_assessed"
                        if index == 5:
                            request["concern_level"] = "urgent_review"
                        if index == 6:
                            request["observation"]["adherence"] = "non_adherent"
                        if index == 8:
                            request["contradicts_finding_id"] = "finding.cara.0"
                        service.create(
                            user.id, user.id, EvidenceFindingCreate.model_validate(request)
                        )
            finally:
                db.close()
            sessions.append(
                {
                    "token": create_token(user.id, secret),
                    "csrf": secrets.token_urlsafe(32),
                    "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
                }
            )
        json.dump(sessions, state)
        state.flush()
        uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
