<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Changelog fragment for audiovisual subprocess timeout and zero-mock tests
-->

# Fixed (2026-12-14 — Audiovisual encoder timeout and subprocess tests)

- Wait on `encode_phase_cycle` with a validated positive finite `timeout_seconds` deadline before reading diagnostic `stderr` so stalled encoders cannot block indefinitely while holding `stderr` open, while preserving `close_process_pipes` cleanup and child reaping across broken pipes, partial scans, and timeouts.
- Replaced patched subprocess stubs in `tests/unit/test_programme_video_media.py` with real executable subprocess boundary, small-frame dead-encoder, and file-descriptor leak checks, completed audiovisual media docstrings, and documented audiovisual subprocess transport in `docs/manual/api/programmes.md` and `docs/sphinx/api/programmes.rst`.
