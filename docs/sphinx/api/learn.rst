.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Learn Library

Learn Library
=============

The Learn library explains the vocabulary of the COSMIC observatory and of
FLUCTARA's sessions: planets, signs, houses, aspects, lunar phases, sacred
geometry, biological rhythms, EEG bands and the statistics behind correlation
findings. Every section and every fact carries an evidence class, so astrology
and esoteric teaching are reported as what they are and never as findings.
Nothing in the library is medical advice.

Origin
------

The first content is the CCW educational compilation from the predecessor
application, ported on 2026-09-14. The compilation had no citations and mixed
tradition, popular belief, science and product claims in the same voice. The
port keeps its traditional text as tradition and changes the rest:

- **Astronomy is recomputed** from ``fluctara.cosmic.ephemeris``: Sun-sign
  dates, Mercury retrograde counts and Saturn return ages.
- **Science is checked** against the cited literature; claims are restated,
  labelled ``contested_research``, or answered with measurements.
- **Chart scheme is derived** from ``fluctara.cosmic.astrology``, so an entry
  cannot disagree with a chart.
- **Unsupported product claims are removed**: FLUCTARA detects no sacred
  geometry patterns in biometric data.
- **Every change is recorded** in the entry's ``corrections``.

Notable corrections:

.. list-table::
   :header-rows: 1

   * - Compilation
     - Library
   * - Sun-sign dates such as “March 21 – April 19”
     - Sun ingress windows computed for 1950–2050 in UTC, e.g. Aries 19–21 March
   * - Saturn returns at ages 28–30, 57–60, 86–88
     - 28.4–29.9, 58.2–59.7 and 87.3–88.8 years (births 1900–1999)
   * - Mercury retrograde “about 3 weeks, 3–4 times a year”
     - 161 loops in 2000–2050 lasting 19.8–24.2 days; 3 stations in 43 years
       and 4 in 8
   * - “Aries (traditional: Scorpio)” for Mars and similar
     - Tradition gives the planet both signs; the modern scheme moved one to an
       outer planet
   * - Quincunx: “health issues sometimes manifest”
     - An association some astrologers make
   * - Flower of Life contains all five Platonic solids
     - Kept as teaching; the dodecahedron and icosahedron cannot be drawn on
       Metatron's Cube along their symmetry axes
   * - Merkaba field “extends 55 feet around the body”
     - The teaching's own figure is 55 feet in diameter; not measured
   * - Golden ratio in the face, Parthenon, Vitruvian Man, DNA
     - Not borne out by measurement
   * - Fixed “optimal” clock times
     - Timings relative to each person's sleep, with sources
   * - Schumann health benefits; harmonics 14.3, 20.8, 27.3, 33.8 Hz
     - Health claims contested; published mode sets differ by about 1 Hz
   * - Brain-wave entrainment benefits
     - Kept as claims and set against meta-analyses
   * - Correlation reading: negative r described as both signals falling
     - Corrected, with inclusive strength bands and a lag sign convention

Evidence classes
----------------

``astronomy``, ``mathematics``, ``established_science``, ``history``,
``contested_research``, ``cultural_tradition`` and ``esoteric_tradition``.
Every astrology entry carries the section *What controlled tests found*
(Carlson 1985; Dean and Kelly 2003).

Contents
--------

66 entries: 10 planets, 12 signs, 12 houses, 6 aspects, 8 lunar phases, 6
sacred geometry figures, 4 rhythms, 5 EEG bands and 3 statistics concepts. The
index lists five learning paths and the chart vocabulary without an entry yet:
the North Node, Chiron and the semi-sextile.

Routes
------

All routes require an authenticated session (cookie or bearer token) and return
the library disclaimer.

.. list-table::
   :header-rows: 1

   * - Method
     - Path
     - Returns
   * - GET
     - ``/api/v1/learn``
     - Topic counts, evidence classes, learning paths and gaps
   * - GET
     - ``/api/v1/learn/entries?topic=&q=``
     - Entry summaries of a topic matching every term of ``q`` (2–100
       characters)
   * - GET
     - ``/api/v1/learn/entries/{topic}/{key}``
     - One entry in full; 404 when there is none
   * - GET
     - ``/api/v1/learn/readings/placement?body=&sign=&house=``
     - Traditional reading of a planet in a sign and house
   * - GET
     - ``/api/v1/learn/readings/aspect?body1=&body2=&aspect=``
     - Traditional reading of an aspect between two different planets
   * - GET
     - ``/api/v1/learn/readings/correlation?signal_a=&signal_b=&r=&lag=&unit=``
     - A correlation described in words; a positive lag means ``signal_a``
       leads

Chart readings in the app
-------------------------

Sky and Natal chart expose the existing placement and aspect routes on demand.
Select a body and choose **Read … placement**, or choose **Read tradition** beside
a supported aspect. A known observer place supplies the chart's computed house;
otherwise the placement uses only the planet and sign. The panel labels the
prose **Cultural tradition** and opens related Learn entries for evidence classes
and sources. North Node, Chiron and unsupported aspect kinds show a content gap.

Changing the chart context clears the reading and drops pending old replies.
A failed reading offers retry with a fixed message. The requests contain only
body/sign/house or the aspect pair and kind, without birth time or birthplace.
There is no new persistence, public sharing or calculation.

Computed figures
----------------

``fluctara.learn.sky_facts`` derives the figures from the approximate model.
The tests recompute samples against the stored values. To regenerate them::

    from fluctara.learn import sky_facts as F

    F.ingress_windows(1950, 2050)
    F.retrograde_summary("mercury", 2000, 2050)
    [F.saturn_return_age_range(F.sample_births(1900, 1999), cycle) for cycle in (1, 2, 3)]

Knowledge-base endpoints
------------------------

Alongside the structured Learn library, ``/api/v1/knowledge`` exposes keyword
search and direct entry retrieval over the offline in-memory knowledge store
(``fluctara.intelligence.knowledge.KnowledgeBase``). The engine imports lazily
on the first request under a module lock so startup stays lightweight while
concurrent callers remain safe.

.. list-table::
   :header-rows: 1

   * - Method
     - Path
     - Returns
   * - GET
     - ``/api/v1/knowledge/categories``
     - Sorted unique category names
   * - GET
     - ``/api/v1/knowledge/search?q=&category=&limit=``
     - Up to ``limit`` (1–200) matching entries; rejects control characters,
       blank categories and oversized inputs with ``422``
   * - POST
     - ``/api/v1/knowledge/search``
     - Same bounded search from a strict JSON body (``KnowledgeSearchRequest``)
       forbidding unknown fields, non-string fields, boolean limits and control
       characters
   * - GET
     - ``/api/v1/knowledge/{entry_id}``
     - One knowledge entry by printable identifier (1–64 characters), or
       ``{"error": "Not found"}`` when absent

Python API
----------

.. automodule:: fluctara.learn.entries
   :members:

.. automodule:: fluctara.learn.catalogue
   :members:

.. automodule:: fluctara.learn.readings
   :members:

.. automodule:: fluctara.learn.statistics
   :members:

.. automodule:: fluctara.learn.sky_facts
   :members:

.. automodule:: fluctara.api.v1.knowledgebase
   :members:
