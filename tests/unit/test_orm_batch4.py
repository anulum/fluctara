# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Batch 4 ORM engines: advancedai, enterprise, federated, multitenant, sdk."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.advancedai.orm_engine import ORMAdvancedAIEngine
from fluctara.db.models import Base
from fluctara.enterprise.orm_engine import ORMEnterpriseEngine
from fluctara.federated.orm_engine import ORMFederatedEngine
from fluctara.multitenant.orm_engine import ORMMultitenantEngine
from fluctara.sdk.orm_engine import ORMSDKEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- AdvancedAI ---


def test_advancedai_training_run():
    db = _db()
    eng = ORMAdvancedAIEngine(db=db)
    r = eng.log_training_run("predictor_v2", 50, metrics={"loss": 0.03})
    assert r["model_name"] == "predictor_v2"
    assert r["epochs"] == 50
    runs = eng.list_training_runs()
    assert len(runs) == 1
    db.close()


def test_advancedai_model_config():
    db = _db()
    eng = ORMAdvancedAIEngine(db=db)
    c = eng.save_model_config("predictor", "2.0", {"layers": 3, "units": 128})
    assert c["name"] == "predictor"
    cid = c.get("config_id") or c.get("id")
    loaded = eng.get_model_config(cid)
    assert loaded is not None
    db.close()


# --- Enterprise ---


def test_enterprise_organization():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    o = eng.create_organization("Anulum", "u1", plan="pro")
    assert o["name"] == "Anulum"
    oid = o.get("org_id") or o.get("id")
    loaded = eng.get_organization(oid)
    assert loaded is not None
    db.close()


def test_enterprise_license():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    o = eng.create_organization("Org A", "u1")
    oid = o.get("org_id") or o.get("id")
    lic = eng.issue_license(oid, "enterprise", seats=50)
    assert lic["seats"] == 50
    db.close()


def test_enterprise_usage():
    db = _db()
    eng = ORMEnterpriseEngine(db=db)
    u = eng.record_usage("org1", "api_calls", 1500.0)
    assert u["metric"] == "api_calls"
    assert len(eng.list_usage()) == 1
    db.close()


# --- Federated ---


def test_federated_register_node():
    db = _db()
    eng = ORMFederatedEngine(db=db)
    n = eng.register_node("192.168.1.100:8000", label="EU-West")
    assert n["address"] == "192.168.1.100:8000"
    nid = n.get("node_id") or n.get("id")
    loaded = eng.get_node(nid)
    assert loaded is not None
    db.close()


def test_federated_sync():
    db = _db()
    eng = ORMFederatedEngine(db=db)
    s = eng.record_sync("node_a", "node_b", 1000)
    assert s["records_synced"] == 1000
    syncs = eng.list_syncs()
    assert len(syncs) == 1
    db.close()


def test_federated_deactivate():
    db = _db()
    eng = ORMFederatedEngine(db=db)
    n = eng.register_node("10.0.0.1:8000")
    nid = n.get("node_id") or n.get("id")
    result = eng.deactivate_node(nid)
    assert result is not None
    db.close()


# --- Multitenant ---


def test_multitenant_create_tenant():
    db = _db()
    eng = ORMMultitenantEngine(db=db)
    t = eng.create_tenant("Clinic Alpha", "u1")
    assert t["name"] == "Clinic Alpha"
    db.close()


def test_multitenant_member():
    db = _db()
    eng = ORMMultitenantEngine(db=db)
    t = eng.create_tenant("Clinic B", "u1")
    tid = t.get("tenant_id") or t.get("id")
    m = eng.add_member(tid, "u2", role="admin")
    assert m["role"] == "admin"
    db.close()


def test_multitenant_config():
    db = _db()
    eng = ORMMultitenantEngine(db=db)
    t = eng.create_tenant("Clinic C", "u1")
    tid = t.get("tenant_id") or t.get("id")
    eng.set_tenant_config(tid, {"branding": "blue", "max_users": 100})
    cfg = eng.get_tenant_config(tid)
    assert cfg is not None
    db.close()


# --- SDK ---


def test_sdk_create_api_key():
    db = _db()
    eng = ORMSDKEngine(db=db)
    k = eng.create_api_key("u1", label="test-key", scopes=["read", "write"])
    assert k.get("scopes") == ["read", "write"] or k.get("label") == "test-key"
    db.close()


def test_sdk_list_keys():
    db = _db()
    eng = ORMSDKEngine(db=db)
    eng.create_api_key("u1", label="k1")
    eng.create_api_key("u1", label="k2")
    keys = eng.list_api_keys("u1")
    assert len(keys) == 2
    db.close()


def test_sdk_revoke_key():
    db = _db()
    eng = ORMSDKEngine(db=db)
    k = eng.create_api_key("u1", label="temp")
    kid = k.get("key_id") or k.get("id")
    result = eng.revoke_api_key(kid)
    assert result is not None
    db.close()


def test_sdk_usage_log():
    db = _db()
    eng = ORMSDKEngine(db=db)
    k = eng.create_api_key("u1")
    kid = k.get("key_id") or k.get("id")
    log = eng.log_usage(kid, "/api/v1/sessions", 200)
    assert log["endpoint"] == "/api/v1/sessions"
    logs = eng.list_usage_logs()
    assert len(logs) == 1
    db.close()
