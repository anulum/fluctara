# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Batch 5 ORM engines: remaining 15 modules."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.expansion.orm_engine import ORMExpansionEngine
from fluctara.fnirs.orm_engine import ORMFNIRSEngine
from fluctara.globalexp.orm_engine import ORMGlobalExpEngine
from fluctara.hardwarev2.orm_engine import ORMHardwareV2Engine
from fluctara.hub.orm_engine import ORMHubEngine
from fluctara.i18n.orm_engine import ORMI18nEngine
from fluctara.immersive.orm_engine import ORMImmersiveEngine
from fluctara.mobile.orm_engine import ORMMobileEngine
from fluctara.protocolgen.orm_engine import ORMProtocolGenEngine
from fluctara.temporal.orm_engine import ORMTemporalEngine
from fluctara.therapy.orm_engine import ORMTherapyEngine
from fluctara.voice.orm_engine import ORMVoiceEngine
from fluctara.voiceai.orm_engine import ORMVoiceAIEngine
from fluctara.webxr.orm_engine import ORMWebXREngine
from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- Expansion ---


def test_expansion_pack():
    eng = ORMExpansionEngine(db=_db())
    p = eng.create_pack("Deep Sleep Pack", "1.0")
    assert p["name"] == "Deep Sleep Pack"
    assert len(eng.list_packs()) == 1


def test_expansion_install():
    eng = ORMExpansionEngine(db=_db())
    p = eng.create_pack("Focus", "1.0")
    pid = p.get("pack_id") or p.get("id")
    inst = eng.install_pack(pid, "u1")
    assert inst is not None
    assert len(eng.list_installations("u1")) == 1


# --- fNIRS ---


def test_fnirs_session():
    eng = ORMFNIRSEngine(db=_db())
    s = eng.start_session("u1", "muse_s")
    assert s.get("channels") == 8 or s.get("device_id") == "muse_s"
    sid = s.get("session_id") or s.get("id")
    ended = eng.end_session(sid)
    assert ended is not None


def test_fnirs_reading():
    eng = ORMFNIRSEngine(db=_db())
    s = eng.start_session("u1", "dev1")
    sid = s.get("session_id") or s.get("id")
    r = eng.store_reading(sid, channel=0, hbo=0.5, hbr=-0.2)
    assert r["hbo"] == 0.5


# --- GlobalExp ---


def test_globalexp_experience():
    eng = ORMGlobalExpEngine(db=_db())
    e = eng.create_experience("Sakura Meditation", "JP")
    assert e["name"] == "Sakura Meditation"
    eid = e.get("experience_id") or e.get("id")
    assert eng.delete_experience(eid) is True


def test_globalexp_translation():
    eng = ORMGlobalExpEngine(db=_db())
    e = eng.create_experience("Forest Bath", "JP")
    eid = e.get("experience_id") or e.get("id")
    t = eng.add_translation(eid, "ja", "森林浴")
    assert t["locale"] == "ja"


# --- HardwareV2 ---


def test_hardwarev2_device():
    eng = ORMHardwareV2Engine(db=_db())
    d = eng.register_device("u1", "Muse S", serial="ABC123")
    assert d["model"] == "Muse S"
    did = d.get("device_id") or d.get("id")
    loaded = eng.get_device(did)
    assert loaded is not None


def test_hardwarev2_calibrate():
    eng = ORMHardwareV2Engine(db=_db())
    d = eng.register_device("u1", "Muse S")
    did = d.get("device_id") or d.get("id")
    cal = eng.calibrate(did, {"offset": 0.1})
    assert cal is not None


# --- Hub ---


def test_hub_create():
    eng = ORMHubEngine(db=_db())
    h = eng.create_hub("Home Hub", "u1")
    assert h["name"] == "Home Hub"
    hid = h.get("hub_id") or h.get("id")
    assert eng.delete_hub(hid) is True


def test_hub_connect():
    eng = ORMHubEngine(db=_db())
    h = eng.create_hub("Office", "u1")
    hid = h.get("hub_id") or h.get("id")
    c = eng.connect(hid, "dev1", user_id="u1")
    assert c is not None


# --- I18n ---


def test_i18n_locale():
    eng = ORMI18nEngine(db=_db())
    loc = eng.add_locale("sk", "Slovak")
    assert loc["code"] == "sk"
    loaded = eng.get_locale("sk")
    assert loaded is not None


def test_i18n_translation():
    eng = ORMI18nEngine(db=_db())
    eng.add_locale("sk", "Slovak")
    t = eng.set_translation("sk", "welcome", "Vitajte")
    assert t["value"] == "Vitajte"
    loaded = eng.get_translation("sk", "welcome")
    assert loaded is not None


# --- Immersive ---


