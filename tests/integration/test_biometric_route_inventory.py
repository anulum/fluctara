# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every route that receives biometric values is accounted for
"""Every REST operation whose request carries a biometric field is gated, pending or explained.

The scan walks every registered router, every query parameter and every field of the request
body models, nested models included. A field is a reading when:

* its name matches :data:`fluctara.privacy.biometric_routes.BIOMETRIC_FIELD` or names
  an EVS, alpha frequency or measured washout value;
* it holds a number, or a list of numbers or models, and its name is a generic reading name
  (:data:`~fluctara.privacy.biometric_routes.READING_NAME`), or declares a body quantity
  (:data:`~fluctara.privacy.biometric_routes.PHYSIOLOGICAL_QUANTITIES`) or a unit only body
  readings carry (:data:`~fluctara.privacy.biometric_routes.PHYSIOLOGICAL_UNITS`, or a unit
  symbol in the field's description); or
* it is a series of numbers that declares neither. Such a series is treated as a reading until
  its operation is classified, so a new signal field fails closed.

A gated endpoint must reference one of :data:`~fluctara.privacy.biometric_routes.GATE_NAMES`, or
call ``require_processing_allowed`` with ``"PUR-BIOMETRIC"``, and a pending one must not, so
moving an operation between the lists is forced by the code. Every gated operation is either seen
by the scan or listed in :data:`~fluctara.privacy.biometric_routes.SEEN_BY_HAND`, so dropping any
operation from :data:`~fluctara.privacy.biometric_routes.GATED` fails the inventory.

The scan cannot see inside a free-form mapping: a ``dict`` or ``Any`` body, such a field at any
depth of a body model, or a model that keeps unknown keys (``extra="allow"``). Readings can arrive
there under caller-chosen names, so every operation that has one must be gated (and in
``SEEN_BY_HAND`` when the field scan does not already see it), pending, explained in
:data:`~fluctara.privacy.biometric_routes.NOT_READINGS`, or listed in
:data:`~fluctara.privacy.biometric_routes.FREE_FORM_NOT_READINGS` with the reason. A new route with
a free-form body therefore fails the inventory until it is classified.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
import typing
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from typing import Any

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
from typing_extensions import TypedDict, is_typeddict

from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS
from fluctara.privacy.biometric_routes import (
    BIOMETRIC_FIELD,
    FREE_FORM_NOT_READINGS,
    GATE_NAMES,
    GATED,
    NOT_READINGS,
    PENDING,
    PHYSIOLOGICAL_QUANTITIES,
    PHYSIOLOGICAL_UNIT_SYMBOL,
    PHYSIOLOGICAL_UNITS,
    READING_NAME,
    SEEN_BY_HAND,
    Operation,
)


def _collect(entries: Iterable[Any], prefix: str, found: dict[Operation, APIRoute]) -> None:
    """Add every REST route under ``entries``, descending into included routers."""
    for entry in entries:
        if isinstance(entry, APIRoute):
            for method in entry.methods or ():
                found[(method, prefix + entry.path)] = entry
            continue
        nested = getattr(entry, "original_router", None)
        if nested is not None:
            context = getattr(entry, "include_context", None)
            _collect(nested.routes, prefix + str(getattr(context, "prefix", "") or ""), found)


def _routes() -> dict[Operation, APIRoute]:
    """Index all registered REST operations by method and path."""
    routes: dict[Operation, APIRoute] = {}
    # Mirror create_app. A router with sockets can also register REST operations.
    for lazy in ROUTERS + WS_ROUTERS:
        _collect(lazy.load().routes, "", routes)
    return routes


ROUTES = _routes()


def _is_model(annotation: Any) -> bool:
    """Recognise both Pydantic models and typed dictionaries as structured bodies."""
    return is_typeddict(annotation) or (
        isinstance(annotation, type) and issubclass(annotation, BaseModel)
    )


def _fields(annotation: Any) -> Mapping[str, FieldInfo]:
    """Resolve typed dictionary fields including deferred annotations and field metadata."""
    if is_typeddict(annotation):
        return {
            name: FieldInfo.from_annotation(hint)
            for name, hint in typing.get_type_hints(annotation, include_extras=True).items()
        }
    fields: Mapping[str, FieldInfo] = annotation.model_fields
    return fields


def _holds_numbers_or_models(annotation: Any) -> bool:
    """Say whether a field holds a number, or a list or tuple of numbers or models."""
    if annotation in (int, float):
        return True
    origin = typing.get_origin(annotation)
    if origin is None or origin is dict:
        return False
    arguments = [arg for arg in typing.get_args(annotation) if arg not in (Ellipsis, type(None))]
    if origin in (list, tuple) and any(_is_model(arg) for arg in arguments):
        return True
    return any(_holds_numbers_or_models(arg) for arg in arguments)


def _is_numeric_series(annotation: Any) -> bool:
    """Say whether a field holds a list or tuple of numbers, at any depth or inside an option."""
    origin = typing.get_origin(annotation)
    if origin is None or origin is dict:
        return False
    arguments = [arg for arg in typing.get_args(annotation) if arg not in (Ellipsis, type(None))]
    if origin in (list, tuple) and any(arg in (int, float) for arg in arguments):
        return True
    return any(_is_numeric_series(arg) for arg in arguments)


def _declares_a_body_quantity(name: str, info: FieldInfo) -> bool:
    """A name token naming a body quantity or a body unit, or a body unit in the description."""
    tokens = {token for token in name.casefold().split("_") if token}
    if tokens & (PHYSIOLOGICAL_QUANTITIES | PHYSIOLOGICAL_UNITS):
        return True
    return PHYSIOLOGICAL_UNIT_SYMBOL.search(info.description or "") is not None


def _reads(name: str, info: FieldInfo) -> bool:
    """Say whether a request field carries a reading, failing closed on unlabelled series.

    A biometric name always counts. A number, or a list of numbers or models, counts when its
    name is a generic reading name or declares a body quantity or unit. A series of numbers
    that declares neither counts too, until its operation is classified.
    """
    annotation = info.annotation
    tokens = set(name.casefold().split("_"))
    if tokens & {"evs", "iaf"} or name in {
        "individual_alpha_freq",
        "alpha_peak",
        "measured_effect",
    }:
        return True
    if BIOMETRIC_FIELD.match(name):
        return True
    if _holds_numbers_or_models(annotation) and (
        READING_NAME.match(name) is not None or _declares_a_body_quantity(name, info)
    ):
        return True
    return _is_numeric_series(annotation)


def _model_hits(annotation: Any, seen: frozenset[type]) -> list[str]:
    """Return the reading field names of a body annotation, nested models included."""
    if typing.get_origin(annotation) is not None:
        return [hit for arg in typing.get_args(annotation) for hit in _model_hits(arg, seen)]
    if not _is_model(annotation):
        return []
    if annotation in seen:
        return []
    hits: list[str] = []
    for name, field in _fields(annotation).items():
        if _reads(name, field):
            hits.append(name)
        hits += _model_hits(field.annotation, seen | {annotation})
    return hits


def _biometric_fields(route: APIRoute) -> list[str]:
    """Find readings in registered query parameters and nested bodies."""
    hits = [p.name for p in route.dependant.query_params if _reads(p.name, p.field_info)]
    for param in route.dependant.body_params:
        if _reads(param.name, param.field_info):
            hits.append(param.name)
        hits += _model_hits(param.field_info.annotation, frozenset())
    return hits


def _checks_the_biometric_purpose(node: ast.AST) -> bool:
    """A ``require_processing_allowed`` call, bare or module-qualified, naming ``PUR-BIOMETRIC``.

    The purpose may be passed by position or as a keyword.
    """
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
    return name == "require_processing_allowed" and any(
        isinstance(arg, ast.Constant) and arg.value == "PUR-BIOMETRIC" for arg in arguments
    )


def _references_gate(endpoint: Callable[..., Any]) -> bool:
    """Inspect the operation for a purpose check or a registered gate."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    return any(
        (isinstance(node, ast.Name) and node.id in GATE_NAMES)
        or _checks_the_biometric_purpose(node)
        for node in ast.walk(tree)
    )


