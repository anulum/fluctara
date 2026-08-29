# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-respecting public search operations gate
"""Validate search operations and render an aggregate-only dashboard."""

from __future__ import annotations

import argparse
import copy
import json
import sys
import tomllib
from dataclasses import dataclass, replace
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import cast

from tools.public_seo_site import SEOError, public_path
from tools.public_seo_site import validate as validate_seo

REGISTRY_SCHEMA = "fluctara.public-search-operations.v1"
OBSERVATION_SCHEMA = "fluctara.public-search-observations.v1"
OBSERVED_FIELDS = {"day", "page_id", "event_id", "count", "source"}
INFERRED_FIELDS = {"metric_id", "method", "value", "lower", "upper", "caveat"}
DEFAULT_REGISTRY = Path("operations/search/registry.toml")
DEFAULT_OBSERVATIONS = Path("operations/search/observations.toml")
DEFAULT_SITE = Path("docs/site")
DEFAULT_RUNBOOK = Path("docs/trust/search-conversion-operations.md")
PROHIBITED_JOIN_CLASSES = [
    "account or profile identity",
    "browser or device identity",
    "health or clinical data",
    "physiology or sensor signal",
    "audio-session history",
    "payment or support record",
]

Table = dict[str, object]


class OperationsError(ValueError):
    """Raised when the search-operations contract is inconsistent."""


class ConversionParser(HTMLParser):
    """Collect registered conversion names from one built HTML page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.events: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record a non-empty ``data-conversion`` value.

        Parameters
        ----------
        tag:
            HTML element name.
        attrs:
            Parsed element attributes.
        """

        del tag
        values = {name: value or "" for name, value in attrs}
        event = values.get("data-conversion")
        if event:
            self.events.add(event)


@dataclass(frozen=True)
class ValidatedOperations:
    """Normalised registry and observation state used by dashboard rendering.

    Attributes
    ----------
    registry:
        Validated search-operations registry.
    observations:
        Validated aggregate observation table.
    pages:
        Registered page/content rows.
    events:
        Registered conversion-event rows.
    services:
        Search-service ownership rows.
    monitors:
        Owned monitoring and alert rows.
    as_of:
        Observation or operator-supplied dashboard date.
    """

    registry: Table
    observations: Table
    pages: list[Table]
    events: list[Table]
    services: list[Table]
    monitors: list[Table]
    as_of: date


def load_toml(path: Path) -> Table:
    """Load a TOML table from ``path``.

    Parameters
    ----------
    path:
        TOML file to load.

    Returns
    -------
    dict[str, object]
        Parsed top-level table.
    """

    with path.open("rb") as handle:
        return cast(Table, tomllib.load(handle))


def table_array(data: Table, key: str, errors: list[str]) -> list[Table]:
    """Read a TOML array of tables and append shape errors.

    Parameters
    ----------
    data:
        Parent TOML table.
    key:
        Array key to read.
    errors:
        Mutable finding list.

    Returns
    -------
    list[dict[str, object]]
        Table entries whose shape is valid.
    """

    value = data.get(key)
    if not isinstance(value, list):
        errors.append(f"{key}: expected an array")
        return []
    tables: list[Table] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            errors.append(f"{key}[{index}]: expected a table")
        else:
            tables.append(cast(Table, item))
    return tables


def required_string(table: Table, key: str, context: str, errors: list[str]) -> str:
    """Read one required non-empty string and append a contextual error.

    Parameters
    ----------
    table:
        TOML table containing the field.
    key:
        Field name.
    context:
        Human-readable row location.
    errors:
        Mutable finding list.

    Returns
    -------
    str
        Field value, or an empty string after a validation failure.
    """

    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{context}.{key}: expected a non-empty string")
        return ""
    return value


def unique_ids(tables: list[Table], group: str, errors: list[str]) -> set[str]:
    """Collect unique non-empty row IDs and report duplicates.

    Parameters
    ----------
    tables:
        Registry rows containing ``id`` fields.
    group:
        Registry group name used in findings.
    errors:
        Mutable finding list.

    Returns
    -------
    set[str]
        Distinct non-empty identifiers.
    """

    identifiers = [
        required_string(table, "id", f"{group}[{index}]", errors)
        for index, table in enumerate(tables)
    ]
    present = {identifier for identifier in identifiers if identifier}
    if len(present) != len([identifier for identifier in identifiers if identifier]):
        errors.append(f"{group}: duplicate id")
    return present


