<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Learn library and knowledge-base documentation
-->

# Learn Library

The Learn library explains the vocabulary of the COSMIC observatory and of FLUCTARA's sessions: planets, signs, houses, aspects, lunar phases, sacred geometry, biological rhythms, EEG bands and the statistics behind correlation findings. Every section and every fact carries an evidence class, so astrology and esoteric teaching are reported as what they are and never as findings. Nothing in the library is medical advice.

## Origin

The first content is the CCW educational compilation from the predecessor application, ported on 2026-09-14. The compilation had no citations and mixed tradition, popular belief, science and product claims in the same voice. The port keeps its traditional text as tradition and changes the rest:

- **Astronomy is recomputed** from `fluctara.cosmic.ephemeris`. Sun-sign dates, Mercury retrograde counts and Saturn return ages come from the ephemeris, not from memory (see *Computed figures*).
- **Science is checked** against the cited literature. Claims are restated, labelled `contested_research`, or answered with measurements.
- **Chart scheme is derived.** Rulerships, exaltations, detriments, falls, elements, modalities, aspect angles and orbs come from `fluctara.cosmic.astrology`, so an entry cannot disagree with a chart.
- **Unsupported product claims are removed.** The compilation said sacred geometry patterns appear in a user's biometric data; FLUCTARA detects no such patterns.
- **Every change is recorded.** Each entry lists its changes in `corrections`.

Notable corrections:

| Compilation | Library |
|-------------|---------|
| Sun-sign dates such as “March 21 – April 19” | Sun ingress windows computed for 1950–2050 in UTC, e.g. Aries 19–21 March |
| Saturn returns at ages 28–30, 57–60, 86–88 | 28.4–29.9, 58.2–59.7 and 87.3–88.8 years (first to last exact pass, births 1900–1999) |
| Mercury retrograde “about 3 weeks, 3–4 times a year” | 161 loops in 2000–2050 lasting 19.8–24.2 days; 3 stations in 43 years and 4 in 8 |
| “Aries (traditional: Scorpio)” for Mars and similar | Tradition gives the planet both signs; the modern scheme moved one to an outer planet |
| Planets given an element | The elements of the planet's modern signs, labelled as such |
| Quincunx: “health issues sometimes manifest” | An association some astrologers make |
| Flower of Life contains all five Platonic solids | Kept as teaching; the dodecahedron and icosahedron cannot be drawn on Metatron's Cube along their symmetry axes (recomputed in the tests) |
| Flower of Life “found at” the Temple of Osiris and the Forbidden City | Osireion drawings undated and absent from Murray's 1904 survey; unsourced sites left out |
| Merkaba field “extends 55 feet around the body” | The teaching's own figure is 55 feet in diameter; the field has not been measured |
| Golden ratio in the face, Parthenon, Vitruvian Man, DNA | Set against measurement: not borne out; B-DNA's repeat-to-width ratio is near 1.7 |
| Fibonacci spiral as a logarithmic spiral with growth factor φ | That is the golden spiral; the Fibonacci spiral approximates it |
| Fixed “optimal” clock times (cortisol 6–8 AM, exercise 6–8 PM…) | Timings relative to each person's sleep, with sources |
| 90–120 minute waking focus cycles | Sleep cycles established; the waking cycle contested |
| Schumann harmonics 14.3, 20.8, 27.3, 33.8 Hz; health benefits | Published sets differ by about 1 Hz; health claims contested; the fundamental is stable, not rising |
| Brain-wave entrainment benefits (healing, memory, creativity) | Kept as claims and set against meta-analyses of binaural-beat studies |
| Gamma 30–100 Hz; 40 Hz and Alzheimer's | FLUCTARA's preset range 30–40 Hz; the 40 Hz results are from mice |
| Correlation reading: negative r described as both signals falling; r = 0 “negative”; r = 0.7 “moderate”; lag sign ignored | Corrected; strength bands inclusive at their lower edge; a positive lag means the first signal leads |
| Aspect readings matched only one order of the two planets | Either order |

## Evidence classes

| Class | Meaning |
|-------|---------|
| `astronomy` | Computed from the ephemeris or taken from astronomical references |
| `mathematics` | Follows from definitions and can be checked by calculation |
| `established_science` | Replicated findings in the cited literature |
| `history` | The documented record of artefacts, texts and names |
| `contested_research` | Claims that studies dispute or have only begun to test |
| `cultural_tradition` | What a historical practice such as astrology holds |
| `esoteric_tradition` | What modern esoteric teaching holds |