SCANNED: dict[Operation, list[str]] = {
    operation: fields for operation, route in ROUTES.items() if (fields := _biometric_fields(route))
}
"""The reading fields of every operation the scan sees, computed once."""


_MAPPINGS = (dict, Mapping, MutableMapping)


def _is_free_form_mapping(annotation: Any) -> bool:
    """A mapping whose values are not models: readings could hide under any key."""
    origin = typing.get_origin(annotation)
    if annotation in _MAPPINGS or origin in _MAPPINGS:
        arguments = typing.get_args(annotation)
        value = arguments[1] if len(arguments) == 2 else Any
        return not _is_model(value)
    return False


def _free_form_paths(annotation: Any, prefix: str, seen: frozenset[type]) -> list[str]:
    """Return the paths of a body annotation that are free-form mappings or ``Any``."""
    here = prefix or "<body>"
    if annotation is Any or _is_free_form_mapping(annotation):
        return [here]
    if typing.get_origin(annotation) is not None:
        return [
            path
            for argument in typing.get_args(annotation)
            if argument not in (Ellipsis, type(None))
            for path in _free_form_paths(argument, prefix, seen)
        ]
    if not _is_model(annotation) or annotation in seen:
        return []
    # A model that keeps unknown keys takes any field a caller names.
    extra = (
        [f"{here}.<extra>"]
        if getattr(annotation, "model_config", {}).get("extra") == "allow"
        else []
    )
    return extra + [
        path
        for name, field in _fields(annotation).items()
        for path in _free_form_paths(
            field.annotation, f"{prefix}.{name}" if prefix else name, seen | {annotation}
        )
    ]