def built_conversion_events(site: Path) -> set[str]:
    """Collect conversion-event values from the built HTML artifact.

    Parameters
    ----------
    site:
        Public deploy-tree root.

    Returns
    -------
    set[str]
        Distinct non-empty ``data-conversion`` values.
    """

    events: set[str] = set()
    for path in sorted(site.rglob("*.html")):
        parser = ConversionParser()
        parser.feed(path.read_text(encoding="utf-8"))
        events.update(parser.events)
    return events


#: Trees whose detail pages carry their own owner and review dates.
GENERATED_TREES = ("/evidence/", "/programmes/", "/collections/", "/reliability/")


def is_generated_detail_page(path: str) -> bool:
    """Return whether a public path is a detail page inside a generated tree."""

    return any(path.startswith(tree) and path != tree for tree in GENERATED_TREES)


def validate_registry(
    registry: Table,
    site: Path,
    runbook_text: str,
    errors: list[str],
) -> tuple[list[Table], list[Table], list[Table], list[Table]]:
    """Validate the registry against the real built-site inventory.

    Parameters
    ----------
    registry:
        Parsed search-operations registry.
    site:
        Public deploy-tree root.
    runbook_text:
        Operator runbook used to resolve alert anchors.
    errors:
        Mutable finding list.

    Returns
    -------
    tuple of list[dict[str, object]]
        Page, event, search-service, and monitor rows.
    """

    if registry.get("schema_version") != REGISTRY_SCHEMA:
        errors.append("registry.schema_version: unsupported value")
    if registry.get("site_base_url") != "https://fluctara.com":
        errors.append("registry.site_base_url: expected https://fluctara.com")
    if registry.get("measurement_state") != "disabled":
        errors.append("registry.measurement_state: collection is not owner-authorised")
    if registry.get("experiments") != []:
        errors.append("registry.experiments: fielding is not owner-authorised")
    if registry.get("allowed_observation_dimensions") != ["day", "page_id", "event_id"]:
        errors.append("registry.allowed_observation_dimensions: aggregate dimensions drifted")
    if registry.get("allowed_observation_sources") != ["approved_first_party_daily_aggregate"]:
        errors.append("registry.allowed_observation_sources: aggregate source drifted")
    if registry.get("prohibited_join_classes") != PROHIBITED_JOIN_CLASSES:
        errors.append("registry.prohibited_join_classes: privacy boundary drifted")
    required_string(registry, "operator_owner", "registry", errors)
    if registry.get("runbook") != DEFAULT_RUNBOOK.as_posix():
        errors.append("registry.runbook: unexpected path")

    pages = table_array(registry, "pages", errors)
    events = table_array(registry, "events", errors)
    services = table_array(registry, "search_services", errors)
    monitors = table_array(registry, "monitors", errors)
    page_ids = unique_ids(pages, "pages", errors)
    event_ids = unique_ids(events, "events", errors)
    service_ids = unique_ids(services, "search_services", errors)
    monitor_ids = unique_ids(monitors, "monitors", errors)
    del page_ids, monitor_ids

    paths: list[str] = []
    for index, page in enumerate(pages):
        context = f"pages[{index}]"
        path = required_string(page, "path", context, errors)
        paths.append(path)
        required_string(page, "content_owner", context, errors)
        query_groups = page.get("query_groups")
        if (
            not isinstance(query_groups, list)
            or not query_groups
            or not all(isinstance(value, str) and value for value in query_groups)
        ):
            errors.append(f"{context}.query_groups: expected non-empty strings")
        if not isinstance(page.get("last_reviewed"), date):
            errors.append(f"{context}.last_reviewed: expected a TOML date")
        interval = page.get("review_interval_days")
        if not isinstance(interval, int) or isinstance(interval, bool) or interval < 1:
            errors.append(f"{context}.review_interval_days: expected a positive integer")
        if not isinstance(page.get("indexable"), bool):
            errors.append(f"{context}.indexable: expected a boolean")
    if len(set(paths)) != len(paths):
        errors.append("pages: duplicate path")

    try:
        seo_records = validate_seo(site)
    except (SEOError, OSError) as exc:
        errors.append(f"site SEO validation failed: {exc}")
        seo_records = []
    # Detail pages under the generated trees are governed by the publication
    # record that produced them: each carries its own claim or programme owner,
    # its own reviewed date, and its own expiry. Registering them here as well
    # would put editorial ownership in two places that can disagree, and would
    # make publishing one reviewed record require an unrelated registry edit.
    # The hub page of each tree stays registered.
    actual_pages = {
        path: record.indexable
        for record in seo_records
        for path in [public_path(record.relative)]
        if not is_generated_detail_page(path)
    }
    registered_pages = {
        cast(str, page.get("path")): cast(bool, page.get("indexable"))
        for page in pages
        if isinstance(page.get("path"), str) and isinstance(page.get("indexable"), bool)
    }
    if registered_pages != actual_pages:
        errors.append(
            f"pages: registry/site mismatch: registered={registered_pages}, actual={actual_pages}"
        )

    event_states: dict[str, str] = {}
    for index, event in enumerate(events):
        context = f"events[{index}]"
        identifier = required_string(event, "id", context, errors)
        event_states[identifier] = required_string(event, "state", context, errors)
        required_string(event, "meaning", context, errors)
        if event.get("state") not in {"ephemeral_seam", "release_gated"}:
            errors.append(f"{context}.state: unexpected event state")
        if event.get("consent_purpose") != "aggregate_conversion_measurement":
            errors.append(f"{context}.consent_purpose: unexpected purpose")
    actual_events = built_conversion_events(site)
    if not actual_events <= event_ids:
        errors.append(
            f"events: built site has unregistered values: {sorted(actual_events - event_ids)}"
        )
    required_seams = {
        identifier for identifier, state in event_states.items() if state == "ephemeral_seam"
    }
    if required_seams != actual_events:
        errors.append(
            f"events: ephemeral seam mismatch: registry={sorted(required_seams)}, "
            f"site={sorted(actual_events)}"
        )

    try:
        main_js = (site / "js/main.js").read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"event seam: cannot read js/main.js: {exc}")
        main_js = ""
    event_fragments = [
        "fluctara:conversion",
        "version: 1",
        "page: window.location.pathname",
        "surface: 'public-site'",
        "measurementState: 'disabled'",
    ]
    missing_fragments = [fragment for fragment in event_fragments if fragment not in main_js]
    if missing_fragments:
        errors.append(f"event seam: missing {missing_fragments}")

    # Google and Bing are the two services the site must always have a stated
    # ownership plan for. Additional registered services (IndexNow, Yandex,
    # Seznam) are permitted and are held to exactly the same field contract —
    # the requirement is that no service is *missing* a plan, not that the list
    # is frozen.
    if not {"google-search-console", "bing-webmaster-tools"} <= service_ids:
        errors.append("search_services: Google and Bing ownership plans are required")
    for index, service in enumerate(services):
        context = f"search_services[{index}]"
        required_string(service, "ownership_state", context, errors)
        required_string(service, "owner", context, errors)
        action = required_string(service, "external_action", context, errors)
        if "Owner authority is required" not in action:
            errors.append(f"{context}.external_action: owner boundary is missing")

    expected_monitors = {
        "crawl-integrity",
        "indexability",
        "not-found-contract",
        "structured-data",
        "editorial-decay",
        "external-index-coverage",
    }
    if {cast(str, monitor.get("id")) for monitor in monitors} != expected_monitors:
        errors.append("monitors: required monitoring surfaces are incomplete")
    for index, monitor in enumerate(monitors):
        context = f"monitors[{index}]"
        required_string(monitor, "owner", context, errors)
        required_string(monitor, "command", context, errors)
        required_string(monitor, "alert_id", context, errors)
        anchor = required_string(monitor, "runbook_anchor", context, errors)
        if anchor and f'id="{anchor}"' not in runbook_text:
            errors.append(f"{context}.runbook_anchor: anchor is absent from runbook")
    return pages, events, services, monitors


