# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-owned SSGF controls
"""Persist complete admitted controls; the native geometry remains transient."""

from __future__ import annotations

from json import JSONDecodeError
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db.field_seal import PHISealError
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.scpn.ssgf_contract import MAX_MICRO_STEPS, MAX_OUTER_STEPS, MAX_SEED, SSGF_LAYERS


class SSGFWorkspacePreferences(BaseModel):
    """Complete versioned controls with a lossless browser-compatible seed.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.ssgf.workspace.v1']
        Supported saved-control format, fluctara.ssgf.workspace.v1.
    n : int
        Canonical geometry size, exactly sixteen layers.
    lr_z : float
        Finite dimensionless learning and diffusion scales in [0, 1].
    n_micro : int
        Micro iterations and outer cycles per request, each from 1 through 100.
    noise_amp : float
        Finite dimensionless learning and diffusion scales in [0, 1].
    pgbo_enabled : bool
        Whether the native phase-geometry bridge operator is enabled.
    seed_decimal : str
        Canonical unsigned64-bit decimal text; no numeric JSON rounding.
    n_outer : int
        Micro iterations and outer cycles per request, each from 1 through 100.
    """

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    schema_version: Literal["fluctara.ssgf.workspace.v1"]
    n: int = Field(ge=SSGF_LAYERS, le=SSGF_LAYERS)
    lr_z: float = Field(ge=0.0, le=1.0)
    n_micro: int = Field(ge=1, le=MAX_MICRO_STEPS)
    noise_amp: float = Field(ge=0.0, le=1.0)
    pgbo_enabled: bool
    seed_decimal: str = Field(pattern=r"^(0|[1-9][0-9]{0,19})$")
    n_outer: int = Field(ge=1, le=MAX_OUTER_STEPS)

    @field_validator("seed_decimal")
    @classmethod
    def admit_seed(cls, value: str) -> str:
        """Refuse overflow without changing or rounding canonical seed digits.

        Parameters
        ----------
        value : str
            Decimal text already admitted by the canonical-digit pattern.

        Returns
        -------
        str
            The same exact digits when their integer value fits unsigned64-bit.

        Raises
        ------
        ValueError
            If the integer exceeds the actual native seed domain.
        """
        if int(value) > MAX_SEED:
            raise ValueError("SSGF seed must fit unsigned64-bit.")
        return value


class SSGFWorkspaceUnavailable(Exception):
    """A persisted preference document cannot be decoded or admitted."""


class SSGFWorkspaceStore(PersistentEngineMixin):
    """Own one saved-control document per account in the existing SQL store."""

    _engine_name = "ssgf_workspace"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Bind the actual database session for this preference operation.

        Parameters
        ----------
        db : Session
            Actual SQL session supplied by the existing account-data dependency.
            Sealing, export and erasure retain their existing GenericStore owners.
        """
        self._session = db
        self._init_persistent(db)

    def get(self, user_id: str) -> SSGFWorkspacePreferences | None:
        """Read admitted controls or null for an absent account-owned row.

        Parameters
        ----------
        user_id : str
            Verified account identity, never supplied by the preference body.

        Returns
        -------
        SSGFWorkspacePreferences | None
            The validated document, or None only when no owned row exists.

        Raises
        ------
        SSGFWorkspaceUnavailable
            If JSON, sealing, schema version or saved controls are invalid.
        """
        row = self._session.execute(
            select(GenericStore).where(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == "preferences",
                GenericStore.entity_id == user_id,
                GenericStore.user_id == user_id,
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        try:
            return SSGFWorkspacePreferences.model_validate(self._decode_payload(row.data_json))
        except (JSONDecodeError, PHISealError, ValidationError) as exc:
            raise SSGFWorkspaceUnavailable from exc

    def save(self, user_id: str, preferences: SSGFWorkspacePreferences) -> SSGFWorkspacePreferences:
        """Commit the caller's complete admitted controls, returning the exact document.

        Parameters
        ----------
        user_id : str
            Verified owner of the stored row.
        preferences : SSGFWorkspacePreferences
            Complete controls admitted at the HTTP boundary.

        Returns
        -------
        SSGFWorkspacePreferences
            The committed controls; a failed write never returns success.
        """
        self._store("preferences", user_id, preferences.model_dump(mode="json"), user_id=user_id)
        return preferences

    def delete(self, user_id: str) -> bool:
        """Delete only the caller's saved controls, reporting actual row presence."""
        return self._delete_owned("preferences", user_id, user_id)
