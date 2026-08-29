# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Preview builder tests
"""That a preview describes the phase it claims, and that building one is safe.

The second half of that sentence is here because it was not true. The first
version of the builder wrote every preview to its published path and deleted it
again when asked for a dry run, so the first ``--dry-run`` destroyed all fifteen
published files. These tests pin the invariant that was violated.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from tools.build_offer_previews import (
    ASSET_DIR,
    PreviewError,
    build,
    load_offers,
    main_phase_excerpt,
)

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is required to encode a preview"
)


def one_offer() -> dict[str, object]:
    """Return a single offer to exercise the builder with."""

    return next(offer for offer in load_offers() if offer["slug"] == "instant-calm")


# --- the excerpt must describe the phase it is taken from ---------------------


def test_the_excerpt_is_the_main_phase_not_the_opening() -> None:
    """The offer advertises the main phase, so that is what a preview must be."""

    excerpt = main_phase_excerpt(one_offer())
    assert excerpt.phase_name == "Stabilization"
    assert excerpt.offset_minutes > 0, "the main phase is not where the session starts"
    assert excerpt.beat_hz == 10.0


def test_an_offer_that_has_drifted_from_its_template_is_refused() -> None:
    """If the catalogue and the engine disagree, no preview is produced."""

    drifted = dict(one_offer())
    drifted["beat_hz"] = 9.0
    with pytest.raises(PreviewError, match="beat"):
        main_phase_excerpt(drifted)


def test_an_offer_with_no_matching_template_is_refused() -> None:
    unknown = dict(one_offer())
    unknown["name"] = "No Such Programme"
    with pytest.raises(PreviewError, match="expected one template"):
        main_phase_excerpt(unknown)


# --- building must not touch anything it was not given ------------------------


def test_building_writes_only_into_the_directory_it_was_given(tmp_path: Path) -> None:
    """The regression guard: a build must never reach the published directory.

    A dry run passes a temporary directory. If the builder ignores it and writes
    to ``ASSET_DIR`` anyway — as it once did — the published previews are at the
    mercy of any verification run.
    """

    published_before = sorted(p.name for p in ASSET_DIR.glob("*.mp3"))
    offer = one_offer()

    entry = build(main_phase_excerpt(offer), offer, destination_dir=tmp_path)

    written = sorted(p.name for p in tmp_path.glob("*.mp3"))
    assert written == ["instant-calm-main-30s.mp3"]
    assert sorted(p.name for p in ASSET_DIR.glob("*.mp3")) == published_before
    assert entry["measured_beat_hz"] == pytest.approx(10.0, abs=0.01)


def test_the_measured_beat_is_recovered_from_the_encoded_file(tmp_path: Path) -> None:
    """The gate that matters: the beat is read back out of the MP3, not assumed."""

    offer = one_offer()
    entry = build(main_phase_excerpt(offer), offer, destination_dir=tmp_path)
    assert abs(float(entry["measured_beat_hz"]) - float(entry["beat_hz"])) <= 0.01
    assert 0.0 < float(entry["decoded_peak"]) <= 0.99
    assert len(str(entry["sha256"])) == 64
