# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Localised labels and warnings in public site scripts
"""Compile edition scripts with verified counters and player warning languages."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

from tools.public_atlas_addresses import ATLAS_VALUES, atlas_edits
from tools.public_locale_passages import PassagePolicy

# Catalogues supply text and placeholder order. Only these script expressions
# may supply the matching values.
RUNTIME_VALUES = {
    "main.js": {
        "visible": "visible",
        "total": "evidenceCards.length",
        "value": "coherence.toFixed(2)",
        "level": "label.toLowerCase()",
    },
    **ATLAS_VALUES,
}


def runtime_label(filename: str, source: str, target: str) -> str:
    """Quote a translated label and bind its values in the owning script."""
    bindings = RUNTIME_VALUES.get(filename, {})
    names = re.findall(r"\{([a-z]+)\}", source)
    fields = re.findall(r"\{([^{}]*)\}", target)
    if sorted(names) != sorted(fields) or not set(names).issubset(bindings):
        raise ValueError(f"Invalid counter placeholders in {filename}: {source}")
    code = json.dumps(target, ensure_ascii=False)
    for name in names:
        code += f'.replace("{{{name}}}", {bindings[name]})'
    return code


def rewrite_runtime(filename: str, script: str, replacements: dict[str, str]) -> str:
    """Substitute reviewed expressions once, without changing inserted text."""
    # Some labels are suffixes of longer expressions. Match the longest first
    # and never reprocess text inserted by a translation.
    pattern = re.compile("|".join(map(re.escape, sorted(replacements, key=len, reverse=True))))
    missing = replacements.keys() - set(pattern.findall(script))
    if missing:
        raise ValueError(f"Runtime source changed: {filename}: {min(missing)}")
    return pattern.sub(lambda match: replacements[match.group()], script)


def compile_runtime(
    site: Path,
    out: Path,
    runtime: dict[str, dict[str, str]],
    translate: Callable[[str], str],
    policy: PassagePolicy,
) -> set[str]:
    """Write each edition script and return player states which stay in English."""
    (out / "js").mkdir(parents=True, exist_ok=True)
    lang = out.name
    english: set[str] = set()
    policy.check("runtime.json", [runtime, policy.preview])
    states = {label: state for state, label in policy.preview.items()}
    for filename, expressions in runtime.items():
        script = (site / "js" / filename).read_text(encoding="utf-8")
        atlas, constants = atlas_edits(site, filename, lang, translate)
        replacements = {}
        for expression, source in expressions.items():
            target = translate(source)
            label = runtime_label(filename, source, target)
            if (
                filename == "preview.js"
                and source in states
                and not policy.reviewed(expression, lang, [target])
            ):
                # Keep the original expression, including its exact punctuation.
                english.add(states[source])
                label = expression
            replacements[expression] = label
        replacements.update(atlas)
        output = rewrite_runtime(filename, script, replacements) + constants
        (out / "js" / filename).write_text(output, encoding="utf-8")
    return english
