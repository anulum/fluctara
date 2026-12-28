# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Official BIDS validator reports
"""Read BIDS validator reports from live runs or archived command output."""

from __future__ import annotations

import json
import re
from typing import Any


def extract_official_validator_errors(payload: dict[str, Any]) -> list[str]:
    """Extract formatted error messages from legacy v1 or Deno v2/v3 validator JSON.

    Parameters
    ----------
    payload : dict[str, Any]
        Parsed JSON object returned by ``bids-validator --json``.

    Returns
    -------
    list[str]
        One formatted string per reported BIDS error (warnings are excluded).
    """
    issues = payload.get("issues", {})
    if not isinstance(issues, dict):
        return []
    formatted: list[str] = []
    legacy_errors = issues.get("errors")
    if isinstance(legacy_errors, list):
        for err in legacy_errors:
            if isinstance(err, dict):
                key = err.get("key", "BIDS_ERROR")
                reason = err.get("reason", "Official BIDS validation error.")
                formatted.append(f"Official bids-validator [{key}]: {reason}")
            else:
                formatted.append(f"Official bids-validator: {err}")

    schema_issues = issues.get("issues")
    code_messages = issues.get("codeMessages")
    code_msg_map = code_messages if isinstance(code_messages, dict) else {}
    if isinstance(schema_issues, list):
        for entry in schema_issues:
            if not isinstance(entry, dict):
                continue
            severity = entry.get("severity", "error")
            if severity != "error":
                continue
            code = str(entry.get("code") or "BIDS_ERROR")
            location = str(entry.get("location") or "").strip()
            detail = str(
                entry.get("issueMessage")
                or code_msg_map.get(code)
                or "Official BIDS validation error."
            ).strip()
            loc_prefix = f"{location}: " if location else ""
            formatted.append(f"Official bids-validator [{code}]: {loc_prefix}{detail}")
    return formatted


def extract_official_validator_hed_warnings(payload: dict[str, Any]) -> list[str]:
    """Extract formatted HED warnings from Deno v2/v3 validator JSON output.

    Parameters
    ----------
    payload : dict[str, Any]
        Parsed JSON object returned by ``bids-validator --json``.

    Returns
    -------
    list[str]
        One formatted string per reported ``HED_WARNING`` entry.
    """
    issues = payload.get("issues", {})
    if not isinstance(issues, dict):
        return []
    schema_issues = issues.get("issues")
    if not isinstance(schema_issues, list):
        return []
    formatted: list[str] = []
    for entry in schema_issues:
        if not isinstance(entry, dict) or entry.get("severity") != "warning":
            continue
        code = str(entry.get("code") or "")
        if code != "HED_WARNING":
            continue
        sub_code = str(entry.get("subCode") or "").strip()
        location = str(entry.get("location") or "").strip()
        detail = str(entry.get("issueMessage") or "Official BIDS HED warning.").strip()
        tag = f"{code}/{sub_code}" if sub_code else code
        loc_prefix = f"{location}: " if location else ""
        formatted.append(f"Official bids-validator [{tag}]: {loc_prefix}{detail}")
    return formatted


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Prevent a second field from overwriting a reported failure."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field in JSON report.")
    return fields


def _report_object(output: str) -> dict[str, Any]:
    """Read a terminal report after any warnings and complete progress objects."""
    decoder = json.JSONDecoder(object_pairs_hook=_unique_fields)
    # Never resynchronise inside a damaged report. A nested object may look clean.
    object_start = re.compile(r'\{\s*"')
    end = 0
    while match := object_start.search(output, end):
        try:
            payload, end = decoder.raw_decode(output, match.start())
        except ValueError, RecursionError:
            break
        if isinstance(payload, dict) and "issues" in payload:
            if output[end:].strip():
                break
            return payload
    raise ValueError("Official bids-validator did not emit a parseable JSON report.")


def _valid_issue_lists(issues: object) -> bool:
    """Require a recognised list and an unambiguous severity for each schema issue."""
    if not isinstance(issues, dict) or not ("errors" in issues or "issues" in issues):
        return False
    entries = issues.get("issues", [])
    if not isinstance(issues.get("errors", []), list) or not isinstance(entries, list):
        return False
    return all(
        isinstance(entry, dict)
        and isinstance(entry.get("code"), str)
        and entry["code"].strip()
        and entry.get("severity", "error") in ("error", "warning", "ignore")
        for entry in entries
    )


def parse_official_bids_validator_report(output: str, *, returncode: int = 0) -> tuple[str, ...]:
    """Read validation errors from the official CLI's JSON output and exit status.

    Parameters
    ----------
    output : str
        Captured JSON, optionally preceded by warnings or progress messages.
    returncode : int
        Exit status of the validation command. Supply it when reviewing saved output.

    Returns
    -------
    tuple[str, ...]
        The reported errors, or a diagnostic for an unusable report or failed command.
        Only a successful command with a recognised, error-free report returns an
        empty tuple.
    """
    failure = f"Official bids-validator failed (rc={returncode})"
    try:
        payload = _report_object(output)
    except ValueError as exc:
        return (f"{failure}: {exc}",)
    errors = extract_official_validator_errors(payload)
    if errors:
        return tuple(errors)
    if not _valid_issue_lists(payload["issues"]):
        return (f"{failure}: Invalid issue list in JSON report.",)
    if returncode:
        return (f"{failure}: No validation errors reported.",)
    return ()