FREE_FORM: dict[Operation, list[str]] = {
    operation: paths
    for operation, route in ROUTES.items()
    if operation[0] in {"POST", "PUT", "PATCH"}
    and (
        paths := [
            path
            for param in route.dependant.body_params
            for path in _free_form_paths(param.field_info.annotation, "", frozenset())
        ]
    )
}
"""The free-form paths of every writing operation whose body holds a free-form mapping."""


def _inventory_failures(
    gated: frozenset[Operation],
    free_form_not_readings: Mapping[Operation, str] = FREE_FORM_NOT_READINGS,
) -> list[tuple[Operation, str]]:
    """Return what the inventory refuses for the given lists, the other lists as they are.

    An operation the scan sees must be in a list; an operation seen only by hand must be gated;
    an operation with a free-form body must be gated, pending, or explained.
    """
    listed = gated | PENDING.keys() | NOT_READINGS.keys()
    failures = [
        (operation, "unlisted: " + ", ".join(fields))
        for operation, fields in SCANNED.items()
        if operation not in listed
    ]
    failures += [
        (operation, "seen by hand but not gated")
        for operation in SEEN_BY_HAND
        if operation not in gated
    ]
    failures += [
        (operation, "free-form body unclassified: " + ", ".join(paths))
        for operation, paths in FREE_FORM.items()
        if operation not in listed and operation not in free_form_not_readings
    ]
    return sorted(failures)


def test_every_operation_with_biometric_fields_is_listed() -> None:
    """A new route that takes readings must be gated, pending with a reason, or explained."""
    assert _inventory_failures(GATED) == []


def test_every_gated_operation_is_seen_by_the_scan_or_by_hand() -> None:
    """A gated operation the scan cannot see is listed by hand, with the reason it cannot."""
    unseen = sorted(GATED - SCANNED.keys() - SEEN_BY_HAND.keys())
    assert unseen == []
    assert sorted(SEEN_BY_HAND.keys() & SCANNED.keys()) == []
    assert all(reason.strip() for reason in SEEN_BY_HAND.values())


@pytest.mark.parametrize("operation", sorted(GATED))
def test_dropping_any_gated_operation_fails_the_inventory(operation: Operation) -> None:
    """Taking any one operation off the gated list is refused by the inventory."""
    failures = _inventory_failures(GATED - {operation})
    assert [failure for failure in failures if failure[0] == operation]


