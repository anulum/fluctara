# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure qualification evidence lifetime
"""Exercise evidence deadlines through authenticated routes and a private SQLite file."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.orm import Session

from fluctara.api.v1 import measure_qualification
from fluctara.db.deps import get_db
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.qualification.measure_pipeline import MeasureQualificationPipeline
from tests.qualification_support import current_claim_request

API = "/api/v1/measure-qualifications"
DAY = timedelta(days=1)
FIXTURES = Path("tests/fixtures")


@dataclass
class Measure:
    """An operator's HTTP session and the decision instant of this measurement."""

    client: TestClient
    url: str
    now: datetime
    examples: dict[str, Any]
    revision: int

    def observe(self, key: str = "verification_positive", **fields: object) -> dict[str, Any]:
        """Give each example a past observation and no deadline unless explicitly supplied."""
        return {
            **self.examples[key],
            "observed_at": (self.now - DAY).isoformat(),
            "expires_at": None,
            **fields,
        }

    def reviews_for(self, stage: str) -> list[dict[str, Any]]:
        """Use the published review roles and two independent test reviewers for stage three."""
        if stage != "clinical_validation":
            return [self.examples[f"{stage.split('_')[0]}_review"]]
        return [
            self.examples["verification_review"]
            | {
                "stage": stage,
                "review_id": f"review.{role}",
                "reviewer_id": f"reviewer.{role}",
                "role": role,
            }
            for role in ("clinical", "statistical")
        ]

    def start(self, *observations: dict[str, Any], stage: str = "verification") -> None:
        """Retain the evidence with its review and open the requested stage."""
        for endpoint, body in (
            ("evidence", {"evidence": observations, "reviews": self.reviews_for(stage)}),
            ("transitions", {"stage": stage, "target_state": "in_progress"}),
        ):
            result = self.client.post(
                f"{self.url}/{endpoint}", json={"expected_revision": self.revision, **body}
            )
            assert result.status_code == 200, result.text
            self.revision = result.json()["revision"]

    def activate(
        self,
        *citations: dict[str, Any],
        expires: datetime | None = None,
        limitations: tuple[str, ...] = (),
    ) -> Response:
        """Cite only the named observations, independently of the retained history."""
        stage = citations[0]["stage"]
        result = self.client.post(
            f"{self.url}/transitions",
            json={
                "expected_revision": self.revision,
                "stage": stage,
                "target_state": "limited" if limitations else "passed",
                "limitations": limitations,
                "evidence_ids": sorted(item["evidence_id"] for item in citations),
                "review_ids": [review["review_id"] for review in self.reviews_for(stage)],
                "expires_at": (expires or self.now + 2 * DAY).isoformat(),
            },
        )
        if result.status_code == 200:
            self.revision = result.json()["revision"]
        return result


@pytest.fixture
def operator() -> Iterator[None]:
    """Grant the authenticated test account the operator role only for this case."""
    original = os.environ.get(OPERATOR_ENV)
    os.environ[OPERATOR_ENV] = "test_user"
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(OPERATOR_ENV)
        else:
            os.environ[OPERATOR_ENV] = original


@pytest.fixture
def measure(app: FastAPI, client: TestClient) -> Iterator[Measure]:
    """Select the real pipeline's clock without changing the host, token or database time."""
    claims = json.loads((FIXTURES / "qualification_claim_v1_examples.json").read_text())
    base = client.post(
        "/api/v1/qualification/claims", json=current_claim_request(claims["create_request"])
    )
    assert base.status_code == 201, base.text
    examples = json.loads((FIXTURES / "measure_qualification_v1_examples.json").read_text())
    created = client.post(
        API,
        json={
            **examples["create_request"],
            "base_claim_version": base.json()["version"],
            "base_claim_sha256": base.json()["claim_sha256"],
        },
    )
    assert created.status_code == 201, created.text
    url = f"{API}/{created.json()['measure_qualification_id']}"
    session = Measure(client, url, datetime.now(UTC), examples, created.json()["revision"])

    def pipeline(db: Session = Depends(get_db)) -> MeasureQualificationPipeline:
        """Keep request-scoped persistence and supply the test's decision instant."""
        return MeasureQualificationPipeline(db, now=lambda: session.now)

    assert measure_qualification._pipeline not in app.dependency_overrides
    app.dependency_overrides[measure_qualification._pipeline] = pipeline
    try:
        yield session
    finally:
        del app.dependency_overrides[measure_qualification._pipeline]


pytestmark = pytest.mark.usefixtures("orm_tenant_storage", "operator")


