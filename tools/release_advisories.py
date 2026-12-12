# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Match reviewed CSAF and VEX files to a release
"""Check publication records offline without deriving any product impact judgments.

Only the operator selects approved documents. Use the CSAF 2.1 full product
names profile with one release product and a common set of issue identifiers
in the two documents. Resolve metric schemas from hash-pinned local files.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

SCHEMAS = {
    "csaf.json": "72fcadc3e1a4dc48a7c6dcca8840e38fa3bceb7e3aba00c7ac2254f6e24659e7",
    "cvss.json": "04040e0917f5b9162e529ca9cac8d69e42ec80b0cd2e2cdcbc004fe391f8c92c",
    "ssvc.json": "9f2a50c447d7b02cdc4f402e087dbf250165e1ad2b34bb4752b0d6a354924ee4",
}
STATUSES = ("known_affected", "known_not_affected", "fixed", "under_investigation")


def _validator(directory: Path) -> Draft202012Validator:
    """Bind the OASIS schema's external metric references without network retrieval."""
    schemas = {}
    for name, digest in SCHEMAS.items():
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Schema digest mismatch for {name}")
        schemas[name] = json.loads(raw)
    resources = Registry().with_resources(
        (schema["$id"].split("?")[0], DRAFT202012.create_resource(schema))
        for schema in schemas.values()
    )
    return Draft202012Validator(
        schemas["csaf.json"], registry=resources, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def _unique_fields(fields: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous JSON before schema validation and byte-preserving transfer."""
    result = dict(fields)
    if len(fields) != len(result):
        raise ValueError("Duplicate JSON field")
    return result


def _identity(document: dict[str, Any], category: str, product: str) -> str:
    """Require an unambiguous release product in a final document marked for public use."""
    header = document["document"]
    if (
        header["category"] != category
        or header["tracking"]["status"] != "final"
        or header["distribution"]["tlp"]["label"] != "CLEAR"
        or set(header["distribution"]) != {"tlp"}
    ):
        raise ValueError(f"Expected a final public {category} document")
    tree = document["product_tree"]
    if set(tree) != {"full_product_names"} or len(tree["full_product_names"]) != 1:
        raise ValueError("Provide one full product name for this release")
    entry = tree["full_product_names"][0]
    if entry.get("product_identification_helper", {}).get("purls") != [product]:
        raise ValueError(f"Expected the release product {product}")
    return str(entry["product_id"])


def _decisions(document: dict[str, Any], product_id: str, *, advisory: bool) -> dict[str, str]:
    """Collect the reviewed status and require both metrics for the named product."""
    decisions: dict[str, str] = {}
    for issue in document.get("vulnerabilities", []):
        identifier = issue.get("cve")
        if not identifier or identifier in decisions:
            raise ValueError("Expected one entry per distinct CVE")
        statuses = issue.get("product_status", {})
        selected = [key for key in STATUSES if product_id in statuses.get(key, [])]
        if len(selected) != 1 or statuses != {selected[0]: [product_id]}:
            raise ValueError(f"Expected one release status for {identifier}")
        metrics = []
        for metric in issue.get("metrics", []):
            if metric["products"] != [product_id]:
                raise ValueError("Metric references another product")
            metrics.extend(metric["content"])
        if advisory and sorted(metrics) != ["cvss_v4", "ssvc_v2"]:
            raise ValueError(f"Expected one CVSS v4.0 and one SSVC v2 for {identifier}")
        decisions[identifier] = selected[0]
    if not decisions:
        raise ValueError("An empty document makes no release statement")
    return decisions


def reviewed_pair(product: str, schemas: Path, advisory: bytes, vex: bytes) -> set[str]:
    """Check an externally reviewed advisory and VEX before including either.

    Parameters
    ----------
    product : str
        Exact application package URL including version.
    schemas : Path
        Directory with the three pinned schema files.
    advisory : bytes
        Full CSAF security advisory as reviewed.
    vex : bytes
        Corresponding CSAF VEX as reviewed.

    Returns
    -------
    set[str]
        Identifiers with consistent decisions in both records.

    Raises
    ------
    ValueError
        The files fail the release profile or describe different conclusions.
    jsonschema.ValidationError
        A file violates the CSAF or metric schema.
    """
    validator = _validator(schemas)
    notice = json.loads(advisory, object_pairs_hook=_unique_fields)
    statement = json.loads(vex, object_pairs_hook=_unique_fields)
    validator.validate(notice)
    validator.validate(statement)
    first = _identity(notice, "csaf_security_advisory", product)
    second = _identity(statement, "csaf_vex", product)
    decisions = _decisions(notice, first, advisory=True)
    if decisions != _decisions(statement, second, advisory=False):
        raise ValueError("Advisory and VEX conclusions disagree")
    return set(decisions)


def collect(
    product: str, pairs: Sequence[tuple[Path, Path]], schemas: Path | None
) -> dict[str, bytes]:
    """Collect public records, refusing overlapping conclusions across advisory pairs.

    Parameters
    ----------
    product : str
        Versioned application package URL.
    pairs : Sequence[tuple[Path, Path]]
        Reviewed advisory and VEX paths, paired by the release operator.
    schemas : Path or None
        Local schema directory, required for nonempty submissions.

    Returns
    -------
    dict[str, bytes]
        Original documents under names derived from the advisory digest.

    Raises
    ------
    ValueError
        The submission lacks schemas or repeats an issue across advisories.
    """
    files: dict[str, bytes] = {}
    seen: set[str] = set()
    for advisory_path, vex_path in pairs:
        if schemas is None:
            raise ValueError("Provide --schemas when including advisory pairs")
        advisory = advisory_path.read_bytes()
        vex = vex_path.read_bytes()
        identifiers = reviewed_pair(product, schemas, advisory, vex)
        if seen.intersection(identifiers):
            raise ValueError("Repeated issue across advisory pairs")
        seen.update(identifiers)
        key = hashlib.sha256(advisory).hexdigest()
        files[f"advisories/{key}/advisory.csaf.json"] = advisory
        files[f"advisories/{key}/vex.csaf.json"] = vex
    return files
