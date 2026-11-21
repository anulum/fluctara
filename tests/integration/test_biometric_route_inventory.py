# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every route that receives biometric values is accounted for
"""Every REST operation whose request carries a biometric field is gated, pending or explained.

The scan walks every registered router, every query parameter and every field of the request
body models, nested models included, and matches the names against
:data:`fluctara.privacy.biometric_routes.BIOMETRIC_FIELD`, and generic reading names
(:data:`~fluctara.privacy.biometric_routes.READING_NAME`) on fields that hold a number or a list
of numbers or models. A gated endpoint must reference one of
:data:`~fluctara.privacy.biometric_routes.GATE_NAMES`, or call ``require_processing_allowed``
with ``"PUR-BIOMETRIC"``, and a pending one must not, so moving an operation between the lists
is forced by the code.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
import typing
from collections.abc import Callable, Iterable
from typing import Any

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from fluctara.api.v1.registry import ROUTERS
from fluctara.privacy.biometric_routes import (
    BIOMETRIC_FIELD,
    GATE_NAMES,
    GATED,
    NOT_READINGS,
    PENDING,
    READING_NAME,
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
    routes: dict[Operation, APIRoute] = {}
    for lazy in ROUTERS:
        _collect(lazy.load().routes, "", routes)
    return routes


ROUTES = _routes()


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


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


def _reads(name: str, annotation: Any) -> bool:
    """A biometric name, or a generic reading name on a numeric or list field."""
    if BIOMETRIC_FIELD.match(name):
        return True
    return READING_NAME.match(name) is not None and _holds_numbers_or_models(annotation)


def _model_hits(annotation: Any, seen: frozenset[type]) -> list[str]:
    """Return the reading field names of a body annotation, nested models included."""
    if typing.get_origin(annotation) is not None:
        return [hit for arg in typing.get_args(annotation) for hit in _model_hits(arg, seen)]
    if not _is_model(annotation):
        return []
    if annotation in seen:
        return []
    hits: list[str] = []
    for name, field in annotation.model_fields.items():
        if _reads(name, field.annotation):
            hits.append(name)
        hits += _model_hits(field.annotation, seen | {annotation})
    return hits


def _biometric_fields(route: APIRoute) -> list[str]:
    hits = [p.name for p in route.dependant.query_params if _reads(p.name, p.field_info.annotation)]
    for param in route.dependant.body_params:
        if _reads(param.name, param.field_info.annotation):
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
    tree = ast.parse(textwrap.dedent(inspect.getsource(endpoint)))
    return any(
        (isinstance(node, ast.Name) and node.id in GATE_NAMES)
        or _checks_the_biometric_purpose(node)
        for node in ast.walk(tree)
    )


def test_every_operation_with_biometric_fields_is_listed() -> None:
    """A new route that takes readings must be gated, pending with a reason, or explained."""
    listed = GATED | PENDING.keys() | NOT_READINGS.keys()
    unlisted = sorted(
        (operation, fields)
        for operation, route in ROUTES.items()
        if (fields := _biometric_fields(route)) and operation not in listed
    )
    assert unlisted == []


def test_the_lists_are_disjoint_and_name_real_routes() -> None:
    """An operation is in one list only, and every entry is a registered route."""
    assert not GATED & PENDING.keys()
    assert not GATED & NOT_READINGS.keys()
    assert not PENDING.keys() & NOT_READINGS.keys()
    stale = sorted((GATED | PENDING.keys() | NOT_READINGS.keys()) - ROUTES.keys())
    assert stale == []
    assert all(reason.strip() for reason in (*PENDING.values(), *NOT_READINGS.values()))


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
    assert not _references_gate(ROUTES[("POST", "/api/v1/calibration/passport")].endpoint)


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
    return [p.name for p in route.dependant.query_params if BIOMETRIC_FIELD.match(p.name)]


def test_no_operation_takes_readings_in_the_query_string() -> None:
    """Readings travel in request bodies; proxies and access logs keep every query string."""
    in_query = sorted(
        (operation, names)
        for operation, route in ROUTES.items()
        if (names := _query_readings(route))
    )
    assert in_query == []
