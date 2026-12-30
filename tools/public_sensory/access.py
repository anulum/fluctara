# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Model requirements and local recording formats on Sensory
"""Render links from the body map to the same model evidence that the app reads."""

from __future__ import annotations

from collections.abc import Iterator
from html import escape
from typing import TYPE_CHECKING

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceTransport,
    DeviceType,
)
from fluctara.devices.catalog_reference import (
    BOARD_SOURCE,
    BRAINFLOW_VERSION,
    PROFILES,
    REVIEWED_ON,
    board_references,
)
from tools.public_sensory_content import PLAIN_STATUS_LABELS

if TYPE_CHECKING:
    from fluctara.devices._catalog_sources import AccessProfile
    from fluctara.devices.catalog import DeviceInfo
    from fluctara.devices.catalog_reference import BoardReference

_ROOT = "/sensory/devices/"
_BOARDS = _ROOT + "boards/"
_SIGNALS = _ROOT + "signals/"
_ACCOUNTS = _ROOT + "accounts/"
_FILES = _ROOT + "recordings/"
_TITLES = {
    _BOARDS: "Boards and headsets",
    _SIGNALS: "Sensors and signals",
    _ACCOUNTS: "Accounts and apps",
    _FILES: "Recording formats",
}
_LEADS = {
    _BOARDS: "Match the model, connection and firmware before choosing an input.",
    _SIGNALS: "Check which signal the device exposes and what the browser can read.",
    _ACCOUNTS: (
        "Check what an account can share. Importing saved records does not enable live feedback."
    ),
    _FILES: "Match the original BrainFlow board ID before opening a local recording.",
}


def _family(device: DeviceInfo) -> str:
    """Group by interface, independently of whether a connection is available."""
    transports = {path.transport for path in device.paths}
    if DeviceTransport.BRAINFLOW_LOCAL in transports:
        return _BOARDS
    if DeviceTransport.WEB_BLUETOOTH in transports:
        return _SIGNALS
    if device.category in {DeviceCategory.WEARABLE, DeviceCategory.METABOLIC}:
        return _ACCOUNTS
    return _SIGNALS


def profile_url(device_type: str) -> str:
    """Use one permanent fragment per model even when several share conditions."""
    return _family(DEVICE_CATALOG[DeviceType(device_type)]) + "#" + device_type


def reference_nav(current: str) -> str:
    """Expose the supporting documents without requiring a script or a search."""
    links = []
    for route, title in _TITLES.items():
        active = ' aria-current="page"' if route == current else ""
        links.append(f'<a href="{route}"{active}>{title}</a>')
    return '<nav class="ref-links" aria-label="Device guides">' + "".join(links) + "</nav>"


def _model(key: str) -> str:
    device = DEVICE_CATALOG[DeviceType(key)]
    label = PLAIN_STATUS_LABELS[device.integration.value]
    if device.brainflow_replayable and not device.brainflow_connectable:
        label = "Local file only · no live connection"
    board = ""
    if device.board_id >= 0:
        board = f' <a href="{_FILES}#board-{device.board_id}">ID {device.board_id}</a>'
    return (
        f'<li id="{key}" tabindex="-1">{escape(device.display_name)}{board}'
        f"<small>{escape(label)}</small></li>"
    )


def _profile(profile: AccessProfile) -> str:
    notes = (
        ("Account", profile.account),
        ("Terms", profile.terms),
        ("Availability", profile.availability),
        ("Regions", profile.regions),
    )
    fields = "".join(f"<dt>{name}</dt><dd>{escape(value)}</dd>" for name, value in notes)
    sources = "".join(
        f'<a href="{escape(url)}" rel="noreferrer">{escape(label)}</a>'
        for label, url in profile.sources
    )
    return (
        f"<article><h2>{escape(profile.title)}</h2>\n"
        '<ul class="ref-models">'
        + "".join(_model(key) for key in profile.devices)
        + f"</ul><p>{escape(profile.protocol)}</p><dl>{fields}</dl>"
        + f'<div class="ref-sources"><strong>Sources</strong>{sources}</div>'
        + '<a href="#sites">Back to models</a></article>'
    )


def _model_groups(route: str) -> str:
    profiles = sorted(
        (p for p in PROFILES if _family(DEVICE_CATALOG[DeviceType(p.devices[0])]) == route),
        key=lambda p: p.title.casefold(),
    )
    links = "".join(f'<a href="#{p.devices[0]}">{escape(p.title)}</a>' for p in profiles)
    return (
        f'<nav id="sites" tabindex="-1" aria-label="Models">{links}</nav><div class="ref-profiles">'
        + "".join(_profile(profile) for profile in profiles)
        + "</div>"
    )


def _format(row: BoardReference, status: str) -> str:
    name = escape(row["display_name"])
    device = row["device_type"]
    if device is not None:
        name = f'<a href="{profile_url(device)}">{name}</a>'
    board = row["board_id"]
    return (
        f'<li id="board-{board}" tabindex="-1"><span>ID {board}</span>'
        f"<div>{name}<small>{status}</small></div></li>"
    )


def _recordings() -> str:
    # Keep the status on each row too. A direct link can land below its heading.
    labels = {
        (True, True): "Local adapter and file replay",
        (False, True): "File replay only",
        (True, False): "Local adapter only",
        (False, False): "No local adapter or file replay",
    }
    groups: dict[str, list[str]] = {title: [] for title in labels.values()}
    for row in board_references():
        label = labels[row["local_adapter"], row["file_replay"]]
        groups[label].append(_format(row, label))
    sections = "".join(
        f"<section><h2>{title} ({len(entries)})</h2>"
        f'<ul class="ref-boards">{"".join(entries)}</ul></section>'
        for title, entries in groups.items()
        if entries
    )
    return (
        f'<p>These entries describe <a href="{BOARD_SOURCE}" rel="noreferrer">'
        f"BrainFlow {BRAINFLOW_VERSION} layouts</a>. A file reader cannot connect to the "
        "original device. Replay uses the local Python interface and requires consent. "
        "The installed driver determines which presets are available.</p>" + sections
    )


def reference_sections() -> Iterator[tuple[str, str, str, str]]:
    """Yield the title, lead and body of every public reference document."""
    for route, title in _TITLES.items():
        content = _recordings() if route == _FILES else _model_groups(route)
        reviewed = f'<p class="ref-date">Sources checked <time>{REVIEWED_ON}</time></p>'
        yield route, title, _LEADS[route], reviewed + content
