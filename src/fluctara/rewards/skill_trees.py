# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward skill trees
"""Skill-tree nodes and the rule that decides whether an account may unlock one.

A node is a progression marker on a practice theme. Unlocking it records the choice on the
account; it grants no session content and makes no claim about an effect on the listener.
A node is unlocked once the account has reached its level and XP threshold and holds every
prerequisite; XP is not spent, so an unlock never lowers a level or a leaderboard standing.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from fluctara.rewards.levels import level_for_xp


class SkillTree(StrEnum):
    """Practice theme a node belongs to."""

    FOCUS = "focus"
    CALM = "calm"
    SLEEP = "sleep"
    ENERGY = "energy"
    CREATIVITY = "creativity"
    RESILIENCE = "resilience"


@dataclass(frozen=True, slots=True)
class SkillNode:
    """One node of a skill tree.

    Attributes
    ----------
    id : str
        Identity, theme and presentation.
    tree : SkillTree
        Identity, theme and presentation.
    name : str
        Identity, theme and presentation.
    description : str
        Identity, theme and presentation.
    level_required : int
        Minimum level of the account.
    xp_required : int
        Minimum total XP of the account.
    prerequisites : tuple[str, ...]
        Nodes the account must already hold.
    """

    id: str
    tree: SkillTree
    name: str
    description: str
    level_required: int
    xp_required: int
    prerequisites: tuple[str, ...]


SKILL_NODES: tuple[SkillNode, ...] = (
    SkillNode(
        "focus_1", SkillTree.FOCUS, "Sustained Attention", "First focus milestone.", 1, 100, ()
    ),
    SkillNode(
        "focus_2", SkillTree.FOCUS, "Deep Focus", "Second focus milestone.", 3, 250, ("focus_1",)
    ),
    SkillNode(
        "focus_3", SkillTree.FOCUS, "Flow State", "Third focus milestone.", 6, 500, ("focus_2",)
    ),
    SkillNode("calm_1", SkillTree.CALM, "Breath Mastery", "First calm milestone.", 1, 100, ()),
    SkillNode(
        "calm_2", SkillTree.CALM, "Stress Shield", "Second calm milestone.", 3, 250, ("calm_1",)
    ),
    SkillNode("sleep_1", SkillTree.SLEEP, "Sleep Hygiene", "First sleep milestone.", 1, 100, ()),
    SkillNode(
        "sleep_2", SkillTree.SLEEP, "Dream Recall", "Second sleep milestone.", 4, 300, ("sleep_1",)
    ),
    SkillNode("energy_1", SkillTree.ENERGY, "Morning Boost", "First energy milestone.", 1, 100, ()),
    SkillNode(
        "creativity_1",
        SkillTree.CREATIVITY,
        "Creative Flow",
        "First creativity milestone.",
        2,
        200,
        (),
    ),
    SkillNode(
        "resilience_1",
        SkillTree.RESILIENCE,
        "Resilience Training",
        "First resilience milestone.",
        2,
        200,
        (),
    ),
    SkillNode(
        "resilience_2",
        SkillTree.RESILIENCE,
        "Antifragile",
        "Second resilience milestone.",
        5,
        400,
        ("resilience_1",),
    ),
)
"""Every node, grouped by tree in presentation order."""


def tree_for_account(tree: SkillTree, unlocked: Collection[str]) -> list[dict[str, Any]]:
    """Return the nodes of ``tree``, each flagged ``unlocked`` and ``available`` for an account.

    ``available`` means every prerequisite is held; level and XP are checked on unlock.
    """
    held = set(unlocked)
    return [
        {
            **asdict(node),
            "unlocked": node.id in held,
            "available": all(p in held for p in node.prerequisites),
        }
        for node in SKILL_NODES
        if node.tree is tree
    ]


def unlock_refusal(node_id: str, total_xp: int, unlocked: Collection[str]) -> dict[str, Any] | None:
    """Return why an account may not unlock ``node_id``, or ``None`` when it may.

    Parameters
    ----------
    node_id : str
        Skill node whose prerequisites are checked.
    total_xp : int
        Experience available towards the node requirement.
    unlocked : Collection[str]
        Nodes for which access has already been granted.

    Returns
    -------
    dict[str, Any] | None
        Reason that access is denied, or ``None`` if prerequisites are met.

    Raises
    ------
    KeyError
        If ``node_id`` is not a catalogue node.
    """
    node = next((n for n in SKILL_NODES if n.id == node_id), None)
    if node is None:
        raise KeyError(f"Unknown skill node: {node_id}")
    held = set(unlocked)
    level = level_for_xp(total_xp)
    if node_id in held:
        return {"error": "already_unlocked", "node_id": node_id}
    if level < node.level_required:
        return {"error": "level_too_low", "required": node.level_required, "current": level}
    missing = [p for p in node.prerequisites if p not in held]
    if missing:
        return {"error": "prerequisites_missing", "missing": missing}
    if total_xp < node.xp_required:
        return {"error": "insufficient_xp", "required": node.xp_required, "available": total_xp}
    return None
