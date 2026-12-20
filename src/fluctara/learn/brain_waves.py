# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Brain Waves
"""Entries for the EEG frequency bands.

Band limits are the ones FLUCTARA's presets use
(:data:`fluctara.personalization.research_params.BAND_RANGES`). The states each band is seen
in are established; the compilation's "entrainment benefits" are kept as claims and set
against the reviews of entrainment studies.
"""

from __future__ import annotations

from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sources import (
    BABILONI_2020,
    CCW_COMPILATION,
    GARCIA_ARGIBAY_2019,
    IACCARINO_2016,
    INGENDOH_2023,
)
from fluctara.personalization.research_params import BAND_RANGES

BAND_CONVENTIONS = Section(
    "Band limits are conventions",
    Evidence.ESTABLISHED_SCIENCE,
    "EEG bands are named ranges of a continuous spectrum. Their limits differ by about a hertz "
    "between guidelines and laboratories, and research recommendations ask studies to state "
    "the limits they used.",
    sources=(BABILONI_2020,),
)

ENTRAINMENT_EVIDENCE = Section(
    "What entrainment studies show",
    Evidence.CONTESTED_RESEARCH,
    "Meta-analyses and systematic reviews of binaural-beat studies report small effects on "
    "memory, attention and anxiety that vary between studies, and inconsistent evidence that "
    "the EEG follows the beat at all. None of the benefits listed above is established.",
    sources=(GARCIA_ARGIBAY_2019, INGENDOH_2023),
)


def _band(
    key: str,
    name: str,
    state: str,
    summary: str,
    states: tuple[str, ...],
    claims: tuple[str, ...] = (),
    sections: tuple[Section, ...] = (),
    compiled_range: str = "",
) -> Entry:
    """Return a band entry with FLUCTARA's limits, established states and any claimed benefits."""
    low, high = BAND_RANGES[key]
    claimed: tuple[Section, ...] = ()
    corrections: tuple[str, ...] = ()
    if claims:
        claimed = (
            Section(
                "Benefits claimed for entrainment",
                Evidence.CONTESTED_RESEARCH,
                items=claims,
                sources=(CCW_COMPILATION,),
            ),
            ENTRAINMENT_EVIDENCE,
        )
        corrections = (
            "The compilation's “entrainment benefits” are kept as claims and set against the "
            "reviews of entrainment studies.",
        )
    if compiled_range:
        corrections = (
            *corrections,
            f"The compilation's range {compiled_range} is replaced by the limits FLUCTARA's "
            "presets use.",
        )
    return Entry(
        topic=Topic.BRAIN_WAVE,
        key=key,
        name=name,
        symbol=f"{low:g}–{high:g} Hz",
        summary=summary,
        summary_evidence=Evidence.ESTABLISHED_SCIENCE,
        keywords=tuple(word.strip() for word in state.split(",")),
        sections=(
            Section("Seen during", Evidence.ESTABLISHED_SCIENCE, items=states),
            *sections,
            *claimed,
            BAND_CONVENTIONS,
        ),
        facts=(
            Fact("Range in FLUCTARA presets", f"{low:g}–{high:g} Hz", Evidence.ESTABLISHED_SCIENCE),
        ),
        corrections=corrections,
    )


BRAIN_WAVE_ENTRIES: tuple[Entry, ...] = (
    _band(
        "delta",
        "Delta Waves",
        "Deep sleep",
        "Delta waves are the slowest rhythms of the scalp EEG and dominate deep, dreamless "
        "non-REM sleep.",
        ("Deep non-REM (slow-wave) sleep", "Loss of awareness of the body and surroundings"),
        claims=(
            "Deep relaxation",
            "Improved sleep quality",
            "Physical healing",
            "Access to the subconscious",
        ),
    ),
    _band(
        "theta",
        "Theta Waves",
        "Drowsiness, meditation, memory",
        "Theta waves appear in drowsiness and light sleep, in some forms of meditation, and in "
        "tasks that engage memory.",
        (
            "Drowsiness and light sleep",
            "Some forms of deep meditation",
            "Memory encoding and retrieval tasks",
            "Daydreaming and inward attention",
        ),
        claims=(
            "Access to deep meditation",
            "Enhanced creativity",
            "Emotional healing",
            "Memory improvement",
        ),
    ),
    _band(
        "alpha",
        "Alpha Waves",
        "Relaxed wakefulness",
        "Alpha waves are strongest over the back of the head when a person is awake and "
        "relaxed with eyes closed, and they weaken when the eyes open or attention is engaged.",
        (
            "Relaxed wakefulness, especially with eyes closed",
            "Calm, unfocused awareness",
            "Light meditation",
        ),
        claims=(
            "Stress reduction",
            "Enhanced learning",
            "Improved creativity",
            "Relaxation without drowsiness",
        ),
    ),
    _band(
        "beta",
        "Beta Waves",
        "Active thinking, focus",
        "Beta waves accompany normal waking activity: concentration, problem-solving and movement.",
        (
            "Active concentration",
            "Problem-solving and decision-making",
            "Conversation",
            "Movement preparation and holding a posture",
        ),
        sections=(
            Section(
                "Sub-bands in neurofeedback",
                Evidence.CONTESTED_RESEARCH,
                "Neurofeedback practice often splits beta into low (12–15 Hz, relaxed focus), "
                "mid (15–20 Hz, active thinking) and high (20–30 Hz, complex thought and "
                "anxiety). The labels are practitioners' conventions, not established "
                "mappings; the compilation's claim that too much beta leads to anxiety is one "
                "of them.",
                sources=(CCW_COMPILATION,),
            ),
        ),
    ),
    _band(
        "gamma",
        "Gamma Waves",
        "High-level processing",
        "Gamma waves are the fastest rhythms routinely analysed in EEG. They accompany "
        "focused attention and sensory processing; at the scalp they are weak and easily "
        "confused with muscle activity.",
        ("Focused attention", "Sensory processing and binding of features into one percept"),
        sections=(
            Section(
                "40 Hz stimulation",
                Evidence.CONTESTED_RESEARCH,
                "Light flickering at 40 Hz reduced amyloid in a mouse model of Alzheimer's "
                "disease. Human studies are small and early; 40 Hz stimulation is "
                "not an established treatment. The compilation's links of gamma to peak "
                "performance, moments of insight and expanded consciousness are likewise "
                "unestablished.",
                sources=(IACCARINO_2016, CCW_COMPILATION),
            ),
        ),
        compiled_range="30–100 Hz",
    ),
)
