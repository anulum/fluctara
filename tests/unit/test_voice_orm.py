# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Voice ORM
"""Tests for the persistence-backed voice engine.

Covers recording creation, lookup with the not-found return, per-user listing
and deletion, and analysis creation and lookup with the not-found return. Uses
the in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.voice.orm_recordings import ORMVoiceRecordingStore


def _eng() -> ORMVoiceRecordingStore:
    return ORMVoiceRecordingStore(db=None)


class TestRecordings:
    def test_create_get_list_delete(self):
        eng = _eng()
        rec = eng.create_recording("u1", 12.5, format="flac")
        assert eng.get_recording(rec["recording_id"])["format"] == "flac"
        assert len(eng.list_recordings("u1")) == 1
        assert eng.delete_recording(rec["recording_id"]) is True
        assert eng.get_recording(rec["recording_id"]) is None

    def test_get_missing(self):
        assert _eng().get_recording("nope") is None


class TestAnalyses:
    def test_create_and_get(self):
        eng = _eng()
        rec = eng.create_recording("u1", 10.0)
        analysis = eng.create_analysis(rec["recording_id"], {"jitter": 0.02})
        assert eng.get_analysis(analysis["analysis_id"])["metrics"]["jitter"] == 0.02

    def test_get_missing(self):
        assert _eng().get_analysis("nope") is None
