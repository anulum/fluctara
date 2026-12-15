# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test AdvancedAI ORM
"""Unit tests for the persistent ORMModelStore.

Relocated from the dissolved test_orm_batch4.py bucket (the only cover of this ORM
engine — there was no test_advancedai_orm.py) and extended to exercise the reader
methods the bucket left untested (get_training_run, list_model_configs).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.advancedai.orm_models import ORMModelStore
from fluctara.db.models import Base
from tests.orm_session_support import owned_session
from tests.unit._optional import must


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def test_advancedai_training_run() -> None:
    db = _db()
    eng = ORMModelStore(db=db)
    r = eng.log_training_run("predictor_v2", 50, metrics={"loss": 0.03}, user_id="u1")
    eng.log_training_run("predictor_v2", 20, metrics={"loss": 0.05}, user_id="u2")
    assert r["model_name"] == "predictor_v2"
    assert r["epochs"] == 50
    assert len(eng.list_training_runs()) == 2
    assert len(eng.list_training_runs(user_id="u1")) == 1
    assert eng.list_training_runs(user_id="u1")[0]["run_id"] == r["run_id"]
    db.close()


def test_advancedai_get_training_run() -> None:
    db = _db()
    eng = ORMModelStore(db=db)
    r = eng.log_training_run("predictor_v3", 10)
    run_id = must(r.get("run_id") or r.get("id"))
    loaded = eng.get_training_run(run_id)
    assert loaded is not None
    assert eng.get_training_run("no-such-run") is None
    db.close()


def test_advancedai_model_config() -> None:
    db = _db()
    eng = ORMModelStore(db=db)
    c = eng.save_model_config("predictor", "2.0", {"layers": 3, "units": 128})
    assert c["name"] == "predictor"
    cid = must(c.get("config_id") or c.get("id"))
    loaded = eng.get_model_config(cid)
    assert loaded is not None
    db.close()


def test_advancedai_list_model_configs() -> None:
    db = _db()
    eng = ORMModelStore(db=db)
    eng.save_model_config("predictor", "1.0", {"layers": 2})
    eng.save_model_config("classifier", "1.0", {"layers": 4})
    configs = eng.list_model_configs()
    assert len(configs) == 2
    db.close()
