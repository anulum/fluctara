# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regulatory reference content
"""What a medical-device submission requires, and where Fluctara actually stands.

This module holds reference content only: the steps of a certification route, what a
United States 510(k) submission contains, what EU Regulation 2017/745 requires of a
manufacturer, and the procedure codes a clinician might bill under. Both the
``/api/v1/clinical-cert`` and ``/api/v3/clinical-cert`` surfaces read it, so they cannot
say different things.

**It states no progress and no money.** Earlier versions published a roadmap whose phases
carried statuses — preclinical "complete", FDA 510(k) "in progress" — a 510(k) checklist
with items ticked, a gap analysis with severities, effort weeks and a readiness score of
0.62, per-phase cost estimates totalling 250 000 to 500 000 US dollars, an 18 to 24 month
timeline, and reimbursement amounts computed from invented rates and payer multipliers.
Nothing produced any of it: no submission has been made, nothing was assessed, and no fee
schedule was consulted. What a route can honestly answer is what the rules require;
:data:`REGULATORY_STATUS` says where Fluctara stands, which is at the beginning.

Sources are named with each item: the FDA's 510(k) submission content and the articles and
annexes of Regulation (EU) 2017/745, read 2026-09-16.
"""

from __future__ import annotations

from typing import Any

REGULATORY_STATUS = (
    "Fluctara has made no regulatory submission, holds no FDA clearance, no CE marking and "
    "no other medical-device approval, and is offered as a wellness product, not a medical "
    "device. Whether any part of it is a medical device under Regulation (EU) 2017/745 "
    "depends on its intended purpose and has not been determined; MDCG 2019-11 is the "
    "guidance that decides it. Nothing on these routes records progress towards a "
    "submission."
)
"""Where Fluctara stands with every regulator, stated wherever regulatory content is served."""

NO_FEE_SCHEDULE = (
    "No fee schedule is loaded. A reimbursement amount depends on the payer's contracted "
    "rate or, for Medicare, the Physician Fee Schedule for the year and locality; Fluctara "
    "holds neither, so an amount would be invented."
)
"""Why a reimbursement amount is refused."""

CERTIFICATION_ROUTE: tuple[dict[str, Any], ...] = (
    {
        "step": "regulatory_strategy",
        "name": "Regulatory strategy",
        "activities": (
            "Decide the intended purpose, and with it whether the software is a medical "
            "device (MDCG 2019-11)",
            "Identify the classification rule that would apply",
            "Choose the route: FDA 510(k) with a predicate, De Novo, or EU conformity "
            "assessment with a notified body",
        ),
        "sources": ("MDCG 2019-11 Rev.1 (June 2025)",),
    },
    {
        "step": "quality_and_risk",
        "name": "Quality system, risk management and software lifecycle",
        "activities": (
            "Quality management system (ISO 13485; 21 CFR 820 in the United States)",
            "Risk management file (ISO 14971)",
            "Software lifecycle processes (IEC 62304)",
            "Usability engineering file (IEC 62366-1)",
        ),
        "sources": ("ISO 13485", "ISO 14971", "IEC 62304", "IEC 62366-1"),
    },
    {
        "step": "evidence",
        "name": "Verification, validation and clinical evidence",
        "activities": (
            "Verification and validation of the software against its requirements",
            "Clinical evaluation of the intended purpose (Regulation (EU) 2017/745, "
            "Article 61 and Annex XIV)",
        ),
        "sources": ("Regulation (EU) 2017/745, Article 61; Annex XIV",),
    },
    {
        "step": "submission",
        "name": "Submission and conformity assessment",
        "activities": (
            "510(k) submission to the FDA, or the EU conformity assessment procedure with "
            "the notified body the class requires",
            "Technical documentation (Regulation (EU) 2017/745, Annexes II and III)",
            "Registration of device and manufacturer in Eudamed (Article 28) with a UDI "
            "(Article 27)",
        ),
        "sources": ("Regulation (EU) 2017/745, Articles 27 and 28; Annexes II and III",),
    },
    {
        "step": "post_market",
        "name": "Post-market surveillance",
        "activities": (
            "Post-market surveillance system and plan (Regulation (EU) 2017/745, Article 83)",
            "Post-market clinical follow-up as part of the clinical evaluation",
            "Vigilance reporting of serious incidents",
        ),
        "sources": ("Regulation (EU) 2017/745, Article 83",),
    },
)
"""The steps of a certification route, with the standards and articles that set them."""

FDA_510K_CONTENTS: tuple[str, ...] = (
    "Device description and intended use",
    "Indications for use statement",
    "Substantial equivalence comparison with a predicate device",
    "Performance testing: bench, and animal or clinical where required",
    "Software documentation for the device's level of concern",
    "Cybersecurity documentation",
    "Biocompatibility, for patient-contacting materials",
    "Human factors and usability information",
    "Proposed labelling",
)
"""What a 510(k) submission contains; no item here is claimed to be prepared."""

