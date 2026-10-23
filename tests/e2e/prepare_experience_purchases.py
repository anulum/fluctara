# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Original local purchase transitions for real companion browser tests
"""Prepare isolated claimed purchases without a payment provider or outbound mail.

Only the disposable browser runtime publishes the database-state path. Metadata
does not contain tokens or a storage key. Original commerce transitions create
the rows; no entitlement or response is substituted. Role bytes are metadata-only
fixture provenance and never represent a codec qualification or paid download.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.commerce.purchase_access import PurchaseAccessService
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.contracts.workspace_reference import Identifier
from fluctara.db.orm.base import Base
from fluctara.db.orm.programmes import (
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore


class Options(argparse.Namespace):
    """Native CLI options for one explicitly owned disposable fixture database."""

    state: Path
    owner: str
    count: int


def fixture_catalogue(db: Session, now: datetime) -> ProgrammeAsset:
    """Retain one strict synthetic catalogue version for original paid-purchase transitions."""
    from tests.unit.test_purchase_access import ASSET_ID, MERCHANT, SKU_ID

    existing = db.scalar(
        select(ProgrammeAssetRecord).where(
            ProgrammeAssetRecord.owner_id == MERCHANT, ProgrammeAssetRecord.asset_id == ASSET_ID
        )
    )
    if existing is not None:
        return ProgrammeAsset.model_validate_json(existing.asset_json)
    sku = ProgrammeSku(
        sku_id=SKU_ID,
        programme_id="programme-focus",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=now,
    )
    data = b"isolated metadata-only purchase provenance"
    asset = ProgrammeAsset(
        asset_id=ASSET_ID,
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256=hashlib.sha256(data).hexdigest(),
        media_type="audio/flac",
        byte_length=len(data),
        created_at=now,
    )
    db.add_all(
        [
            ProgrammeSkuRecord(
                owner_id=MERCHANT,
                sku_id=SKU_ID,
                programme_id=sku.programme_id,
                version=sku.version,
                sku_json=sku.model_dump_json(),
                created_at=now,
            ),
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=ASSET_ID,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=asset.artifact_sha256,
                created_at=now,
            ),
            ProgrammeVersionStateRecord(
                owner_id=MERCHANT,
                programme_id=sku.programme_id,
                version=sku.version,
                state_revision=1,
                lifecycle="active",
                reason="isolated browser fixture",
                changed_at=now,
            ),
        ]
    )
    db.commit()
    return asset


def main() -> None:
    """Commit genuine isolated local purchase/claim events and report only their count."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.unit.test_experience_rights import claim_purchase
    from tests.unit.test_purchase_access import TOKEN_KEY, Clock, PurchaseHarness

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--count", type=int, choices=range(1, 34), required=True)
    options = Options()
    parser.parse_args(namespace=options)
    state: object = json.loads(options.state.read_text())
    assert isinstance(state, dict)
    database_url: object = state.get("database_url")
    assert isinstance(database_url, str) and database_url.startswith("sqlite:///")
    owner = TypeAdapter(Identifier).validate_python(options.owner, strict=True)
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as db:
            clock = Clock(value=datetime.now(UTC))
            asset = fixture_catalogue(db, clock())
            store = CommerceStore(db, token_key=TOKEN_KEY, now=clock)
            mail = SQLiteMailStore(":memory:")
            service = PurchaseAccessService(
                db,
                store=store,
                token_key=TOKEN_KEY,
                mail_store=mail,
                mail_service=MailService(mail),
                access_base_url="https://fluctara.test/purchase/access/",
                now=clock,
            )
            purchase = PurchaseHarness(db, store, service, mail, clock, asset)
            batch = uuid4().hex
            for index in range(options.count):
                claim_purchase(purchase, f"browser-{batch}-{index}", owner=owner)
            print(json.dumps({"created": options.count}))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
