# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video plan and visual tests
"""Plan and visual-frame evidence for the paid MP4 catalogue extension."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest
from tools.offer_video_catalogue import plans

from fluctara.audiovisual.programme_video_plan import (
    FIGURE_BY_SLUG,
    ProgrammeVideoPlanError,
    build_programme_video_plan,
    closed_cycle,
)
from fluctara.audiovisual.programme_video_visuals import (
    ProgrammeVideoVisualError,
    render_programme_frame,
    visual_field,
)
from fluctara.protocols.templates import PROTOCOL_TEMPLATES


def test_catalogue_plan_uses_every_accepted_family_and_every_real_phase() -> None:
    """Confirm all 15 catalogue video plans balance visual families and phase beat accuracy."""
    planned = plans()

    assert len(planned) == 15
    assert sum(plan.minutes for plan, _ in planned) == 477
    assert Counter(plan.figure for plan, _ in planned) == Counter(
        {
            name: 3
            for name in {"faraday", "membrane", "spiral-right", "spiral-left", "double-spiral"}
        }
    )
    assert max(phase.beat_error_ratio for plan, _ in planned for phase in plan.phases) < 0.001
    assert all(plan.frame_count == plan.minutes * 60 * 30 for plan, _ in planned)
    assert planned[0][0].duration_seconds == planned[0][0].minutes * 60


def test_closed_cycles_are_whole_frame_loops_and_reject_impossible_timing() -> None:
    """Verify exact whole-frame beat loops and fail-closed refusal of impossible rates."""
    assert closed_cycle(10.0) == (24, 1, 10.0)
    frames, exchanges, effective = closed_cycle(7.83)
    assert frames <= 480
    assert abs(effective - 7.83) / 7.83 < 0.001
    assert exchanges * 30 * 8 / frames == effective
    with pytest.raises(ProgrammeVideoPlanError, match="positive beat"):
        closed_cycle(0.0)
    with pytest.raises(ProgrammeVideoPlanError, match="positive beat"):
        closed_cycle(10.0, 0)
    with pytest.raises(ProgrammeVideoPlanError, match="cannot close"):
        closed_cycle(0.01)


def test_plan_refuses_unreviewed_or_drifting_offer_inputs() -> None:
    """Refuse unreviewed slugs, undeliverable figures, title/duration drift and tiny frames."""
    template = PROTOCOL_TEMPLATES["instant_calm"]
    with pytest.raises(ProgrammeVideoPlanError, match="no reviewed video figure"):
        build_programme_video_plan(
            slug="new-offer", title=template.name, minutes=10, template=template
        )
    original = FIGURE_BY_SLUG["instant-calm"]
    try:
        FIGURE_BY_SLUG["instant-calm"] = "chladni"
        with pytest.raises(ProgrammeVideoPlanError, match="no deliverable"):
            build_programme_video_plan(
                slug="instant-calm", title=template.name, minutes=10, template=template
            )
    finally:
        FIGURE_BY_SLUG["instant-calm"] = original
    with pytest.raises(ProgrammeVideoPlanError, match="title"):
        build_programme_video_plan(
            slug="instant-calm", title="Wrong", minutes=10, template=template
        )
    with pytest.raises(ProgrammeVideoPlanError, match="duration"):
        build_programme_video_plan(
            slug="instant-calm", title=template.name, minutes=11, template=template
        )
    with pytest.raises(ProgrammeVideoPlanError, match="duration"):
        build_programme_video_plan(
            slug="instant-calm", title=template.name, minutes=0, template=template
        )
    with pytest.raises(ProgrammeVideoPlanError, match="dimensions"):
        build_programme_video_plan(
            slug="instant-calm", title=template.name, minutes=10, template=template, width=32
        )


def test_visual_frame_uses_position_not_a_full_field_brightness_pulse() -> None:
    """Confirm visual frames evolve spatially without pulsing luminance or clipping red."""
    pair = visual_field("faraday", 160, 90)
    first = render_programme_frame(pair, "faraday", 0.0)
    moved = render_programme_frame(pair, "faraday", np.pi / 3.0)

    assert first.shape == (90, 160, 3)
    assert first.dtype == np.uint8
    assert not np.array_equal(first, moved)
    assert abs(float(first.mean()) - float(moved.mean())) < 1.0
    assert float(np.mean(first[:, :, 0] >= 204)) == 0.0
    with pytest.raises(ProgrammeVideoVisualError, match="palette"):
        visual_field("chladni", 160, 90)
    with pytest.raises(ProgrammeVideoVisualError, match="64 pixels"):
        visual_field("faraday", 32, 90)
    with pytest.raises(ProgrammeVideoVisualError, match="palette"):
        render_programme_frame(pair, "chladni", 0.0)