def test_immersive_scene():
    eng = ORMImmersiveEngine(db=_db())
    s = eng.create_scene("Ocean Depths", scene_type="vr")
    assert s["name"] == "Ocean Depths"
    sid = s.get("scene_id") or s.get("id")
    loaded = eng.get_scene(sid)
    assert loaded is not None


def test_immersive_session():
    eng = ORMImmersiveEngine(db=_db())
    sc = eng.create_scene("Forest")
    scid = sc.get("scene_id") or sc.get("id")
    s = eng.start_session("u1", scid)
    sess_id = s.get("session_id") or s.get("id")
    ended = eng.end_session(sess_id)
    assert ended is not None


# --- Mobile ---


def test_mobile_device():
    eng = ORMMobileEngine(db=_db())
    d = eng.register_device("u1", "ios", model="iPhone 16")
    assert d.get("platform") == "ios"
    did = d.get("device_id") or d.get("id")
    loaded = eng.get_device(did)
    assert loaded is not None


def test_mobile_push_token():
    eng = ORMMobileEngine(db=_db())
    d = eng.register_device("u1", "android")
    did = d.get("device_id") or d.get("id")
    tok = eng.register_push_token("u1", did, "fcm_token_xyz")
    assert tok["token"] == "fcm_token_xyz"
    assert eng.revoke_push_token(did) is True


# --- ProtocolGen ---


def test_protocolgen_generate():
    eng = ORMProtocolGenEngine(db=_db())
    p = eng.generate_protocol("u1", "focus", duration_min=25.0)
    assert p["target"] == "focus"
    pid = p.get("protocol_id") or p.get("id")
    loaded = eng.get_protocol(pid)
    assert loaded is not None


def test_protocolgen_delete():
    eng = ORMProtocolGenEngine(db=_db())
    p = eng.generate_protocol("u1", "sleep")
    pid = p.get("protocol_id") or p.get("id")
    assert eng.delete_protocol(pid) is True


# --- Temporal ---


def test_temporal_timeline():
    eng = ORMTemporalEngine(db=_db())
    t = eng.create_timeline("u1", "Session History")
    assert t["name"] == "Session History"
    tid = t.get("timeline_id") or t.get("id")
    loaded = eng.get_timeline(tid)
    assert loaded is not None


def test_temporal_event():
    eng = ORMTemporalEngine(db=_db())
    t = eng.create_timeline("u1", "Events")
    tid = t.get("timeline_id") or t.get("id")
    e = eng.add_event(tid, "Session Started")
    assert e["label"] == "Session Started"


# --- Voice ---


def test_voice_recording():
    eng = ORMVoiceEngine(db=_db())
    r = eng.create_recording("u1", 30.0, format="wav")
    assert r["duration_sec"] == 30.0
    rid = r.get("recording_id") or r.get("id")
    loaded = eng.get_recording(rid)
    assert loaded is not None


def test_voice_analysis():
    eng = ORMVoiceEngine(db=_db())
    r = eng.create_recording("u1", 10.0)
    rid = r.get("recording_id") or r.get("id")
    a = eng.create_analysis(rid, metrics={"jitter": 0.02})
    assert a is not None


# --- WebXR ---


def test_webxr_room():
    eng = ORMWebXREngine(db=_db())
    r = eng.create_room("Meditation Room", "u1", max_users=5)
    assert r["name"] == "Meditation Room"
    rid = r.get("room_id") or r.get("id")
    assert eng.delete_room(rid) is True


def test_webxr_session():
    eng = ORMWebXREngine(db=_db())
    r = eng.create_room("VR Lab", "u1")
    rid = r.get("room_id") or r.get("id")
    s = eng.start_session(rid, "u1")
    sid = s.get("session_id") or s.get("id")
    ended = eng.end_session(sid)
    assert ended is not None


# --- WellnessAI ---


def test_wellnessai_record():
    eng = ORMWellnessAIEngine(db=_db())
    r = eng.create_record("u1", "stress", 0.7, notes="Work deadline")
    assert r["value"] == 0.7
    records = eng.list_records("u1")
    assert len(records) == 1


def test_wellnessai_recommendation():
    eng = ORMWellnessAIEngine(db=_db())
    rec = eng.create_recommendation("u1", "Try breathing exercises")
    assert rec["title"] == "Try breathing exercises"
    recs = eng.list_recommendations("u1")
    assert len(recs) == 1


# --- VoiceAI ---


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


# --- Therapy ---


def test_therapy_session():
    eng = ORMTherapyEngine(db=_db())
    s = eng.create_session("u1", protocol_id="cbt", duration_min=45.0)
    assert s is not None
    sid = s.get("session_id") or s.get("id")
    completed = eng.complete_session(sid)
    assert completed is not None


def test_therapy_mood():
    eng = ORMTherapyEngine(db=_db())
    m = eng.log_mood("u1", 7.0, notes="Feeling good")
    assert m["score"] == 7.0
    moods = eng.list_mood_logs("u1")
    assert len(moods) == 1
