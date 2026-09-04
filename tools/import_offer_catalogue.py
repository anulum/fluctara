# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Production offer catalogue importer
"""Import the reviewed pre-generated offer catalogue through domain stores."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from fluctara.contracts.programme_catalogue import (
    EvidenceCeiling,
    ProgrammeAssetCreate,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeSkuCreate,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
    TaxBehaviour,
)
from fluctara.db.engine import get_session, init_db
from fluctara.programmes.store import ProgrammeStore

ROOT = Path(__file__).resolve().parents[1]
OFFERS = ROOT / "operations/catalogue/build_offers.json"
PLANS = ROOT / "operations/catalogue/offer_phase_plans.json"
ASSETS = ROOT / "operations/catalogue/offer_assets.json"
SKUS = ROOT / "operations/catalogue/offer_skus.json"


class CatalogueImportError(RuntimeError):
    """The reviewed offer files do not form one exact importable catalogue."""


@dataclass(frozen=True)
class OfferUnit:
    """One programme version and its complete commercial asset set."""

    slug: str
    programme_id: str
    version: str
    name: str
    description: str
    assets: tuple[dict[str, Any], ...]
    skus: tuple[dict[str, Any], ...]


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogueImportError(f"cannot read {path}") from exc
    if not isinstance(value, dict):
        raise CatalogueImportError(f"{path} must contain an object")
    return value


def load_units(
    offers_path: Path = OFFERS,
    plans_path: Path = PLANS,
    assets_path: Path = ASSETS,
    skus_path: Path = SKUS,
) -> tuple[OfferUnit, ...]:
    """Validate and join the four reviewed catalogue projections."""

    offers_doc, plans_doc = _load(offers_path), _load(plans_path)
    assets_doc, skus_doc = _load(assets_path), _load(skus_path)
    expected = {
        offers_doc.get("schema_id"): "fluctara.public-build-offers.v1",
        plans_doc.get("schema_id"): "fluctara.public-offer-phase-plans.v1",
        assets_doc.get("schema_id"): "fluctara.public-offer-assets.v1",
        skus_doc.get("schema_id"): "fluctara.public-offer-skus.v2",
    }
    if any(actual != wanted for actual, wanted in expected.items()):
        raise CatalogueImportError("catalogue schema mismatch")
    offers, plans = offers_doc.get("offers"), plans_doc.get("plans")
    assets, skus = assets_doc.get("assets"), skus_doc.get("skus")
    if not isinstance(offers, list) or not isinstance(plans, dict):
        raise CatalogueImportError("offer or phase-plan collection is invalid")
    if not isinstance(assets, list) or not isinstance(skus, list):
        raise CatalogueImportError("asset or SKU collection is invalid")

    units: list[OfferUnit] = []
    consumed_assets: set[str] = set()
    consumed_skus: set[str] = set()
    for offer in offers:
        if not isinstance(offer, dict) or not isinstance(offer.get("slug"), str):
            raise CatalogueImportError("offer entry is invalid")
        slug = offer["slug"]
        plan = plans.get(slug)
        if not isinstance(plan, dict) or not isinstance(plan.get("template_id"), str):
            raise CatalogueImportError(f"{slug}: phase plan is missing")
        programme_id = plan["template_id"]
        programme_assets = tuple(
            sorted(
                (item for item in assets if item.get("programme_id") == programme_id),
                key=lambda item: str(item.get("asset_id")),
            )
        )
        programme_skus = tuple(
            sorted(
                (item for item in skus if item.get("slug") == slug),
                key=lambda item: str(item.get("sku_id")),
            )
        )
        versions = {item.get("version") for item in programme_assets}
        entitled = {asset_id for item in programme_skus for asset_id in item.get("entitles", [])}
        asset_ids = {item.get("asset_id") for item in programme_assets}
        if len(programme_assets) != 4 or len(programme_skus) != 2 or len(versions) != 1:
            raise CatalogueImportError(f"{slug}: expected four assets, two SKU and one version")
        if entitled != asset_ids or any(not isinstance(value, str) for value in asset_ids):
            raise CatalogueImportError(
                f"{slug}: sellable asset set does not match SKU entitlements"
            )
        consumed_assets.update(asset_ids)
        consumed_skus.update(str(item["sku_id"]) for item in programme_skus)
        units.append(
            OfferUnit(
                slug=slug,
                programme_id=programme_id,
                version=str(next(iter(versions))),
                name=str(offer["name"]),
                description=(
                    f"Pre-generated {int(offer['minutes'])}-minute Fluctara programme for "
                    f"{offer['category']}. Headphones recommended. Personal wellness use; "
                    "not medical care."
                ),
                assets=programme_assets,
                skus=programme_skus,
            )
        )
    if len(units) != 15 or len(consumed_assets) != len(assets) or len(consumed_skus) != len(skus):
        raise CatalogueImportError("catalogue contains orphaned or missing records")
    return tuple(sorted(units, key=lambda unit: unit.programme_id))


def import_units(
    db: Session,
    owner_id: str,
    operator_id: str,
    units: tuple[OfferUnit, ...],
) -> None:
    """Replay-safe import through the append-only catalogue domain store."""

    store = ProgrammeStore(db)
    for unit in units:
        prefix = f"offer-import:{unit.slug}"
        store.create_programme(
            owner_id,
            operator_id,
            ProgrammeCreate(
                idempotency_key=f"{prefix}:programme",
                programme_id=unit.programme_id,
                slug=unit.slug,
                title=unit.name,
            ),
        )
        revision = 1
        store.create_version(
            owner_id,
            operator_id,
            unit.programme_id,
            ProgrammeVersionCreate(
                idempotency_key=f"{prefix}:version",
                expected_revision=revision,
                version=unit.version,
                name=unit.name,
                description=unit.description,
                locales=("en-GB",),
                compatibility=("stereo-headphones",),
                evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
            ),
        )
        revision += 1
        for asset in unit.assets:
            store.add_asset(
                owner_id,
                operator_id,
                unit.programme_id,
                ProgrammeAssetCreate(
                    idempotency_key=f"{prefix}:asset:{asset['asset_id']}",
                    expected_revision=revision,
                    asset_id=asset["asset_id"],
                    version=unit.version,
                    role=asset["role"],
                    artifact_sha256=asset["artifact_sha256"],
                    media_type=asset["media_type"],
                    byte_length=asset["byte_length"],
                    codec=asset.get("codec"),
                ),
            )
            revision += 1
        for sku in unit.skus:
            store.add_sku(
                owner_id,
                operator_id,
                unit.programme_id,
                ProgrammeSkuCreate(
                    idempotency_key=f"{prefix}:sku:{sku['sku_id']}",
                    expected_revision=revision,
                    sku_id=sku["sku_id"],
                    version=unit.version,
                    currency=sku["currency"],
                    unit_amount_minor=sku["amount_minor"],
                    tax_behaviour=TaxBehaviour.EXCLUSIVE,
                ),
            )
            revision += 1
        store.transition_version(
            owner_id,
            operator_id,
            unit.programme_id,
            unit.version,
            ProgrammeVersionTransition(
                idempotency_key=f"{prefix}:activate",
                expected_revision=revision,
                target=ProgrammeLifecycle.ACTIVE,
                reason="Owner-approved pre-generated programme release.",
            ),
        )


def verify_units(db: Session, owner_id: str, units: tuple[OfferUnit, ...]) -> dict[str, int]:
    """Prove exact live parity with the reviewed source projections."""

    store = ProgrammeStore(db)
    programmes = {item.programme_id: item for item in store.list_programmes(owner_id)}
    if set(programmes) != {unit.programme_id for unit in units}:
        raise CatalogueImportError("database programme set differs from reviewed catalogue")
    asset_count = sku_count = 0
    for unit in units:
        programme = programmes[unit.programme_id]
        if (programme.slug, programme.title) != (unit.slug, unit.name):
            raise CatalogueImportError(f"{unit.slug}: programme identity differs")
        version = store.get_version(owner_id, unit.programme_id, unit.version)
        if version.lifecycle is not ProgrammeLifecycle.ACTIVE:
            raise CatalogueImportError(f"{unit.slug}: programme version is not active")
        actual_assets = {
            item.asset_id: item for item in store.list_assets(owner_id, unit.programme_id)
        }
        expected_assets = {item["asset_id"]: item for item in unit.assets}
        if set(actual_assets) != set(expected_assets):
            raise CatalogueImportError(f"{unit.slug}: asset identity differs")
        for asset_id, actual in actual_assets.items():
            expected_asset = expected_assets[asset_id]
            if (
                actual.version,
                actual.role.value,
                actual.artifact_sha256,
                actual.media_type,
                actual.byte_length,
                actual.codec,
            ) != (
                unit.version,
                expected_asset["role"],
                expected_asset["artifact_sha256"],
                expected_asset["media_type"],
                expected_asset["byte_length"],
                expected_asset.get("codec"),
            ):
                raise CatalogueImportError(f"{asset_id}: asset metadata differs")
        actual_skus = {item.sku_id: item for item in store.list_skus(owner_id, unit.programme_id)}
        expected_skus = {item["sku_id"]: item for item in unit.skus}
        if set(actual_skus) != set(expected_skus):
            raise CatalogueImportError(f"{unit.slug}: SKU identity differs")
        for sku_id, actual_sku in actual_skus.items():
            expected_sku = expected_skus[sku_id]
            if (
                actual_sku.version,
                actual_sku.currency,
                actual_sku.unit_amount_minor,
                actual_sku.tax_behaviour,
            ) != (
                unit.version,
                expected_sku["currency"],
                expected_sku["amount_minor"],
                TaxBehaviour.EXCLUSIVE,
            ):
                raise CatalogueImportError(f"{sku_id}: SKU metadata differs")
        asset_count += len(actual_assets)
        sku_count += len(actual_skus)
    return {"programmes": len(programmes), "assets": asset_count, "skus": sku_count}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.environ.get("FLUCTARA_DB_URL"))
    parser.add_argument("--owner-id", default=os.environ.get("FLUCTARA_COMMERCE_OWNER_ID"))
    parser.add_argument("--operator-id", default="release:offer-catalogue")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.database_url or not args.owner_id:
        parser.error("--database-url and --owner-id are required")
    units = load_units()
    init_db(args.database_url)
    with get_session() as db:
        if not args.check:
            import_units(db, args.owner_id, args.operator_id, units)
        counts = verify_units(db, args.owner_id, units)
    print(json.dumps({"status": "pass", **counts}, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover - executable boundary
    raise SystemExit(main())
