# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Payments on every supported database
"""A payment is stored on SQLite and on PostgreSQL, over the real migrations."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from fluctara.contracts.checkout import JournalState
from fluctara.contracts.commerce import OrderState
from fluctara.db.models import CommercePaymentAttemptRecord
from tests.commerce_shop_support import deliver, open_shop, order_view, place_order
from tests.commerce_worker_support import shop_engine

LARGEST_32_BIT = 2**31 - 1


def test_a_payment_is_stored_and_survives_a_step_back(studio_database_url: str) -> None:
    """The order of the messages counts microseconds; no step back may shorten it."""
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = studio_database_url
    command.upgrade(config, "head")
    engine = shop_engine(studio_database_url)
    with Session(engine, autoflush=False, expire_on_commit=False) as db:
        open_shop(db)
        placed = place_order(db)
        assert deliver(db, placed, "paid").state is JournalState.PROCESSED
        assert order_view(db, placed).order.state is OrderState.FULFILLED
        db.rollback()

    if make_url(studio_database_url).get_backend_name() == "postgresql":
        with pytest.raises(DataError, match="integer out of range"):
            command.downgrade(config, "d9e0f1a2b3c4")
    else:
        command.downgrade(config, "d9e0f1a2b3c4")
    with Session(engine) as db:
        sequence = db.scalars(select(CommercePaymentAttemptRecord.provider_sequence)).one()
    engine.dispose()
    assert sequence > LARGEST_32_BIT
