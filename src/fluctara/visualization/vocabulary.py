# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual vocabulary
"""One name per figure, one per colour, one per curve, and where each one lives.

Four layers grew four vocabularies for the same handful of ideas, and only
``warm`` and ``cool`` appeared in more than one of them. The demo drew twelve
figures; :class:`~fluctara.cymatics.generator.PatternType` named five; the
entrainment controller named five *curves* that are not figures at all; and the
REST endpoint published its own hard-coded copy of that list. Nothing bound any
of them together, so the site could offer a figure no renderer could produce and
nobody would find out until a buyer asked for it.

The drift was not carelessness — it is what happens when the same word means a
different thing on each side. This module separates the axes that were being
conflated:

**Figures** are what is drawn. **Schemes** are what colour it is drawn in.
**Modulations** are how brightness varies over time. A figure has no rate; a
modulation has no shape. ``entrainment`` looked like a thirteenth figure only
because it is a modulation with no figure underneath it — full-field flicker —
which is precisely why :class:`~fluctara.contracts.build_to_order.VisualBound`
forbids a sold package to contain it.

Every name here also records **where it can be produced** and **whether it may be
sold**, because those are different questions and the demo answered neither. A
figure the browser draws and the server cannot render is not a feature; it is a
promise with nothing behind it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class VocabularyError(ValueError):
    """A name that no layer of this system agrees on."""


class RenderPath(StrEnum):
    """Where a figure can actually be produced.

    ``SERVER`` means :class:`~fluctara.cymatics.generator.CymaticsGenerator`
    produces the field, so it can go into a delivered video. ``BROWSER`` means
    only the preview player draws it, so today it can be shown and not sold.
    """

    SERVER = "server"
    BROWSER = "browser"


class SaleState(StrEnum):
    """Whether a figure may appear in something a buyer receives.

    ``RENDER_GAP`` is an engineering shortfall and can be closed by writing the
    renderer. ``CONTRACT_CONFLICT`` cannot: the envelope forbids it, and the
    only honest resolutions are to change the envelope deliberately or to stop
    showing it.

    ``CONSENT_GATED`` sits between them and is the state a measurement puts a
    figure in. The figure draws correctly and there is no gap to close; it fails
    the photosensitivity screening in a way its own construction causes, so it
    plays where a person is present, warned and able to stop, and does not go
    into a file that will be replayed by someone who was not asked.
    """

    DELIVERABLE = "deliverable"
    RENDER_GAP = "render_gap"
    CONSENT_GATED = "consent_gated"
    CONTRACT_CONFLICT = "contract_conflict"


class FigureCategory(StrEnum):
    """Whether a figure depicts a signal, an artistic field or a visual stimulus."""

    SIGNAL = "signal"
    ARTISTIC = "artistic"
    STIMULUS = "stimulus"


@dataclass(frozen=True)
class Figure:
    """A shape the player can draw, and what stands behind it."""

    name: str
    title: str
    render_path: RenderPath
    sale_state: SaleState
    category: FigureCategory
    #: The implementation that produces it. Several figures share one — closing
    #: a gap is per implementation, not per name.
    implementation: str
    note: str


@dataclass(frozen=True)
class ProposedFigure:
    """A requested view with no verified gallery renderer or preview."""

    name: str
    title: str
    category: FigureCategory
    unavailable_reason: str


@dataclass(frozen=True)
class Scheme:
    """A colour a figure or a flash is drawn in."""

    name: str
    title: str
    #: ``None`` where the colour is not a fixed triple: ``brand`` reads the
    #: page's accent token, ``spectrum`` cycles through hue.
    rgb: tuple[int, int, int] | None
    #: Whether a visitor can pick it. ``cool`` is reachable only because the
    #: ``beta_focus`` entrainment profile names it, which is why deleting it as
    #: dead code would have been wrong.
    selectable: bool


@dataclass(frozen=True)
class Modulation:
    """A brightness curve over one cycle."""

    name: str
    title: str
    #: Whether the REST surface publishes it as a choice.
    published: bool
    note: str


#: The twelve views the preview player offers, in the order the site lists them.
#:
#: Six of them exist only in the browser, but they are not six pieces of work:
#: ``concentric`` is ``membrane`` driven at angular order zero, and the two
#: spirals are one field with the handedness flipped. Four implementations cover
#: all six, and all four sit on the same field machinery the server already runs
#: for ``chladni`` and ``faraday``.
FIGURES: tuple[Figure, ...] = (
    Figure(
        name="lissajous",
        title="Lissajous",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.SIGNAL,
        implementation="lissajous",
        note=(
            "Left channel on X, right on Y. For a binaural pair the figure "
            "rotates at exactly the beat frequency, so it draws the thing being "
            "bought rather than illustrating it."
        ),
    ),
    Figure(
        name="oscilloscope",
        title="Oscilloscope",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.SIGNAL,
        implementation="oscilloscope",
        note="Both channels as separate traces against time.",
    ),
    Figure(
        name="spectrum",
        title="Spectrum",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.SIGNAL,
        implementation="spectrum",
        note="Magnitude against frequency, taken from the audio itself.",
    ),
    Figure(
        name="chladni",
        title="Chladni",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.CONSENT_GATED,
        category=FigureCategory.ARTISTIC,
        implementation="chladni",
        note=(
            "The plate's nodal lines for a mode pair. Advancing the phase "
            "exchanges the two orientations. That was recorded here as moving "
            "the lines without changing overall brightness, and measuring the "
            "whole exchange rather than one frame showed otherwise: the two "
            "modes have nodal sets of different length, so the lit area breathes "
            "by half a turn, and no mode pair from 1 to 6 does better than 1.76. "
            "It plays in the browser behind the consent gate; it is not put in a "
            "file."
        ),
    ),
    Figure(
        name="faraday",
        title="Faraday",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.ARTISTIC,
        implementation="faraday",
        note="A driven fluid surface, as a Bessel profile with angular order three.",
    ),
    Figure(
        name="membrane",
        title="Membrane",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.ARTISTIC,
        implementation="membrane",
        note=(
            "The drumhead eigenmode J_m(k r) cos(m theta), k the n-th zero of "
            "J_m, bounded to its disc."
        ),
    ),
    Figure(
        name="concentric",
        title="Concentric",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.CONSENT_GATED,
        category=FigureCategory.ARTISTIC,
        implementation="membrane",
        note=(
            "The same membrane at angular order zero, where it answers with "
            "rings rather than sectors. Its lit area swings between four and six "
            "times over one exchange, the widest of any figure here, because the "
            "pair mixes two radial modes rather than one mode with itself. That "
            "was carried as a question about appearance until the swing was "
            "screened as what it is — the whole frame changing brightness — and "
            "it is the reason this plays in the browser and is not sold."
        ),
    ),
    Figure(
        name="spiral-right",
        title="Spiral R",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.ARTISTIC,
        implementation="spiral",
        note="A wound phase field, right-handed.",
    ),
    Figure(
        name="spiral-left",
        title="Spiral L",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.ARTISTIC,
        implementation="spiral",
        note="The same field with the handedness flipped. It costs nothing beyond spiral-right.",
    ),
    Figure(
        name="double-spiral",
        title="Double spiral",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.DELIVERABLE,
        category=FigureCategory.ARTISTIC,
        implementation="double-spiral",
        note=(
            "Two spirals of different angular order turning against each other. "
            "Equal orders would collapse the sum into a product, which reads as "
            "pulsing sectors rather than two arms."
        ),
    ),
    Figure(
        name="tunnel",
        title="Tunnel",
        render_path=RenderPath.SERVER,
        sale_state=SaleState.CONSENT_GATED,
        category=FigureCategory.ARTISTIC,
        implementation="tunnel",
        note=(
            "A logarithmic radial phase, so the rings compress toward the centre "
            "the way perspective does. That compression is the figure and also "
            "what stops it being sold: it crowds the rings without limit, "
            "measuring 44 light-dark pairs against the 8 a drifting pattern is "
            "allowed. Unwinding it thins them and starts the lit area swinging "
            "instead, up to six times, because the phase stops being spread "
            "evenly. Both axes were searched; nothing clears both."
        ),
    ),
    Figure(
        name="entrainment",
        title="Entrainment",
        render_path=RenderPath.BROWSER,
        sale_state=SaleState.CONTRACT_CONFLICT,
        category=FigureCategory.STIMULUS,
        implementation="entrainment",
        note=(
            "Not a figure: a full field of colour flashed at a rate. "
            "VisualBound declares full_field_flicker False, so a delivered "
            "package may not contain it however well it renders. Settled on "
            "2026-08-30 by keeping it that way. A tick box is a moment of "
            "consent and the live player has one — a person is there, has read "
            "the warning, and can stop. A file has no such moment: it is "
            "replayed, forwarded, and autoplayed to people who were never "
            "asked, and EN 301 549 clause 10.2.3.1 binds the threshold to the "
            "document rather than to the circumstances it is opened in. So this "
            "plays on the site and is not sold, and the envelope stays closed "
            "at the type level rather than behind a flag someone could set."
        ),
    ),
)


PROPOSED_FIGURES: tuple[ProposedFigure, ...] = (
    ProposedFigure(
        "spectrogram",
        "Spectrogram",
        FigureCategory.SIGNAL,
        "No verified time-frequency renderer is connected to this gallery.",
    ),
    ProposedFigure(
        "stereo-phase",
        "Stereo phase",
        FigureCategory.SIGNAL,
        "Lissajous exists, but a measured stereo-phase view is not verified.",
    ),
    ProposedFigure(
        "mandala",
        "Mandala",
        FigureCategory.ARTISTIC,
        "No verified mandala renderer is connected to this gallery.",
    ),
    ProposedFigure(
        "fractal",
        "Fractal",
        FigureCategory.ARTISTIC,
        "No verified fractal renderer is connected to this gallery.",
    ),
    ProposedFigure(
        "particles",
        "Particles",
        FigureCategory.ARTISTIC,
        "No verified particle renderer is connected to this gallery.",
    ),
)


#: The colours a figure or a flash can be drawn in.
SCHEMES: tuple[Scheme, ...] = (
    Scheme(name="brand", title="Cyan", rgb=None, selectable=True),
    Scheme(name="red", title="Red", rgb=(180, 40, 40), selectable=True),
    Scheme(name="warm", title="Amber", rgb=(255, 140, 50), selectable=True),
    Scheme(name="green", title="Green", rgb=(60, 200, 100), selectable=True),
    Scheme(name="purple", title="Purple", rgb=(150, 80, 200), selectable=True),
    Scheme(name="white", title="White", rgb=(255, 255, 255), selectable=True),
    Scheme(name="spectrum", title="Spectrum", rgb=None, selectable=True),
    Scheme(name="cool", title="Cool", rgb=(100, 180, 255), selectable=False),
)


#: Brightness curves. These are not figures and never were; the confusion
#: between the two axes is most of why four vocabularies grew.
MODULATIONS: tuple[Modulation, ...] = (
    Modulation(
        name="sine_pulse",
        title="Sine Pulse",
        published=True,
        note="A raised sine over the cycle. The default, and what most profiles use.",
    ),
    Modulation(
        name="square_flash",
        title="Square Flash",
        published=True,
        note="On for the duty fraction, off for the rest.",
    ),
    Modulation(
        name="gamma_flicker",
        title="Gamma Flicker",
        published=True,
        note=(
            "Holds, then fades over a tenth of the cycle. Not a square wave: a "
            "hard edge would be a harsher stimulus than the profile was written "
            "to be."
        ),
    ),
    Modulation(
        name="color_cycle",
        title="Colour Cycle",
        published=True,
        note=(
            "Published as a curve, but the browser expresses it on the colour "
            "axis instead, as the spectrum scheme. The two sides disagree about "
            "which axis it belongs to and that is recorded here rather than "
            "papered over."
        ),
    ),
    Modulation(
        name="bilateral",
        title="Bilateral",
        published=True,
        note="Alternates sides rather than driving the whole field together.",
    ),
    Modulation(
        name="gradient_wave",
        title="Gradient Wave",
        published=False,
        note=(
            "A phase-shifted raised cosine the browser implements and no profile "
            "selects. It is unreachable rather than removed, because the legacy "
            "curves are kept exactly."
        ),
    ),
)


FIGURE_NAMES: tuple[str, ...] = tuple(figure.name for figure in FIGURES)
SCHEME_NAMES: tuple[str, ...] = tuple(scheme.name for scheme in SCHEMES)
MODULATION_NAMES: tuple[str, ...] = tuple(item.name for item in MODULATIONS)


def figure(name: str) -> Figure:
    """Return the figure of that name, or refuse a name nothing defines."""

    for candidate in FIGURES:
        if candidate.name == name:
            return candidate
    raise VocabularyError(f"Unknown figure: {name} is not a figure this system draws")


def scheme(name: str) -> Scheme:
    """Return the colour scheme of that name, or refuse an undefined one."""

    for candidate in SCHEMES:
        if candidate.name == name:
            return candidate
    raise VocabularyError(f"Unknown colour scheme: {name} is not one this system offers")


def modulation(name: str) -> Modulation:
    """Return the brightness curve of that name, or refuse an undefined one."""

    for candidate in MODULATIONS:
        if candidate.name == name:
            return candidate
    raise VocabularyError(f"Unknown brightness curve: {name} is not one this system applies")


def deliverable_figures() -> tuple[Figure, ...]:
    """Return the figures that may appear in something a buyer receives."""

    return tuple(f for f in FIGURES if f.sale_state is SaleState.DELIVERABLE)


def consent_gated_figures() -> tuple[Figure, ...]:
    """Return the figures that play only where a person can be warned first.

    These are complete and correct. What keeps them out of a file is a
    measurement, not an omission, so the set is expected to be non-empty and a
    figure moving into it is a finding rather than a regression.
    """

    return tuple(f for f in FIGURES if f.sale_state is SaleState.CONSENT_GATED)


def unclosed_implementations() -> tuple[str, ...]:
    """Return the renderers that would have to be written to close every gap.

    Named per implementation rather than per figure, because six browser-only
    names are produced by four pieces of code and a decision about cost should
    see the smaller number.
    """

    return tuple(
        dict.fromkeys(f.implementation for f in FIGURES if f.sale_state is SaleState.RENDER_GAP)
    )


def selectable_schemes() -> tuple[Scheme, ...]:
    """Return the schemes a visitor can choose directly."""

    return tuple(s for s in SCHEMES if s.selectable)


def published_modulations() -> tuple[Modulation, ...]:
    """Return the curves the REST surface offers as choices."""

    return tuple(m for m in MODULATIONS if m.published)
