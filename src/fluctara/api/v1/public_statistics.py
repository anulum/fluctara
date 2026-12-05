# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public statistics API
"""Public, read-only statistics for the website.

``GET /api/v1/public/statistics`` returns the newest daily snapshot's public
subset: the number of registered accounts that hold no team grant, and the day
it was taken. It never counts live, so a request costs one indexed read and
reveals nothing about the stores beyond the published figure. No account or
token is needed. The website reads it cross-origin under the application's
CORS policy, whose default origins include fluctara.com.
"""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.ops.user_statistics import public_statistics

#: Seconds a browser or proxy may reuse a response. Snapshots change once a day.
STATISTICS_MAX_AGE_S: Final = 3600

router = APIRouter(prefix="/api/v1/public", tags=["public"])


@router.get("/statistics")
def read_public_statistics(db: Session = Depends(get_db)) -> JSONResponse:
    """Return ``as_of``, ``registered_users`` and ``schema`` from the newest snapshot.

    Both values are ``null`` until the first snapshot is recorded.
    """
    return JSONResponse(
        public_statistics(db),
        headers={"Cache-Control": f"public, max-age={STATISTICS_MAX_AGE_S}"},
    )