def validate_observations(
    observations: Table,
    page_ids: set[str],
    event_ids: set[str],
    allowed_sources: set[str],
    errors: list[str],
) -> date:
    """Validate aggregate observations and inferred estimates separately.

    Parameters
    ----------
    observations:
        Parsed observation table.
    page_ids:
        Registered page identifiers.
    event_ids:
        Registered conversion-event identifiers.
    allowed_sources:
        Approved aggregate source identifiers.
    errors:
        Mutable finding list.

    Returns
    -------
    datetime.date
        Valid observation cutoff date, or ``date.min`` after a date error.
    """

    expected_top = {"schema_version", "as_of", "source_state", "observed", "inferred"}
    unexpected = set(observations) - expected_top
    if unexpected:
        errors.append(f"observations: unregistered top-level fields: {sorted(unexpected)}")
    if observations.get("schema_version") != OBSERVATION_SCHEMA:
        errors.append("observations.schema_version: unsupported value")
    as_of = observations.get("as_of")
    if not isinstance(as_of, date):
        errors.append("observations.as_of: expected a TOML date")
        as_of = date.min
    observed = table_array(observations, "observed", errors)
    inferred = table_array(observations, "inferred", errors)
    source_state = observations.get("source_state")
    expected_state = "zero_data" if not observed and not inferred else "aggregate_data"
    if source_state != expected_state:
        errors.append(f"observations.source_state: expected {expected_state}")

    for index, row in enumerate(observed):
        context = f"observed[{index}]"
        if set(row) != OBSERVED_FIELDS:
            errors.append(f"{context}: exact aggregate fields required: {sorted(OBSERVED_FIELDS)}")
        day = row.get("day")
        if not isinstance(day, date) or day > as_of:
            errors.append(f"{context}.day: expected a date not later than as_of")
        if row.get("page_id") not in page_ids:
            errors.append(f"{context}.page_id: unregistered page")
        if row.get("event_id") not in event_ids:
            errors.append(f"{context}.event_id: unregistered event")
        count = row.get("count")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            errors.append(f"{context}.count: expected a non-negative integer")
        source = required_string(row, "source", context, errors)
        if source not in allowed_sources:
            errors.append(f"{context}.source: unregistered aggregate source")

    for index, row in enumerate(inferred):
        context = f"inferred[{index}]"
        if set(row) != INFERRED_FIELDS:
            errors.append(f"{context}: exact inference fields required: {sorted(INFERRED_FIELDS)}")
        required_string(row, "metric_id", context, errors)
        required_string(row, "method", context, errors)
        required_string(row, "caveat", context, errors)
        for key in ("value", "lower", "upper"):
            value = row.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                errors.append(f"{context}.{key}: expected a number")
    return as_of


