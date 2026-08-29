# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public evidence projection from tracked reviewed source records
"""Project owner-reviewed evidence source records into the public publication.

`public_evidence_site` consumes a publication whose every claim carries two
digests binding it to the reviewed source. Those digests exist so that a public
claim cannot drift from what was actually reviewed — which means they must be
*computed*, never authored. This tool computes them from tracked source records
under `operations/evidence/claims/`, and `--check` recomputes them so a
hand-edited publication is rejected rather than published.

Two separate digests, because they answer two separate questions:

* `source_graph_revision_digest` hashes the source list — which documents were
  read, when, and at what access level. It changes when the reading changes.
* `source_claim_state_digest` hashes the projected claim body itself. It changes
  when a single word of the published text changes.

An unapproved record is never projected. `owner_approved` is the owner's act and
this tool has no way to supply it.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SOURCE_SCHEMA = "fluctara.evidence-source-record.v1"
PUBLICATION_SCHEMA = "fluctara.public-evidence-publication.v1"
DEFAULT_SOURCE_DIR = Path("operations/evidence/claims")
DEFAULT_PUBLICATION = Path("docs/site/data/public_evidence.json")

#: Fields the projection copies verbatim from a reviewed source record.
PROJECTED_FIELDS = (
    "claim_id",
    "slug",
    "title",
    "summary",
    "publication_status",
    "claim_state",
    "evidence_level",
    "evidence_type",
    "population_or_setup",
    "result",
    "uncertainty",
    "limitations",
    "evidence_references",
    "source_state",
    "corrections",
    "related_programme_url",
    "claim_owner",
    "reviewed_at",
    "expires_at",
    "owner_approved",
    "causal_conclusion",
    "public_data_class",
    "locale",
)

#: Lifecycle metadata that stays internal. `stage` in particular is deliberately
#: not published: evidence maturity is governed by the claim lifecycle, and
#: restating it beside the public text would invite reading it as a grade.
INTERNAL_FIELDS = ("schema_id", "origin", "intended_use", "stage", "sources")

ACCESS_LEVELS = {"full_text", "abstract_only"}


class ProjectionError(RuntimeError):
    """A source record cannot be projected into the public publication."""


def canonical_digest(value: Any) -> str:
    """Return the prefixed SHA-256 digest of a canonical JSON encoding."""

    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(payload.encode()).hexdigest()}"


def load_records(source_dir: Path) -> list[dict[str, Any]]:
    """Load every tracked source record in slug order."""

    records: list[dict[str, Any]] = []
    for path in sorted(source_dir.glob("*.json")):
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ProjectionError(f"{path.name}: root must be an object")
        validate_record(value, path.name)
        records.append(value)
    return records


def validate_record(record: dict[str, Any], name: str) -> None:
    """Refuse a source record that cannot be safely projected."""

    if record.get("schema_id") != SOURCE_SCHEMA:
        raise ProjectionError(f"{name}: unsupported source schema")
    missing = sorted({*PROJECTED_FIELDS, *INTERNAL_FIELDS} - set(record))
    extra = sorted(set(record) - {*PROJECTED_FIELDS, *INTERNAL_FIELDS})
    if missing or extra:
        raise ProjectionError(f"{name}: missing={missing}, extra={extra}")
    if record.get("origin") != "evidence_review":
        raise ProjectionError(f"{name}: only evidence-review claims are projected")
    if record.get("intended_use") not in {"evidence_statement", "product_claim"}:
        raise ProjectionError(f"{name}: intended use must be an evidence or product statement")
    if record.get("causal_conclusion") != "not_inferred":
        raise ProjectionError(f"{name}: causation is forbidden")
    if record["slug"] != Path(name).stem:
        raise ProjectionError(f"{name}: filename must match the slug")
    sources = record.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ProjectionError(f"{name}: at least one reviewed source is required")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise ProjectionError(f"{name}: sources[{index}] must be an object")
        if source.get("access") not in ACCESS_LEVELS:
            raise ProjectionError(f"{name}: sources[{index}].access must name the access level")
        for field in ("reference", "retrieved_at", "extracted"):
            if not isinstance(source.get(field), str) or not source[field].strip():
                raise ProjectionError(f"{name}: sources[{index}].{field} is required")


def project_claim(record: dict[str, Any]) -> dict[str, Any]:
    """Return one public claim with both binding digests computed."""

    claim = {field: copy.deepcopy(record[field]) for field in PROJECTED_FIELDS}
    claim["source_graph_revision_digest"] = canonical_digest(record["sources"])
    claim["source_claim_state_digest"] = canonical_digest(claim)
    return claim


def build_publication(records: list[dict[str, Any]], generated_at: datetime) -> dict[str, Any]:
    """Build the publication, approving only what the owner has approved."""

    approved = [record for record in records if record.get("owner_approved") is True]
    publication: dict[str, Any] = {
        "schema_id": PUBLICATION_SCHEMA,
        "publication_state": "approved" if approved else "disabled",
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
        "projection_sha256": None,
        "claims": [project_claim(record) for record in approved],
    }
    if approved:
        publication["projection_sha256"] = canonical_digest(
            {key: value for key, value in publication.items() if key != "projection_sha256"}
        )
    return publication


def check(source_dir: Path, publication_path: Path) -> list[str]:
    """Report every way the committed publication departs from its sources."""

    errors: list[str] = []
    try:
        records = load_records(source_dir)
    except ProjectionError as error:
        return [str(error)]
    committed = json.loads(publication_path.read_text(encoding="utf-8"))
    expected = build_publication(records, datetime.now(UTC))

    if committed.get("publication_state") != expected["publication_state"]:
        errors.append(
            f"publication_state: committed {committed.get('publication_state')!r}, "
            f"sources imply {expected['publication_state']!r}"
        )
    committed_claims = {claim["slug"]: claim for claim in committed.get("claims", [])}
    expected_claims = {claim["slug"]: claim for claim in expected["claims"]}
    for slug in sorted(set(committed_claims) ^ set(expected_claims)):
        errors.append(f"{slug}: present in one of publication and sources but not the other")
    for slug in sorted(set(committed_claims) & set(expected_claims)):
        if committed_claims[slug] != expected_claims[slug]:
            errors.append(f"{slug}: committed claim differs from its reviewed source record")
    return errors


def self_test(source_dir: Path) -> list[str]:
    """Prove each refusal fires, and that both digests are content-bound."""

    failures: list[str] = []
    records = load_records(source_dir)
    if not records:
        return ["self-test needs at least one source record"]
    sample = records[0]

    mutations: list[tuple[str, dict[str, Any]]] = []
    for expected, mutate in (
        ("unsupported source schema", {"schema_id": "wrong"}),
        ("only evidence-review claims", {"origin": "cultural_record"}),
        ("causation is forbidden", {"causal_conclusion": "inferred"}),
        ("evidence or product statement", {"intended_use": "cultural_context"}),
        ("at least one reviewed source", {"sources": []}),
    ):
        mutated = copy.deepcopy(sample)
        mutated.update(mutate)
        mutations.append((expected, mutated))

    missing_field = copy.deepcopy(sample)
    del missing_field["uncertainty"]
    mutations.append(("missing=['uncertainty']", missing_field))

    bad_access = copy.deepcopy(sample)
    bad_access["sources"][0]["access"] = "guessed"
    mutations.append(("access must name the access level", bad_access))

    for expected, mutated in mutations:
        try:
            validate_record(mutated, f"{sample['slug']}.json")
        except ProjectionError as error:
            if expected not in str(error):
                failures.append(f"{expected!r}: wrong refusal: {error}")
        else:
            failures.append(f"{expected!r}: a violating record validated")

    # A digest that does not move when its input moves is not a binding.
    baseline = project_claim(sample)
    reworded = copy.deepcopy(sample)
    reworded["summary"] = f"{sample['summary']} "
    if (
        project_claim(reworded)["source_claim_state_digest"]
        == baseline["source_claim_state_digest"]
    ):
        failures.append("claim digest did not change when the published text changed")
    reread = copy.deepcopy(sample)
    reread["sources"][0]["access"] = "abstract_only"
    projected = project_claim(reread)
    if projected["source_graph_revision_digest"] == baseline["source_graph_revision_digest"]:
        failures.append("source digest did not change when the reviewed source changed")
    if projected["source_claim_state_digest"] == baseline["source_claim_state_digest"]:
        failures.append("claim digest must cover the source digest")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--publication", type=Path, default=DEFAULT_PUBLICATION)
    parser.add_argument("--check", action="store_true", help="Fail if the publication has drifted")
    parser.add_argument("--self-test", action="store_true", help="Prove the refusals fire")
    args = parser.parse_args()

    if args.self_test:
        failures = self_test(args.sources)
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        if failures:
            return 1
        print("public-evidence-projection self-test: PASS")
        return 0

    if args.check:
        errors = check(args.sources, args.publication)
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        if errors:
            return 1
        print("public-evidence-projection: PASS (publication matches its sources)")
        return 0

    records = load_records(args.sources)
    publication = build_publication(records, datetime.now(UTC))
    args.publication.write_text(
        json.dumps(publication, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    approved = len(publication["claims"])
    held = len(records) - approved
    print(
        f"public-evidence-projection: {publication['publication_state']} "
        f"({approved} approved, {held} awaiting owner approval)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