def test_the_lists_are_disjoint_and_name_real_routes() -> None:
    """An operation is in one list only, and every entry is a registered route."""
    assert not GATED & PENDING.keys()
    assert not GATED & NOT_READINGS.keys()
    assert not PENDING.keys() & NOT_READINGS.keys()
    free_form = FREE_FORM_NOT_READINGS.keys()
    assert not free_form & (GATED | PENDING.keys() | NOT_READINGS.keys())
    stale = sorted((GATED | PENDING.keys() | NOT_READINGS.keys() | free_form) - ROUTES.keys())
    assert stale == []
    assert all(
        reason.strip()
        for reason in (*PENDING.values(), *NOT_READINGS.values(), *FREE_FORM_NOT_READINGS.values())
    )


class _Readings(BaseModel):
    """A model whose fields are all typed, nested inside a free-form one below."""

    rr_ms: list[float]


class _KeepsUnknownKeys(BaseModel):
    """A model that stores any field a caller names."""

    model_config = {"extra": "allow"}

    label: str
    nested: _Readings | None = None


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (dict[str, Any], ["<body>"]),
        (Mapping[str, float], ["<body>"]),
        (MutableMapping[str, float], ["<body>"]),
        (Any, ["<body>"]),
        (list[dict[str, float]], ["<body>"]),
        (dict[str, _Readings], []),
        (_Readings, []),
        (_KeepsUnknownKeys, ["<body>.<extra>"]),
        (list[_KeepsUnknownKeys] | None, ["<body>.<extra>"]),
    ],
)
def test_free_form_paths_cover_every_way_to_name_a_field(
    annotation: Any, expected: list[str]
) -> None:
    """Mappings, ``Any`` and models that keep unknown keys are free-form; typed models are not."""
    assert _free_form_paths(annotation, "", frozenset()) == expected


def test_every_free_form_not_readings_entry_has_a_free_form_body() -> None:
    """An entry is only kept while its operation still has a free-form body to explain."""
    assert sorted(FREE_FORM_NOT_READINGS.keys() - FREE_FORM.keys()) == []


@pytest.mark.parametrize("operation", sorted(FREE_FORM_NOT_READINGS))
def test_dropping_any_free_form_classification_fails_the_inventory(operation: Operation) -> None:
    """Taking any operation off the free-form list leaves its free-form body unclassified."""
    reduced = {op: why for op, why in FREE_FORM_NOT_READINGS.items() if op != operation}
    failures = _inventory_failures(GATED, reduced)
    assert [failure for failure in failures if failure[0] == operation]


@pytest.mark.parametrize("operation", sorted(GATED))
def test_a_gated_endpoint_checks_the_choice(operation: Operation) -> None:
    """The endpoint of a gated operation references the biometric gate."""
    assert _references_gate(ROUTES[operation].endpoint), operation


@pytest.mark.parametrize("operation", sorted(PENDING))
def test_a_pending_endpoint_does_not_check_yet(operation: Operation) -> None:
    """A pending operation that starts checking the choice must move to the gated list."""
    assert not _references_gate(ROUTES[operation].endpoint), operation


def test_the_scan_sees_nested_and_body_fields() -> None:
    """The scan reaches nested body models and the fields of a body model, not only names."""
    assert _biometric_fields(ROUTES[("POST", "/api/v1/ans/session/update")])
    assert "rmssd" in _biometric_fields(ROUTES[("POST", "/api/v1/ans/classify")])
    assert _biometric_fields(ROUTES[("GET", "/api/v1/ans/protocols")]) == []


def test_the_scan_sees_generic_reading_names_on_numeric_and_list_fields() -> None:
    """An EEG ``signal``, EEG ``voltage`` and glucose ``readings`` are seen; a string is not."""
    assert _biometric_fields(ROUTES[("POST", "/api/v1/biometrics/eeg/band_powers")]) == ["signal"]
    assert _biometric_fields(ROUTES[("POST", "/api/v1/evs/sample")]) == ["voltage"]
    assert _biometric_fields(ROUTES[("POST", "/api/v1/cgm/summary")]) == ["readings"]
    assert _biometric_fields(ROUTES[("POST", "/api/v1/operations/observations")]) == []
    assert _biometric_fields(ROUTES[("POST", "/api/v1/notifications/rules/evaluate")]) == []