@pytest.mark.parametrize("elapsed", [timedelta(0), timedelta(microseconds=1)])
@pytest.mark.parametrize("limited", [False, True])
def test_activation_requires_current_cited_evidence(
    measure: Measure, elapsed: timedelta, limited: bool
) -> None:
    """A current uncited alternative cannot rescue a citation at or after its deadline."""
    old = measure.observe(expires_at=(measure.now - elapsed).isoformat())
    current = measure.observe(evidence_id="current")
    measure.start(old, current)
    before = measure.client.get(measure.url).json()
    refused = measure.activate(old, limitations=("One setup",) if limited else ())
    assert refused.status_code == 422
    assert "positive evidence" in refused.json()["detail"]
    assert measure.client.get(measure.url).json() == before
    assert measure.activate(old, current).status_code == 200


def test_metrics_must_be_covered_by_current_evidence(measure: Measure) -> None:
    """Do not combine live accuracy with expired precision."""
    metrics = measure.observe()["metrics"]
    accuracy = measure.observe(metrics=metrics[:1])
    precision = measure.observe(
        evidence_id="old.precision", metrics=metrics[1:], expires_at=measure.now.isoformat()
    )
    measure.start(accuracy, precision)
    response = measure.activate(accuracy, precision)
    assert response.status_code == 422
    assert response.json()["detail"] == "active stage lacks required metric: precision"


def test_correction_must_outlive_the_decision_even_if_the_harm_expired(measure: Measure) -> None:
    """Retain a negative result after its date and require a live matching correction."""
    harm = measure.observe(
        "verification_negative",
        observed_at=(measure.now - 3 * DAY).isoformat(),
        expires_at=(measure.now - 2 * DAY).isoformat(),
    )
    correction = measure.observe(
        evidence_id="correction",
        expires_at=measure.now.isoformat(),
        resolves_evidence_ids=[harm["evidence_id"]],
    )
    current = measure.observe()
    measure.start(harm, correction, current)
    response = measure.activate(current)
    assert response.status_code == 422
    assert "unresolved negative" in response.json()["detail"]


@pytest.mark.parametrize("via_list", [False, True])
@pytest.mark.parametrize("correction", [False, True])
def test_lost_support_suspends_dependent_stages_once(
    measure: Measure, via_list: bool, correction: bool
) -> None:
    """At the boundary, a missing metric or a lapsed remedy changes one linked revision."""
    deadline = measure.now + DAY
    positive = measure.observe()
    if correction:
        harm = measure.observe(
            "verification_negative",
            result="inconclusive",
            observed_at=(measure.now - 2 * DAY).isoformat(),
            expires_at=measure.now.isoformat(),
        )
        remedy = measure.observe(
            evidence_id="remedy",
            expires_at=deadline.isoformat(),
            resolves_evidence_ids=[harm["evidence_id"]],
        )
        measure.start(harm, remedy, positive)
        activated = measure.activate(positive)
    else:
        accuracy, precision = positive["metrics"]
        stable = measure.observe(metrics=[accuracy])
        temporary = measure.observe(
            evidence_id="temporary", metrics=[precision], expires_at=deadline.isoformat()
        )
        measure.start(stable, temporary, positive | {"evidence_id": "uncited"})
        activated = measure.activate(stable, temporary)
    assert activated.status_code == 200, activated.text
    analytical = measure.observe("analytical_positive")
    measure.start(analytical, stage="analytical_validation")
    passed = measure.activate(analytical, limitations=("Test setup",))
    assert passed.status_code == 200, passed.text
    measure.now = deadline - timedelta(microseconds=1)
    assert measure.client.get(measure.url).json() == passed.json()
    measure.now = deadline
    history = f"{measure.url}/history"
    assert measure.client.get(history).json()[-1] == passed.json()
    if via_list:
        [changed] = measure.client.get(API).json()
    else:
        changed = measure.client.get(measure.url).json()
    assert [stage["state"] for stage in changed["stages"]] == [
        "suspended",
        "suspended",
        "not_evaluated",
    ]
    assert changed["revision"] == measure.revision + 1
    assert changed["previous_revision_sha256"] == passed.json()["revision_sha256"]
    assert changed["operator_id"] == "system.expiry"
    assert changed["evidence"] == passed.json()["evidence"]
    assert changed["reviews"] == passed.json()["reviews"]
    for previous, stage in zip(passed.json()["stages"][:2], changed["stages"][:2], strict=True):
        assert stage["expires_at"] is None
        assert stage["evidence_ids"] == previous["evidence_ids"]
        assert stage["review_ids"] == previous["review_ids"]
    assert changed["stages"][0]["limitations"]
    assert "Test setup" in changed["stages"][1]["limitations"]
    assert "Upstream stage is not current" in changed["stages"][1]["limitations"]
    assert measure.client.get(measure.url).json() == changed
    assert measure.client.get(API).json() == [changed]
    assert measure.client.get(history).json()[-2:] == [passed.json(), changed]
    assert measure.client.get(f"{measure.url}/integrity").json() == {"valid": True}


