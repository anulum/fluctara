# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rewards
"""Rewards: levels, achievements, skill trees, challenges, leaderboard and friendships.

Every counter a reward depends on (XP, coins, streaks, earned achievements) is written
by the server, never set by a client request. The modules are split by responsibility:

- :mod:`fluctara.rewards.levels` — the level curve.
- :mod:`fluctara.rewards.achievements` — the achievement catalogue.
- :mod:`fluctara.rewards.skill_trees` — skill-tree nodes and the unlock rule.
- :mod:`fluctara.rewards.challenges` — challenge templates, bounds and the public view.
- :mod:`fluctara.rewards.leaderboard` — display names and ranking.
- :mod:`fluctara.rewards.store` — persistence per account, including
  friendships, which need both accounts to ask.
"""