def test_a_direct_purpose_check_counts_as_the_gate() -> None:
    """The passport's EEG measurement checks ``PUR-BIOMETRIC`` without the shared wrapper."""
    endpoint = ROUTES[("POST", "/api/v1/calibration/passport/iaf-from-eeg")].endpoint
    assert _references_gate(endpoint)
    assert _references_gate(ROUTES[("POST", "/api/v1/calibration/passport")].endpoint)


@pytest.mark.parametrize(
    ("call", "checks"),
    [
        ('require_processing_allowed(user, "PUR-BIOMETRIC", action, rights)', True),
        ('privacy.require_processing_allowed(user, purpose="PUR-BIOMETRIC")', True),
        ('require_processing_allowed(user, "PUR-PERSONALISE", action, rights)', False),
        ('record_purpose(user, "PUR-BIOMETRIC")', False),
    ],
)
def test_the_purpose_check_is_recognised_in_every_call_form(call: str, checks: bool) -> None:
    """Bare and module-qualified calls count, by position or keyword; other purposes do not."""
    node = ast.parse(call, mode="eval").body
    assert _checks_the_biometric_purpose(node) is checks


def _query_readings(route: APIRoute) -> list[str]:
    """List reading names that could be exposed in a URL."""
    return [p.name for p in route.dependant.query_params if _reads(p.name, p.field_info)]


def test_no_operation_takes_readings_in_the_query_string() -> None:
    """Readings travel in request bodies; proxies and access logs keep every query string."""
    in_query = sorted(
        (operation, names)
        for operation, route in ROUTES.items()
        if (names := _query_readings(route))
    )
    assert in_query == []


class _SignalShapes(BaseModel):
    """Request fields of sensor units the name list alone did not see."""

    veog_uv: list[float]
    heog_uv: list[float] | None = None
    thoracic: list[float]
    abdominal: list[float]
    etco2_mmhg: float
    co2_mmhg: list[float]
    ecg_r_peak_times_s: list[float]
    scg_z_g: list[float]
    ppg_signal: list[float]
    pupil_diameter_mm: float
    pat_ms: float
    band_a: float = Field(description="Raw band potential in µV")
    channel_a: list[list[float]]


class _NotReadings(BaseModel):
    """Fields that look numeric but name no body quantity, no body unit and no series."""

    pulse_hz: float
    has_heart_condition: bool
    duration_hr: float
    threshold_ms: float
    tempo: float = Field(description="Tempo in beats per minute")
    label: str
    weights_by_name: dict[str, float]


def test_the_scan_sees_body_quantities_units_and_unlabelled_series() -> None:
    """Fields named for a body quantity or unit, or holding an unlabelled series, are readings."""
    assert sorted(_model_hits(_SignalShapes, frozenset())) == sorted(_SignalShapes.model_fields)


def test_the_scan_leaves_settings_and_free_form_fields_alone() -> None:
    """An audio pulse rate, a flag, an hour, a timeout, a tempo, text and a dictionary are not."""
    assert _model_hits(_NotReadings, frozenset()) == []


def test_the_vocabulary_is_lower_case_single_tokens() -> None:
    """Quantity and unit tokens are matched against lower-case, underscore-split names."""
    for token in PHYSIOLOGICAL_QUANTITIES | PHYSIOLOGICAL_UNITS:
        assert token == token.casefold().strip("_") and "_" not in token, token


class _AssessmentHistory(TypedDict, total=False):
    """Nested measurements and annotations in a recursive typed body."""

    hrv_coherence: float
    context: dict[str, str]
    previous: list[_AssessmentHistory]


def test_typed_dictionary_readings_and_free_form_keys() -> None:
    """Find nested readings and unstructured context without following cycles."""
    assert _model_hits(list[_AssessmentHistory], frozenset()) == ["hrv_coherence"]
    assert _free_form_paths(list[_AssessmentHistory], "history", frozenset()) == ["history.context"]


def test_profile_preferences_and_rule_conditions() -> None:
    """Profile updates keep caller-chosen keys while rule conditions have fixed fields."""
    profile = ("PUT", "/api/v3/localization/accessibility/profile/{path_user_id}")
    rules = ("POST", "/api/v1/notifications/rules")
    assert FREE_FORM[profile] == ["preferences"]
    assert rules in ROUTES and rules not in FREE_FORM