def validate_inputs(
    registry_path: Path,
    observations_path: Path,
    site: Path,
    runbook: Path,
) -> ValidatedOperations:
    """Load and validate every search-operations input.

    Parameters
    ----------
    registry_path:
        TOML registry path.
    observations_path:
        Aggregate-observation TOML path.
    site:
        Public deploy-tree root.
    runbook:
        Operator runbook path.

    Returns
    -------
    ValidatedOperations
        Inputs normalised for dashboard rendering.

    Raises
    ------
    OperationsError
        If one or more registry, site, runbook, or observation checks fail.
    """

    registry = load_toml(registry_path)
    observations = load_toml(observations_path)
    errors: list[str] = []
    runbook_text = runbook.read_text(encoding="utf-8")
    pages, events, services, monitors = validate_registry(registry, site, runbook_text, errors)
    page_ids = {cast(str, page.get("id")) for page in pages if isinstance(page.get("id"), str)}
    event_ids = {cast(str, event.get("id")) for event in events if isinstance(event.get("id"), str)}
    allowed_sources = {
        source
        for source in cast(list[object], registry.get("allowed_observation_sources", []))
        if isinstance(source, str)
    }
    as_of = validate_observations(observations, page_ids, event_ids, allowed_sources, errors)
    if errors:
        raise OperationsError("\n".join(errors))
    return ValidatedOperations(registry, observations, pages, events, services, monitors, as_of)


def render_dashboard(validated: ValidatedOperations) -> dict[str, object]:
    """Render an aggregate dashboard with observed and inferred sections.

    Parameters
    ----------
    validated:
        Validated inputs and dashboard date.

    Returns
    -------
    dict[str, object]
        JSON-serialisable dashboard with owned monitoring and decay alerts.
    """

    observed = cast(list[object], validated.observations["observed"])
    inferred = cast(list[object], validated.observations["inferred"])
    review_alerts: list[dict[str, object]] = []
    page_rows: list[dict[str, object]] = []
    for page in validated.pages:
        reviewed = cast(date, page["last_reviewed"])
        due = reviewed + timedelta(days=cast(int, page["review_interval_days"]))
        is_due = validated.as_of >= due
        page_rows.append(
            {
                "page_id": page["id"],
                "path": page["path"],
                "owner": page["content_owner"],
                "last_reviewed": reviewed.isoformat(),
                "next_review_due": due.isoformat(),
                "status": "due" if is_due else "current",
            }
        )
        if is_due:
            review_alerts.append(
                {
                    "alert_id": "content-review-due",
                    "page_id": page["id"],
                    "owner": page["content_owner"],
                    "runbook_anchor": "alert-content-review-due",
                }
            )
    return {
        "schema_version": "fluctara.public-search-dashboard.v1",
        "as_of": validated.as_of.isoformat(),
        "mode": "zero_data" if not observed and not inferred else "aggregate_data",
        "measurement_state": validated.registry["measurement_state"],
        "observed_conversions": {
            "evidence_class": "observed",
            "total_count": sum(cast(int, cast(Table, row)["count"]) for row in observed),
            "rows": observed,
        },
        "inferred_conversions": {
            "evidence_class": "inferred",
            "rows": inferred,
            "caveat": "Inference is never reported as an observed conversion.",
        },
        "search_services": validated.services,
        "monitoring": validated.monitors,
        "editorial_review": page_rows,
        "alerts": review_alerts,
    }