def test_stage_deadline_has_priority_over_an_upstream_suspension(measure: Measure) -> None:
    """An independently due dependent stage still expires in the same revision."""
    deadline = measure.now + DAY
    positive = measure.observe(expires_at=deadline.isoformat())
    measure.start(positive)
    assert measure.activate(positive).status_code == 200
    analytical = measure.observe("analytical_positive", expires_at=deadline.isoformat())
    measure.start(analytical, stage="analytical_validation")
    assert measure.activate(analytical, expires=deadline).status_code == 200
    measure.now = deadline
    current = measure.client.get(measure.url).json()
    assert [stage["state"] for stage in current["stages"][:2]] == ["suspended", "expired"]
    assert current["revision"] == measure.revision + 1


def test_stale_write_cannot_renew_a_suspended_stage(measure: Measure) -> None:
    """Apply an evidence deadline before checking the expected revision of a write."""
    deadline = measure.now + DAY
    positive = measure.observe(expires_at=deadline.isoformat())
    measure.start(positive)
    assert measure.activate(positive).status_code == 200
    measure.now = deadline
    response = measure.activate(positive, limitations=("New scope",))
    assert response.status_code == 409
    assert measure.client.get(measure.url).json()["stages"][0]["state"] == "suspended"


def test_current_citations_survive_expiry_of_redundant_evidence(measure: Measure) -> None:
    """Keep the initial revision while every metric still has current support."""
    first = measure.observe(expires_at=(measure.now + DAY).isoformat())
    second = measure.observe(evidence_id="always")
    measure.start(first, second)
    response = measure.activate(first, second)
    assert response.status_code == 200
    measure.now += DAY
    assert measure.client.get(measure.url).json() == response.json()


def test_one_failed_criterion_cannot_be_hidden_by_a_later_metric(measure: Measure) -> None:
    """Every current criterion must pass even if another citation repeats its kind."""
    passing = measure.observe(evidence_id="z.pass")
    accuracy = passing["metrics"][0] | {"acceptance_minimum": 0.999}
    failing = measure.observe(evidence_id="a.fail", metrics=[accuracy])
    measure.start(failing, passing)
    response = measure.activate(failing, passing)
    assert response.status_code == 422
    assert response.json()["detail"] == "metric does not meet acceptance: accuracy"


def test_suspension_preserves_a_full_set_of_limitations(measure: Measure) -> None:
    """Do not exceed the contract's limit or drop operator notes on suspension."""
    deadline = measure.now + DAY
    positive = measure.observe(expires_at=deadline.isoformat())
    measure.start(positive)
    notes = tuple(f"Scope {index}" for index in range(64))
    assert measure.activate(positive, limitations=notes).status_code == 200
    measure.now = deadline
    changed = measure.client.get(measure.url).json()
    assert changed["stages"][0]["state"] == "suspended"
    assert changed["stages"][0]["limitations"] == list(notes)


def test_append_rechecks_the_whole_chain_before_accepting_evidence(measure: Measure) -> None:
    """Persist all three suspensions together before refusing a stale append."""
    deadline = measure.now + DAY
    first = measure.observe(expires_at=deadline.isoformat())
    second = measure.observe("analytical_positive")
    third = measure.observe(
        evidence_id="study.synthetic",
        stage="clinical_validation",
        study_registration_ref="registry:study:synthetic",
        ethics_or_regulatory_ref="registry:ethics:synthetic",
        metrics=[
            {
                "kind": kind,
                "estimate": 0.9,
                "unit": "fraction",
                "acceptance_minimum": 0.8,
                "method": "Synthetic contract check",
            }
            for kind in ("construct_validity", "responsiveness")
        ],
    )
    for observation in (first, second, third):
        measure.start(observation, stage=observation["stage"])
        result = measure.activate(observation)
        assert result.status_code == 200, result.text
    before = measure.client.get(measure.url).json()
    assert [item["state"] for item in before["stages"]] == ["passed"] * 3
    measure.now = deadline
    response = measure.client.post(
        f"{measure.url}/evidence",
        json={
            "expected_revision": measure.revision,
            "evidence": [measure.observe(evidence_id="late")],
        },
    )
    assert response.status_code == 409
    suspended = measure.client.get(measure.url).json()
    assert [item["state"] for item in suspended["stages"]] == ["suspended"] * 3
    assert suspended["revision"] == before["revision"] + 1
    assert suspended["evidence"] == before["evidence"]
    assert measure.client.get(f"{measure.url}/integrity").json() == {"valid": True}
