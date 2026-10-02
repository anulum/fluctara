# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research API registration records
"""Classified research and clinic registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

RESEARCH_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.researchexport",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify caller-owned consent, pseudonymisation, export formats and "
            "audit history with the research/privacy workflow. Export and "
            "deidentification guarantees need complete data and rights-path "
            "acceptance before app exposure."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalprotocolscompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Keep accounted queued audio and the protocol/GENUS records in one "
            "canonical generator workflow. Clinical eligibility, efficacy and "
            "physical stimulation remain subject to their own reviewed "
            "positioning and qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalexpansioncompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the nine accounted audio generators with the audio "
            "catalogue and reproducible export workflow. Named "
            "condition/substance recipes do not establish treatment efficacy "
            "or eligibility; retain clinical/safety qualification gates."
        ),
    ),
    _R(
        "fluctara.api.v1.datacompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge research consent, outcomes, export and deletion with the "
            "actual privacy rights and research stores. A deletion/consent "
            "response requires durable rights-path readback rather than a "
            "parallel compatibility-only acknowledgement."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalcorecompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify study/consent/export records with research and the privacy "
            "purpose registry. Range checks and checklist reference data "
            "remain distinct from clinical validation and regulatory "
            "compliance."
        ),
    ),
    _R(
        "fluctara.api.v1.researchcorecompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Merge studies, participants, templates and declared t-test/ANOVA "
            "arithmetic with /api/v1/research. Preserve actual numbers and "
            "provenance; IRB approval and publication require their real "
            "external records."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalcertcompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge regulatory reference, trial records and submissions with "
            "/api/v1/clinicalcert. Keep unknown medical-device qualification, "
            "absent clearance/CE status and unlicensed fee descriptors "
            "explicit; a checklist is not certification."
        ),
    ),
    _R(
        "fluctara.api.v1.researchcompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring study/collaborator/institution/IRB/data/publication "
            "operations into one account-owned /api/v1/research workspace. "
            "Complete real collaboration, persistence, statistical provenance "
            "and export acceptance before app qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalcompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify owned studies, assessment/outcome/adverse-event records and "
            "declared statistical calculators with the research workflow. "
            "Questionnaire licences and clinical/participant/regulatory "
            "qualification remain separate gates."
        ),
    ),
    _R(
        "fluctara.api.v1.scipcompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge patient imports, provenance, reported sessions/outcomes "
            "and labelled aggregate deltas with the research workflow. Actual "
            "FHIR/document/genomic parsers and consented data precede "
            "imported-data or clinical-effect claims."
        ),
    ),
    _R(
        "fluctara.api.v1.federatedcompat",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge participant/experiment/round/privacy records with "
            "/api/v1/federated in the research workspace. Verify actual update "
            "aggregation, enforced privacy accounting and consented data "
            "before federation or privacy guarantees."
        ),
    ),
    _R(
        "fluctara.api.v1.clinical",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring recorded outcomes and FHIR observations into the "
            "research/account evidence workflow. Preserve source, units and "
            "actual outcomes; exported observations do not establish "
            "interoperability or clinical efficacy without qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.datacollection",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify recorded research consent/outcomes/reports and "
            "export/deletion with the privacy rights registry and research "
            "workspace. Complete actual purpose/revocation/erasure readback; a "
            "local record is not consent for an unrelated use."
        ),
    ),
    _R(
        "fluctara.api.v1.federated",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring owned federation participants/experiments/rounds and actual "
            "FedAvg/DP operations into Research. Complete consented data, "
            "enforced budget/withdrawal lifecycle and multi-participant run "
            "evidence; a registered round alone is not trained deployment."
        ),
    ),
    _R(
        "fluctara.api.v1.research",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted "
            "institutions/researchers/studies/participants/data/export/publicat"
            "ions into a single Research workspace. Finish consent/IRB and "
            "source-labelled statistical workflows; stored paperwork is not "
            "external approval or published evidence."
        ),
    ),
    _R(
        "fluctara.api.v1.researchcollab",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted sharing agreements/access "
            "requests/comments/versions/sites into the Research collaboration "
            "workspace. Complete actual sharing consent, revocation and "
            "recipient delivery; a sharing agreement row is not external data "
            "delivery."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalcert",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted submission/trial/adverse-event records and "
            "sourced regulatory references into Research. Keep medical-device "
            "assessment, actual filings/clearance/CE and copyrighted "
            "descriptors as explicit separate requirements."
        ),
    ),
    _R(
        "fluctara.api.v1.clinicalvalidation",
        "router",
        _A.RESEARCH_AND_CLINIC,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring owned study/participant/adverse-event/compliance records "
            "and declared statistical calculators into Research. Preserve "
            "instrument licences, consent and true measured provenance; range "
            "checks/reference randomisation do not establish clinical "
            "validation."
        ),
    ),
)
"""Complete research and clinic registration classification."""
