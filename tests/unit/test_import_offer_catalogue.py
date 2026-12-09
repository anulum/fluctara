# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production offer catalogue importer tests
"""Exact-source, replay, drift, and executable checks for catalogue import."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from tools import import_offer_catalogue as catalogue

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    ProgrammeAssetRecord,
    ProgrammeRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE_PATHS = (
    ROOT / "operations/catalogue/build_offers.json",
    ROOT / "operations/catalogue/offer_phase_plans.json",
    ROOT / "operations/catalogue/offer_assets.json",
    ROOT / "operations/catalogue/offer_skus.json",
)


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        yield session


def _documents() -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in SOURCE_PATHS]


def _write_documents(tmp_path: Path, documents: list[dict[str, Any]]) -> tuple[Path, ...]:
    paths = tuple(tmp_path / f"source-{index}.json" for index in range(4))
    for path, document in zip(paths, documents, strict=True):
        path.write_text(json.dumps(document), encoding="utf-8")
    return paths


def _seed(db: Session) -> tuple[catalogue.OfferUnit, ...]:
    units = catalogue.load_units()
    catalogue.import_units(db, "fluctara", "release:test", units)
    return units


def test_load_import_verify_and_replay(db: Session) -> None:
    units = catalogue.load_units()
    assert len(units) == 15
    assert sum(len(unit.assets) for unit in units) == 60
    assert sum(len(unit.skus) for unit in units) == 30
    assert units == tuple(sorted(units, key=lambda unit: unit.programme_id))

    catalogue.import_units(db, "fluctara", "release:test", units)
    catalogue.import_units(db, "fluctara", "release:test", units)
    assert catalogue.verify_units(db, "fluctara", units) == {
        "programmes": 15,
        "assets": 60,
        "skus": 30,
    }


@pytest.mark.parametrize("contents", ("not-json", "[]"))
def test_load_rejects_unreadable_documents(tmp_path: Path, contents: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(catalogue.CatalogueImportError, match="cannot read|must contain"):
        catalogue._load(path)


def test_load_rejects_missing_document(tmp_path: Path) -> None:
    with pytest.raises(catalogue.CatalogueImportError, match="cannot read"):
        catalogue._load(tmp_path / "missing.json")


Mutator = Callable[[list[dict[str, Any]]], None]


def _wrong_schema(documents: list[dict[str, Any]]) -> None:
    documents[0]["schema_id"] = "wrong"


def _invalid_offers(documents: list[dict[str, Any]]) -> None:
    documents[0]["offers"] = {}


def _invalid_plans(documents: list[dict[str, Any]]) -> None:
    documents[1]["plans"] = []


def _invalid_assets(documents: list[dict[str, Any]]) -> None:
    documents[2]["assets"] = {}


def _invalid_skus(documents: list[dict[str, Any]]) -> None:
    documents[3]["skus"] = {}


def _invalid_offer_entry(documents: list[dict[str, Any]]) -> None:
    documents[0]["offers"][0] = "bad"


def _missing_offer_slug(documents: list[dict[str, Any]]) -> None:
    documents[0]["offers"][0].pop("slug")


def _missing_plan(documents: list[dict[str, Any]]) -> None:
    documents[1]["plans"].pop(documents[0]["offers"][0]["slug"])


def _invalid_plan(documents: list[dict[str, Any]]) -> None:
    documents[1]["plans"][documents[0]["offers"][0]["slug"]] = []


def _missing_template(documents: list[dict[str, Any]]) -> None:
    documents[1]["plans"][documents[0]["offers"][0]["slug"]].pop("template_id")


def _wrong_record_count(documents: list[dict[str, Any]]) -> None:
    documents[2]["assets"].pop()


def _multiple_versions(documents: list[dict[str, Any]]) -> None:
    programme_id = documents[1]["plans"][documents[0]["offers"][0]["slug"]]["template_id"]
    next(asset for asset in documents[2]["assets"] if asset["programme_id"] == programme_id)[
        "version"
    ] = "other"


def _entitlement_mismatch(documents: list[dict[str, Any]]) -> None:
    documents[3]["skus"][0]["entitles"] = ["other"]


def _non_string_asset_identity(documents: list[dict[str, Any]]) -> None:
    asset = documents[2]["assets"][0]
    old_id = asset["asset_id"]
    asset["asset_id"] = 7
    for sku in documents[3]["skus"]:
        sku["entitles"] = [7 if item == old_id else item for item in sku["entitles"]]


def _orphan_asset(documents: list[dict[str, Any]]) -> None:
    orphan = dict(documents[2]["assets"][0])
    orphan.update(asset_id="orphan-asset", programme_id="orphan-programme")
    documents[2]["assets"].append(orphan)


@pytest.mark.parametrize(
    ("mutate", "message"),
    (
        (_wrong_schema, "schema mismatch"),
        (_invalid_offers, "offer or phase-plan"),
        (_invalid_plans, "offer or phase-plan"),
        (_invalid_assets, "asset or SKU"),
        (_invalid_skus, "asset or SKU"),
        (_invalid_offer_entry, "offer entry"),
        (_missing_offer_slug, "offer entry"),
        (_missing_plan, "phase plan is missing"),
        (_invalid_plan, "phase plan is missing"),
        (_missing_template, "phase plan is missing"),
        (_wrong_record_count, "expected four assets"),
        (_multiple_versions, "expected four assets"),
        (_entitlement_mismatch, "does not match"),
        (_non_string_asset_identity, "does not match"),
        (_orphan_asset, "orphaned or missing"),
    ),
)
def test_load_rejects_projection_drift(
    tmp_path: Path,
    mutate: Mutator,
    message: str,
) -> None:
    documents = _documents()
    mutate(documents)
    with pytest.raises(catalogue.CatalogueImportError, match=message):
        catalogue.load_units(*_write_documents(tmp_path, documents))


def test_verify_rejects_programme_set_drift(db: Session) -> None:
    units = _seed(db)
    with pytest.raises(catalogue.CatalogueImportError, match="programme set"):
        catalogue.verify_units(db, "another-owner", units)


def test_verify_rejects_programme_identity_drift(db: Session) -> None:
    units = _seed(db)
    row = db.query(ProgrammeRecord).first()
    assert row is not None
    row.title = "Changed"
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="programme identity"):
        catalogue.verify_units(db, "fluctara", units)


def test_verify_rejects_inactive_version(db: Session) -> None:
    units = _seed(db)
    row = (
        db.query(ProgrammeVersionStateRecord)
        .filter(ProgrammeVersionStateRecord.state_revision == 2)
        .first()
    )
    assert row is not None
    row.lifecycle = "withdrawn"
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="not active"):
        catalogue.verify_units(db, "fluctara", units)


def test_verify_rejects_asset_identity_drift(db: Session) -> None:
    units = _seed(db)
    db.delete(db.query(ProgrammeAssetRecord).first())
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="asset identity"):
        catalogue.verify_units(db, "fluctara", units)


def test_verify_rejects_asset_metadata_drift(db: Session) -> None:
    units = _seed(db)
    row = db.query(ProgrammeAssetRecord).first()
    assert row is not None
    value = json.loads(row.asset_json)
    value["byte_length"] += 1
    row.asset_json = json.dumps(value)
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="asset metadata"):
        catalogue.verify_units(db, "fluctara", units)


def test_verify_rejects_sku_identity_drift(db: Session) -> None:
    units = _seed(db)
    db.delete(db.query(ProgrammeSkuRecord).first())
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="SKU identity"):
        catalogue.verify_units(db, "fluctara", units)


def test_verify_rejects_sku_metadata_drift(db: Session) -> None:
    units = _seed(db)
    row = db.query(ProgrammeSkuRecord).first()
    assert row is not None
    value = json.loads(row.sku_json)
    value["unit_amount_minor"] += 1
    row.sku_json = json.dumps(value)
    db.commit()
    with pytest.raises(catalogue.CatalogueImportError, match="SKU metadata"):
        catalogue.verify_units(db, "fluctara", units)


def test_main_imports_and_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Any,
) -> None:
    database_url = sqlite_url_for_path(tmp_path / "catalogue.db")
    monkeypatch.setattr(
        sys,
        "argv",
        ["import_offer_catalogue.py", "--database-url", database_url, "--owner-id", "fluctara"],
    )
    assert catalogue.main() == 0
    assert json.loads(capsys.readouterr().out) == {
        "assets": 60,
        "programmes": 15,
        "skus": 30,
        "status": "pass",
    }
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--check"])
    assert catalogue.main() == 0


def test_main_requires_database_and_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["import_offer_catalogue.py"])
    with pytest.raises(SystemExit, match="2"):
        catalogue.main()
