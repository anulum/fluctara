<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Audiovisual Film Timeline Finite and Boolean Validation
-->

# Fixed (2026-12-13 — Audiovisual film timeline finite and boolean validation)

- Hardened `src/fluctara/audiovisual/film_timeline.py` so `CaptionCue`, `FilmProfile`, `four_oscillator_profile()`, `app_trailer_profile()`, `coherence_control()`, `order_parameter()`, `oscillator_frame()`, and `srt_timestamp()` fail closed with `TimelineError` on booleans, non-integer dimensions/frame rates/indices, non-finite (`NaN`/`inf`) floats, zero/negative film durations, non-boolean orientation flags, and non-tuple or non-`CaptionCue` caption collections.
- Completed remaining docstrings across `fluctara.audiovisual.film_timeline`, `tests/unit/test_programme_video_audio.py`, `tests/unit/test_programme_video_manifest.py`, and `tests/unit/test_programme_video_plan_visuals.py` at 100% dual-environment statement and branch coverage, and documented channel film timelines with Sphinx `automodule` coverage in parity across `docs/manual/operations/public-storefront.md` and `docs/sphinx/operations/public-storefront.rst`.