def run_self_test(registry: Table, observations: Table, site: Path, runbook_text: str) -> int:
    """Prove fail-closed handling of privacy and evidence-class drift.

    Parameters
    ----------
    registry:
        Valid production registry.
    observations:
        Valid production observations.
    site:
        Public deploy-tree root.
    runbook_text:
        Operator runbook content.

    Returns
    -------
    int
        Zero when every negative control is rejected, otherwise one.
    """

    controls: list[tuple[str, Table, Table]] = []

    user_level = copy.deepcopy(observations)
    user_level["source_state"] = "aggregate_data"
    user_level["observed"] = [
        {
            "day": date(2026, 8, 8),
            "page_id": "home",
            "event_id": "open-app",
            "count": 1,
            "source": "approved_first_party_daily_aggregate",
            "user_id": "forbidden",
        }
    ]
    controls.append(("user-level field", registry, user_level))

    mixed_state = copy.deepcopy(observations)
    mixed_state["source_state"] = "aggregate_data"
    controls.append(("false non-zero state", registry, mixed_state))

    active_experiment = copy.deepcopy(registry)
    active_experiment["experiments"] = [{"id": "unapproved", "state": "active"}]
    controls.append(("unapproved experiment", active_experiment, observations))

    missing_owner = copy.deepcopy(registry)
    cast(list[Table], missing_owner["monitors"])[0]["owner"] = ""
    controls.append(("ownerless alert", missing_owner, observations))

    failed = 0
    for label, registry_fixture, observation_fixture in controls:
        errors: list[str] = []
        pages, events, _, _ = validate_registry(registry_fixture, site, runbook_text, errors)
        page_ids = {cast(str, page["id"]) for page in pages}
        event_ids = {cast(str, event["id"]) for event in events}
        validate_observations(
            observation_fixture,
            page_ids,
            event_ids,
            {"approved_first_party_daily_aggregate"},
            errors,
        )
        if not errors:
            print(f"FAIL: negative control accepted: {label}", file=sys.stderr)
            failed += 1
    if failed:
        return 1
    print(f"PASS: {len(controls)} privacy/evidence negative controls rejected")
    return 0


def argument_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns
    -------
    argparse.ArgumentParser
        Parser for validation, dashboard, and self-test commands.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "dashboard", "self-test"))
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--observations", type=Path, default=DEFAULT_OBSERVATIONS)
    parser.add_argument("--site", type=Path, default=DEFAULT_SITE)
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Run validation, dashboard generation, or embedded negative controls.

    Returns
    -------
    int
        Process exit status.
    """

    args = argument_parser().parse_args()
    try:
        validated = validate_inputs(args.registry, args.observations, args.site, args.runbook)
    except (OperationsError, OSError, tomllib.TOMLDecodeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.command == "validate":
        print(
            f"PASS: {len(validated.pages)} pages, {len(validated.events)} events, "
            f"{len(validated.monitors)} monitors; mode={validated.observations['source_state']}"
        )
        return 0
    if args.command == "self-test":
        return run_self_test(
            validated.registry,
            validated.observations,
            args.site,
            args.runbook.read_text(encoding="utf-8"),
        )
    if args.output is None:
        print("FAIL: dashboard requires --output", file=sys.stderr)
        return 2
    dashboard_date = cast(date | None, args.as_of)
    if dashboard_date is not None:
        validated = replace(validated, as_of=dashboard_date)
    dashboard = render_dashboard(validated)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(dashboard, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        f"PASS: wrote {args.output} ({dashboard['mode']}, "
        f"alerts={len(cast(list[object], dashboard['alerts']))})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
