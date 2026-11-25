# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence store rights test support
"""Create one account's delivery receipt, evidence graph and claim through their routes."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from fastapi.testclient import TestClient

RECEIPTS = cast(
    dict[str, Any],
    json.loads(
        (Path(__file__).resolve().parent / "fixtures/delivery_receipt_v1_examples.json").read_text(
            "utf-8"
        )
    ),
)
DIGEST = f"sha256:{'a' * 64}"


def seed_evidence(client: TestClient, tag: str) -> dict[str, str]:
    """One receipt with one event, one graph and one claim on it, all through the routes."""
    receipt = client.post(
        "/api/v1/delivery/receipts",
        json={
            "idempotency_key": f"receipt-{tag}",
            "ir_id": RECEIPTS["ir_id"],
            "ir_digest": RECEIPTS["ir_digest"],
            "expected_channel_ids": RECEIPTS["expected_channel_ids"],
        },
    )
    assert receipt.status_code == 201, receipt.text
    receipt_id = receipt.json()["receipt_id"]
    event = client.post(
        f"/api/v1/delivery/receipts/{receipt_id}/events", json=RECEIPTS["events"][0]
    )
    assert event.status_code == 200, event.text
    now = datetime.now(UTC)
    graph = client.post(
        "/api/v1/evidence-graphs",
        json={
            "subject_id": f"subject-{tag}",
            "idempotency_key": f"graph-{tag}",
            "purpose_id": "claim-review",
            "objects": [
                {
                    "object_id": f"source-{tag}",
                    "kind": "measure",
                    "version": "1",
                    "state": "present",
                    "digest": DIGEST,
                    "recorded_at": now.isoformat(),
                    "metadata": {},
                }
            ],
            "relations": [],
        },
    )
    assert graph.status_code == 201, graph.text
    envelope = graph.json()
    evidence = {
        "graph_id": envelope["graph"]["graph_id"],
        "graph_revision": envelope["graph"]["revision"],
        "graph_sha256": envelope["revision_digest"],
    }
    claim = client.post(
        "/api/v1/claims",
        json={
            "idempotency_key": f"claim-{tag}",
            "statement": "A bounded non-clinical product statement.",
            "origin": "evidence_review",
            "intended_use": "product_claim",
            "stage": "speculative",
            "source": {
                "source_id": f"research-{tag}",
                "source_version": "1",
                "source_sha256": DIGEST,
            },
            "evidence": [evidence],
            "expires_at": (now + timedelta(days=365)).isoformat(),
        },
    )
    assert claim.status_code == 201, claim.text
    return {
        "receipt_id": receipt_id,
        "graph_id": str(evidence["graph_id"]),
        "claim_id": claim.json()["claim_id"],
    }
