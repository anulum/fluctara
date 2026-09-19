# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness
"""Wellness: self-report questionnaires, crisis support and conversation rules.

- :mod:`fluctara.wellness.questionnaires` — the questionnaire catalogue with its sources and
  licence terms, and scoring by each instrument's published rules.
- :mod:`fluctara.wellness.crisis_support` — verified crisis and emergency contacts by region,
  and the rule that recognises self-harm language.
- :mod:`fluctara.wellness.distortion_cues` — phrase cues that suggest a cognitive distortion.
- :mod:`fluctara.wellness.self_ratings` — 0–10 self-ratings: direction, trend and extrapolation
  from the account's own records.
- :mod:`fluctara.wellness.fixed_weight_rules` — what hand-weighted wellness scores are and are
  not, and the refusal to score crisis risk.

Nothing here diagnoses. Questionnaire results are screening scores, the self-harm rule is a
phrase match that always errs towards offering help, and distortion cues are prompts for
reflection.
"""
