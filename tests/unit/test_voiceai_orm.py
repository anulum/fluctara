# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test VoiceAI ORM
"""Unit tests for the persistent ORMVoiceAIEngine.

Relocated from the dissolved test_orm_batch5.py bucket (the only cover of this ORM
engine — there was no test_voiceai_orm.py) and extended to cover list_soundscapes
and delete_soundscape.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.voiceai.orm_engine import ORMVoiceAIEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_voiceai_soundscape():
    eng = ORMVoiceAIEngine(db=_db())
    s = eng.create_soundscape("Rain Forest", layers=["rain", "birds"])
    assert s["name"] == "Rain Forest"
    sid = s.get("soundscape_id") or s.get("id")
    loaded = eng.get_soundscape(sid)
    assert loaded is not None


def test_voiceai_analysis():
    eng = ORMVoiceAIEngine(db=_db())
    a = eng.create_analysis("u1", "rec_1", results={"stress": 0.3})
    assert a is not None
    aid = a.get("analysis_id") or a.get("id")
    loaded = eng.get_analysis(aid)
    assert loaded is not None


def test_voiceai_list_and_delete_soundscape():
    eng = ORMVoiceAIEngine(db=_db())
    s = eng.create_soundscape("Ocean", layers=["waves"])
    sid = s.get("soundscape_id") or s.get("id")
    assert len(eng.list_soundscapes()) == 1
    assert eng.delete_soundscape(sid) is True
    assert eng.delete_soundscape(sid) is False
