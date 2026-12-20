# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire catalogue
"""The self-report questionnaires Fluctara knows, with their sources and terms of use.

Each entry records what its developers publish: the response values, which items are
reverse-scored, any score bands and who defined them, items whose answers need a safety
response, and the licence. Item wording is reproduced only where the terms allow it
without further permission (PHQ-9 and GAD-7). An instrument whose licence or permission
Fluctara does not hold is listed with ``available = False`` and its reason; its items are
not reproduced and it is not scored. Terms were checked on 2026-09-15 at the
``licence_source`` pages.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ScoreDirection(StrEnum):
    """What a higher total means."""

    MORE_SEVERE = "more_severe"
    BETTER = "better"


@dataclass(frozen=True, slots=True)
class ResponseOption:
    """One answer an item accepts."""

    value: int
    label: str


@dataclass(frozen=True, slots=True)
class Band:
    """A named score range, inclusive at both ends."""

    id: str
    label: str
    min_score: int
    max_score: int


@dataclass(frozen=True, slots=True)
class SafetyItem:
    """An item whose answer above zero needs a safety response, whatever the total.

    Attributes
    ----------
    item : int
        One-based item number.
    flag : str
        Identifier reported when the item is answered above its lowest value.
    """

    item: int
    flag: str


@dataclass(frozen=True, slots=True)
class Questionnaire:
    """One questionnaire and the rules it is scored by.

    Attributes
    ----------
    id : str
        Identity and what the instrument measures.
    name : str
        Identity and what the instrument measures.
    full_name : str
        Identity and what the instrument measures.
    construct : str
        Identity and what the instrument measures.
    instructions : str | None
        The stem shown before the items, or ``None`` when its wording is not reproduced.
    items : tuple[str, ...]
        Item wording in order; empty when the wording is not reproduced.
    item_count : int
        Number of items a response must answer.
    options : tuple[ResponseOption, ...]
        The answers every item accepts, lowest value first.
    reverse_items : tuple[int, ...]
        One-based numbers of items scored in reverse.
    direction : ScoreDirection
        What a higher total means.
    bands : tuple[Band, ...]
        Score bands in ascending order, empty when the developers publish none.
    bands_basis : str
        Who defined the bands and how far they may be relied on.
    safety_items : tuple[SafetyItem, ...]
        Items that trigger a safety response.
    sources : tuple[str, ...]
        Citations of the development and validation papers.
    licence : str
        Terms of use and where they were read.
    licence_source : str
        Terms of use and where they were read.
    available : bool
        Whether Fluctara may present and score the instrument.
    unavailable_reason : str | None
        Why not, when ``available`` is ``False``.
    """

    id: str
    name: str
    full_name: str
    construct: str
    instructions: str | None
    items: tuple[str, ...]
    item_count: int
    options: tuple[ResponseOption, ...]
    reverse_items: tuple[int, ...]
    direction: ScoreDirection
    bands: tuple[Band, ...]
    bands_basis: str
    safety_items: tuple[SafetyItem, ...]
    sources: tuple[str, ...]
    licence: str
    licence_source: str
    available: bool
    unavailable_reason: str | None = None

    @property
    def min_score(self) -> int:
        """Lowest possible total."""
        return self.item_count * self.options[0].value

    @property
    def max_score(self) -> int:
        """Highest possible total."""
        return self.item_count * self.options[-1].value

    def summary(self) -> dict[str, Any]:
        """Return the listing entry: identity, range, direction and availability."""
        return {
            "id": self.id,
            "name": self.name,
            "full_name": self.full_name,
            "construct": self.construct,
            "min": self.min_score,
            "max": self.max_score,
            "direction": self.direction.value,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
        }

    def definition(self) -> dict[str, Any]:
        """Return the full definition a client needs to administer and interpret it."""
        return {
            **self.summary(),
            "instructions": self.instructions,
            "items": list(self.items),
            "item_count": self.item_count,
            "options": [{"value": o.value, "label": o.label} for o in self.options],
            "reverse_items": list(self.reverse_items),
            "bands": [
                {"id": b.id, "label": b.label, "min": b.min_score, "max": b.max_score}
                for b in self.bands
            ],
            "bands_basis": self.bands_basis,
            "safety_items": [s.item for s in self.safety_items],
            "sources": list(self.sources),
            "licence": self.licence,
            "licence_source": self.licence_source,
        }


_PFIZER_TERMS = (
    "Developed by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, "
    "with an educational grant from Pfizer Inc. No permission required to reproduce, "
    "translate, display or distribute."
)
_FREQUENCY_TWO_WEEKS = (
    ResponseOption(0, "Not at all"),
    ResponseOption(1, "Several days"),
    ResponseOption(2, "More than half the days"),
    ResponseOption(3, "Nearly every day"),
)

PHQ9 = Questionnaire(
    id="phq9",
    name="PHQ-9",
    full_name="Patient Health Questionnaire-9",
    construct="depression",
    instructions=(
        "Over the last 2 weeks, how often have you been bothered by any of the following problems?"
    ),
    items=(
        "Little interest or pleasure in doing things",
        "Feeling down, depressed, or hopeless",
        "Trouble falling or staying asleep, or sleeping too much",
        "Feeling tired or having little energy",
        "Poor appetite or overeating",
        "Feeling bad about yourself — or that you are a failure or have let yourself or your "
        "family down",
        "Trouble concentrating on things, such as reading the newspaper or watching television",
        "Moving or speaking so slowly that other people could have noticed? Or the opposite — "
        "being so fidgety or restless that you have been moving around a lot more than usual",
        "Thoughts that you would be better off dead or of hurting yourself in some way",
    ),
    item_count=9,
    options=_FREQUENCY_TWO_WEEKS,
    reverse_items=(),
    direction=ScoreDirection.MORE_SEVERE,
    bands=(
        Band("minimal", "Minimal", 0, 4),
        Band("mild", "Mild", 5, 9),
        Band("moderate", "Moderate", 10, 14),
        Band("moderately_severe", "Moderately severe", 15, 19),
        Band("severe", "Severe", 20, 27),
    ),
    bands_basis=(
        "Severity ranges published by Kroenke, Spitzer and Williams (2001). A screening score, "
        "not a diagnosis."
    ),
    safety_items=(SafetyItem(9, "self_harm_thoughts_reported"),),
    sources=(
        "Kroenke K, Spitzer RL, Williams JBW. The PHQ-9: validity of a brief depression severity "
        "measure. J Gen Intern Med. 2001;16(9):606-613.",
    ),
    licence=_PFIZER_TERMS,
    licence_source="https://www.phqscreeners.com/",
    available=True,
)

GAD7 = Questionnaire(
    id="gad7",
    name="GAD-7",
    full_name="Generalized Anxiety Disorder-7",
    construct="anxiety",
    instructions=(
        "Over the last 2 weeks, how often have you been bothered by the following problems?"
    ),
    items=(
        "Feeling nervous, anxious or on edge",
        "Not being able to stop or control worrying",
        "Worrying too much about different things",
        "Trouble relaxing",
        "Being so restless that it is hard to sit still",
        "Becoming easily annoyed or irritable",
        "Feeling afraid as if something awful might happen",
    ),
    item_count=7,
    options=_FREQUENCY_TWO_WEEKS,
    reverse_items=(),
    direction=ScoreDirection.MORE_SEVERE,
    bands=(
        Band("minimal", "Minimal", 0, 4),
        Band("mild", "Mild", 5, 9),
        Band("moderate", "Moderate", 10, 14),
        Band("severe", "Severe", 15, 21),
    ),
    bands_basis=(
        "Severity cut points published by Spitzer, Kroenke, Williams and Löwe (2006). A screening "
        "score, not a diagnosis."
    ),
    safety_items=(),
    sources=(
        "Spitzer RL, Kroenke K, Williams JBW, Löwe B. A brief measure for assessing generalized "
        "anxiety disorder: the GAD-7. Arch Intern Med. 2006;166(10):1092-1097.",
    ),
    licence=_PFIZER_TERMS,
    licence_source="https://www.phqscreeners.com/",
    available=True,
)

PSS10 = Questionnaire(
    id="pss10",
    name="PSS-10",
    full_name="Perceived Stress Scale-10",
    construct="perceived stress",
    instructions=None,
    items=(),
    item_count=10,
    options=tuple(ResponseOption(v, str(v)) for v in range(5)),
    reverse_items=(4, 5, 7, 8),
    direction=ScoreDirection.MORE_SEVERE,
    bands=(),
    bands_basis=(
        "The scale's authors publish no score cut-offs: the PSS is not a diagnostic instrument, "
        "and scores are compared only within a sample."
    ),
    safety_items=(),
    sources=(
        "Cohen S, Kamarck T, Mermelstein R. A global measure of perceived stress. J Health Soc "
        "Behav. 1983;24(4):385-396.",
        "Cohen S, Williamson G. Perceived stress in a probability sample of the United States. "
        "In: Spacapan S, Oskamp S, eds. The Social Psychology of Health. Sage; 1988:31-67.",
    ),
    licence=(
        "Permission to use the scale is requested through Mapi Research Trust's ePROVIDE platform."
    ),
    licence_source="https://www.cmu.edu/dietrich/psychology/stress-immunity-disease-lab/scales/",
    available=False,
    unavailable_reason="Fluctara has not obtained permission to use the Perceived Stress Scale.",
)

ISI = Questionnaire(
    id="isi",
    name="ISI",
    full_name="Insomnia Severity Index",
    construct="insomnia severity",
    instructions=None,
    items=(),
    item_count=7,
    options=tuple(ResponseOption(v, str(v)) for v in range(5)),
    reverse_items=(),
    direction=ScoreDirection.MORE_SEVERE,
    bands=(
        Band("no_clinically_significant_insomnia", "No clinically significant insomnia", 0, 7),
        Band("subthreshold_insomnia", "Subthreshold insomnia", 8, 14),
        Band("clinical_insomnia_moderate", "Clinical insomnia (moderate severity)", 15, 21),
        Band("clinical_insomnia_severe", "Clinical insomnia (severe)", 22, 28),
    ),
    bands_basis=(
        "Interpretation guidelines from Bastien, Vallières and Morin (2001), who note that these "
        "cut-offs have not been validated."
    ),
    safety_items=(),
    sources=(
        "Bastien CH, Vallières A, Morin CM. Validation of the Insomnia Severity Index as an "
        "outcome measure for insomnia research. Sleep Med. 2001;2(4):297-307.",
    ),
    licence=(
        "Distributed by Mapi Research Trust for Prof. Charles Morin; commercial use requires a "
        "licence agreement and a user fee."
    ),
    licence_source="https://eprovide.mapi-trust.org/instruments/insomnia-severity-index",
    available=False,
    unavailable_reason=(
        "Fluctara does not hold a commercial licence for the Insomnia Severity Index."
    ),
)

WEMWBS = Questionnaire(
    id="wemwbs",
    name="WEMWBS",
    full_name="Warwick-Edinburgh Mental Wellbeing Scale",
    construct="mental wellbeing",
    instructions=None,
    items=(),
    item_count=14,
    options=(
        ResponseOption(1, "None of the time"),
        ResponseOption(2, "Rarely"),
        ResponseOption(3, "Some of the time"),
        ResponseOption(4, "Often"),
        ResponseOption(5, "All of the time"),
    ),
    reverse_items=(),
    direction=ScoreDirection.BETTER,
    bands=(),
    bands_basis=(
        "The developers define no cut-off points; any category of wellbeing would be arbitrary."
    ),
    safety_items=(),
    sources=(
        "Tennant R, Hiller L, Fishwick R, et al. The Warwick-Edinburgh Mental Well-being Scale "
        "(WEMWBS): development and UK validation. Health Qual Life Outcomes. 2007;5:63.",
    ),
    licence=(
        "A commercial licence from the University of Warwick is required before the scale is "
        "included in an application."
    ),
    licence_source="https://warwick.ac.uk/services/innovations/wemwbs/faq/",
    available=False,
    unavailable_reason="Fluctara does not hold a commercial licence for WEMWBS.",
)

PSQI = Questionnaire(
    id="psqi",
    name="PSQI",
    full_name="Pittsburgh Sleep Quality Index",
    construct="sleep quality",
    instructions=None,
    items=(),
    item_count=7,
    options=tuple(ResponseOption(v, str(v)) for v in range(4)),
    reverse_items=(),
    direction=ScoreDirection.MORE_SEVERE,
    bands=(
        Band("good_sleep_quality", "Good sleep quality", 0, 5),
        Band("poor_sleep_quality", "Poor sleep quality", 6, 21),
    ),
    bands_basis=(
        "Nineteen self-rated questions produce seven component scores of 0 to 3; the seven "
        "components are what is scored here, and the global score is their sum. Buysse et al. "
        "(1989) report a global score above 5 as the cut-off between poor and good sleepers."
    ),
    safety_items=(),
    sources=(
        "Buysse DJ, Reynolds CF, Monk TH, Berman SR, Kupfer DJ. The Pittsburgh Sleep Quality "
        "Index: a new instrument for psychiatric practice and research. Psychiatry Res. "
        "1989;28(2):193-213.",
    ),
    licence=(
        "Owned by the University of Pittsburgh: free for non-commercial research and education, "
        "licensed to commercial entities for a fee through the Office of Technology Management; "
        "the form may not be modified without written permission."
    ),
    licence_source="https://www.sleep.pitt.edu/psqi",
    available=False,
    unavailable_reason=(
        "Fluctara does not hold a commercial licence for the Pittsburgh Sleep Quality Index."
    ),
)

QUESTIONNAIRES: tuple[Questionnaire, ...] = (PHQ9, GAD7, PSS10, ISI, WEMWBS, PSQI)
"""Every known questionnaire, available ones first."""


def questionnaire(questionnaire_id: str) -> Questionnaire:
    """Return the questionnaire with ``questionnaire_id``.

    Parameters
    ----------
    questionnaire_id : str
        Identifier of the questionnaire to retrieve.

    Returns
    -------
    Questionnaire
        Questionnaire matching the supplied identifier.

    Raises
    ------
    KeyError
        If no questionnaire has that identifier.
    """
    found = next((q for q in QUESTIONNAIRES if q.id == questionnaire_id), None)
    if found is None:
        raise KeyError(questionnaire_id)
    return found