EU_MDR_REQUIREMENTS: tuple[dict[str, str], ...] = (
    {
        "requirement": "General safety and performance requirements",
        "source": "Regulation (EU) 2017/745, Annex I",
    },
    {
        "requirement": "Technical documentation",
        "source": "Regulation (EU) 2017/745, Annexes II and III",
    },
    {
        "requirement": "Clinical evaluation and its report",
        "source": "Regulation (EU) 2017/745, Article 61 and Annex XIV",
    },
    {
        "requirement": "Unique Device Identification",
        "source": "Regulation (EU) 2017/745, Article 27",
    },
    {
        "requirement": "Registration in the European database on medical devices",
        "source": "Regulation (EU) 2017/745, Article 28",
    },
    {
        "requirement": "Post-market surveillance system and plan",
        "source": "Regulation (EU) 2017/745, Article 83",
    },
    {
        "requirement": "Conformity assessment involving a notified body, where the class "
        "requires one",
        "source": "Regulation (EU) 2017/745, Article 52 and Annexes IX to XI",
    },
)
"""What the Regulation requires of a manufacturer, each with the article that says so."""

PROCEDURE_CODES: tuple[dict[str, str], ...] = (
    {
        "code": "90901",
        "code_system": "CPT",
        "description": "Biofeedback training by any modality",
        "unit": "session",
        "also_requires": "",
    },
    {
        "code": "90875",
        "code_system": "CPT",
        "description": "Individual psychophysiological therapy incorporating biofeedback, "
        "with psychotherapy, 30 minutes",
        "unit": "session",
        "also_requires": "psychotherapy",
    },
    {
        "code": "90876",
        "code_system": "CPT",
        "description": "Individual psychophysiological therapy incorporating biofeedback, "
        "with psychotherapy, 45 minutes",
        "unit": "session",
        "also_requires": "psychotherapy",
    },
)
"""Procedure codes a clinician might bill under. No rate is published; see NO_FEE_SCHEDULE.

CPT is a registered trademark of the American Medical Association and its code descriptors
are copyrighted; the wording here is a short paraphrase, and any product surface that
reproduces the official descriptors needs a licence from the AMA.

The paraphrases were checked on 2026-11-26 against the descriptors reproduced in a published
payer policy (Anthem Clinical UM Guideline on biofeedback and neurofeedback,
https://www.anthem.com/medpolicies/abcbs/active/gl_pw_e003054.html). 90901 describes
biofeedback training by any modality and states no time; 90875 and 90876 describe
psychophysiological therapy that incorporates biofeedback *with psychotherapy*, for 30 and
45 minutes. ``also_requires`` names what a code's descriptor needs beyond the named service:
a record that does not show psychotherapy cannot carry 90875 or 90876. Coverage is not
stated here; the same policy, for example, treats EEG biofeedback under all three codes as
not medically necessary, and other payers decide differently.
"""


def certification_route() -> list[dict[str, Any]]:
    """Return the certification route as wire records."""
    return [
        {**step, "activities": list(step["activities"]), "sources": list(step["sources"])}
        for step in CERTIFICATION_ROUTE
    ]


def procedure_codes() -> list[dict[str, str]]:
    """Return the procedure codes as wire records."""
    return [dict(code) for code in PROCEDURE_CODES]


def procedure_codes_naming(service: str) -> list[dict[str, str]]:
    """Return the codes whose descriptor names ``service``, whatever else they require.

    This is a lookup for a clinician, not an assignment: each record carries its
    ``also_requires``. :func:`procedure_codes_for_record` applies it to a record.

    Parameters
    ----------
    service : str
        The service to look up, e.g. ``"biofeedback"``; compared case-insensitively with
        each descriptor.

    Returns
    -------
    list[dict[str, str]]
        Copies of the matching :data:`PROCEDURE_CODES` records, in reference order; empty
        when ``service`` is blank or no descriptor names it (``"neurofeedback"`` names
        none).
    """
    wanted = service.strip().lower()
    if not wanted:
        return []
    return [dict(code) for code in PROCEDURE_CODES if wanted in code["description"].lower()]


def procedure_codes_for_record(
    service: str, *, provided: frozenset[str] = frozenset()
) -> list[dict[str, str]]:
    """Return the codes a record of ``service`` can carry, given what else was ``provided``.

    A code applies only when its descriptor names the service and everything else the
    descriptor requires (its ``also_requires``) is among ``provided``. No duration rule and
    no service-to-code table is applied; the descriptor is the only basis.

    Parameters
    ----------
    service : str
        The service the record shows, e.g. ``"biofeedback"``; compared case-insensitively
        with each descriptor.
    provided : frozenset[str]
        What else the record shows was delivered, e.g. ``frozenset({"psychotherapy"})``.
        Optional.

    Returns
    -------
    list[dict[str, str]]
        Copies of the matching :data:`PROCEDURE_CODES` records, in reference order; empty
        when ``service`` is blank or no descriptor names it.
    """
    return [
        code
        for code in procedure_codes_naming(service)
        if not code["also_requires"] or code["also_requires"] in provided
    ]


def mdr_requirements() -> list[dict[str, str]]:
    """Return the Regulation's requirements as wire records."""
    return [dict(requirement) for requirement in EU_MDR_REQUIREMENTS]


__all__ = [
    "CERTIFICATION_ROUTE",
    "EU_MDR_REQUIREMENTS",
    "FDA_510K_CONTENTS",
    "NO_FEE_SCHEDULE",
    "PROCEDURE_CODES",
    "REGULATORY_STATUS",
    "certification_route",
    "mdr_requirements",
    "procedure_codes",
    "procedure_codes_for_record",
    "procedure_codes_naming",
]