Every astrology entry also carries the section *What controlled tests found* (Carlson 1985; Dean and Kelly 2003).

## Contents

66 entries: 10 planets, 12 signs, 12 houses, 6 aspects, 8 lunar phases, 6 sacred geometry figures, 4 rhythms, 5 EEG bands and 3 statistics concepts. The index lists five learning paths and the chart vocabulary that has no entry yet: the North Node, Chiron and the semi-sextile. That content will be researched and written; until then the views say so instead of linking nowhere.

The lunar phase entries give two elongation ranges: the Moon view's 45° sectors centred on each principal phase, and Rudhyar's cycle, which counts each phase from its exact angle.

## Routes

All routes require an authenticated session (cookie or bearer token) and return the library disclaimer.

| Method | Path | Returns |
|--------|------|---------|
| GET | `/api/v1/learn` | Topic counts, evidence classes, learning paths and gaps. |
| GET | `/api/v1/learn/entries?topic=&q=` | Entry summaries of a topic (all by default) matching every term of `q` (2–100 characters), entries whose name contains the query first. |
| GET | `/api/v1/learn/entries/{topic}/{key}` | One entry in full: sections, facts, related entry ids, corrections and the cited sources. Keys accept spaces, hyphens and capitals (`lunar_phase/Full-Moon`). 404 when there is no entry. |
| GET | `/api/v1/learn/readings/placement?body=&sign=&house=` | Traditional reading of a planet in a sign, and in a house (1–12) when given, with the dignity the chart assigns. |
| GET | `/api/v1/learn/readings/aspect?body1=&body2=&aspect=` | Traditional reading of an aspect between two different planets. |
| GET | `/api/v1/learn/readings/correlation?signal_a=&signal_b=&r=&lag=&unit=` | A correlation described in words: strength (none, weak below 0.3, moderate below 0.7, strong), direction and lead. `unit` is `samples`, `seconds`, `minutes`, `hours` or `days`. |

In a full entry, each section's and fact's `sources` are keys into the entry's `sources` list. A source has a `url` only when it is a stable identifier such as a DOI.

## Chart readings in the app

Sky and Natal chart expose the existing placement and aspect routes on demand.
Select a body, then choose **Read … placement**, or choose **Read tradition**
beside a supported aspect. A placement includes the chart's computed house
only when an observer place is known. The panel labels the prose **Cultural
tradition** and opens its related Learn entries for sources and evidence classes.
North Node, Chiron and unsupported aspect kinds show a content gap.

Changing the chart context clears the reading; pending replies cannot restore
old prose. A failed reading offers retry with a fixed message. Reading requests
contain only body/sign/house or the aspect pair and kind, without birth time or
birthplace. No new persistence, public sharing or calculation is introduced.

## Computed figures

`fluctara.learn.sky_facts` derives the figures from the approximate model; the full ranges take about a minute in pure Python. The tests recompute sample years and births against the stored values and check the 2024 equinox and solstice dates and the four Mercury retrograde stations of 2003. To regenerate the stored values:

```python
from fluctara.learn import sky_facts as F

F.ingress_windows(1950, 2050)
F.retrograde_summary("mercury", 2000, 2050)
[F.saturn_return_age_range(F.sample_births(1900, 1999), cycle) for cycle in (1, 2, 3)]
```

Ingress dates are UTC; a local calendar can differ by one day.

## Knowledge-base endpoints

Alongside the structured Learn library, `/api/v1/knowledge` exposes keyword search and direct entry retrieval over the offline in-memory knowledge store (`fluctara.intelligence.knowledge.KnowledgeBase`). The engine imports lazily on the first request under a module lock so startup stays lightweight while concurrent callers remain safe.

| Method | Path | Returns |
|--------|------|---------|
| GET | `/api/v1/knowledge/categories` | Sorted unique category names. |
| GET | `/api/v1/knowledge/search?q=&category=&limit=` | Up to `limit` (1–200) matching entries; rejects control characters, blank categories and oversized inputs with `422`. |
| POST | `/api/v1/knowledge/search` | Same bounded search from a strict JSON body (`KnowledgeSearchRequest`) forbidding unknown fields, non-string fields, boolean limits and control characters. |
| GET | `/api/v1/knowledge/{entry_id}` | One knowledge entry by printable identifier (1–64 characters), or `{"error": "Not found"}` when absent. |

## Python API

::: fluctara.learn.entries

::: fluctara.learn.catalogue

::: fluctara.learn.readings

::: fluctara.learn.statistics

::: fluctara.learn.sky_facts

::: fluctara.api.v1.knowledgebase
