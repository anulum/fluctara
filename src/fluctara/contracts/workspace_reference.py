# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned workspace reference contracts
"""Exact typed pointers to existing domain custody, without execution authority."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$")
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class WorkspaceIdentity(BaseModel):
    """Validate a domain namespace, kind, identity and exact version before lookup.

    Project revisions are canonical positive decimal strings. Render version 1
    identifies an immutable original compile snapshot, not mutable annotations.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.workspace-reference.v1"]
    kind: Literal["source", "project", "render"]
    authority: Literal["soundscape", "cosmic-lab", "session-history"]
    id: Identifier
    version: Identifier

    @model_validator(mode="after")
    def validate_authority(self) -> Self:
        """Reject mismatched domain kinds and noncanonical revision identifiers."""
        kinds = {"soundscape": "source", "cosmic-lab": "project", "session-history": "render"}
        if kinds[self.authority] != self.kind:
            raise ValueError("reference kind does not match its authority")
        if self.authority == "cosmic-lab" and (
            not self.version.isascii()
            or not self.version.isdecimal()
            or self.version.startswith("0")
            or int(self.version) > 9_007_199_254_740_991
        ):
            raise ValueError("project version must be a canonical positive safe integer")
        if self.authority == "session-history" and self.version != "1":
            raise ValueError("original history render requires version 1")
        return self


class WorkspaceReference(WorkspaceIdentity):
    """Pin validated identity to the authority-defined original content digest.

    A matching SHA-256 is integrity evidence, never permission to execute.
    """

    sha256: Digest


class WorkspaceInspection(BaseModel):
    """Metadata-only reference inspection with lifecycle independent of capability.

    A non-null duration is an integer decimal string in nanoseconds to preserve
    values beyond JavaScript's exact integer range. No renderer or delivery
    capability is granted by resolving a pointer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal["fluctara.workspace-inspection.v1"] = "fluctara.workspace-inspection.v1"
    reference: WorkspaceReference
    lifecycle: Literal["active", "withdrawn", "superseded"]
    artifact: Literal["procedural_source", "exploration_revision", "compiled_ir"]
    duration_ns: Annotated[str, Field(max_length=128, pattern=r"^[1-9][0-9]*$")] | None = None
    execution_authorised: Literal[False] = False

    @field_validator("execution_authorised", mode="before")
    @classmethod
    def _literal_false(cls, value: object) -> Literal[False]:
        """Reject numeric zero, which Python otherwise compares equal to False."""
        if value is not False:
            raise ValueError("execution_authorised must be the boolean false")
        return False

    @model_validator(mode="after")
    def validate_projection(self) -> Self:
        """Keep artifact, lifecycle and time metadata consistent with domain custody."""
        artifacts = {
            "soundscape": "procedural_source",
            "cosmic-lab": "exploration_revision",
            "session-history": "compiled_ir",
        }
        authority = self.reference.authority
        if self.artifact != artifacts[authority]:
            raise ValueError("artifact does not match reference authority")
        if authority != "soundscape" and self.lifecycle != "active":
            raise ValueError("private records require active custody")
        if (authority == "cosmic-lab") != (self.duration_ns is None):
            raise ValueError("duration metadata does not match artifact")
        return self
