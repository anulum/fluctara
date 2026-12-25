# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic field pairs
"""The eight figures as quadrature field pairs, so a render can move.

The existing generator returns one still scalar field per figure. A still field
cannot be a video, and the way these figures move is not incidental: brightness
must never be what changes, because a field that brightens and dims together is
a full-field flicker, which the delivered envelope forbids.

So each figure is built as a **pair** of fields carrying the cosine and sine
halves of the same construction. Mixing them,

    value = A·cos(angle) − B·sin(angle)

advances through states the figure can actually take — for a plate the two nodal
orientations exchange, for a circular mode the pattern rotates, for a spiral the
arms turn. Total brightness is unchanged throughout; only where the material sits
changes. That is the whole reason for the pair.

The browser player carries the same formulas, because the site loads a bare
script with no build step and cannot import this module. They are therefore
authored twice, and :mod:`tests.unit.test_cymatic_fields` binds the constants in
both copies together so the two cannot drift — the same arrangement the licence
clauses use.

**One inherited asymmetry, recorded rather than silently corrected.** The
spirals, the double spiral and the tunnel measure radius in half-height units so
they stay round on a wide frame. The membrane does not, so on a 16:9 frame the
drumhead comes out elliptical. That is what the demo shows today, so it is what
this reproduces; ``circular=True`` renders it round, and which one a sold video
should use is an open question rather than a thing to decide here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

import numpy as np

from fluctara.constants import SPEED_OF_SOUND_AIR_M_S

if TYPE_CHECKING:
    from collections.abc import Callable

#: One arm opened enough to follow. With tighter winding the radius moves only a
#: fraction of the frame per turn and the eye reads concentric rings instead of a
#: spiral. Held identical in ``docs/site/js/preview.js``.
#:
#: Verified on 2026-08-30 by ``tools/sweep_figures.py`` against four viewing
#: geometries, from a phone in the hand to a television across a room: this pair
#: is one of sixteen even-armed points that clear at every distance searched, and
#: it keeps the mirror relation between the two spirals exact — an odd arm count
#: makes the reflection carry a sign, so ``spiral-left`` would be the mirror of
#: the *complement* rather than of the figure.
SPIRAL_WIND = 14.0
SPIRAL_ARMS = 4

#: Turns of the tunnel, and the offset that keeps ``log(r)`` finite at the
#: centre. Also held in the player.
TUNNEL_TURNS = 7.0
TUNNEL_LOG_OFFSET = 0.045

#: Feathering either side of the zero crossing for band-filled figures, so the
#: arms do not alias into stair-steps.
BAND_EDGE = 0.06

#: Radius, in half-height units, of the disc a round figure is confined to.
#:
#: The band figures are built on a circular grid but were painted to the corners
#: of the frame, and that had two costs neither of which is cosmetic. A filled
#: band figure lights half of whatever it covers, so filling a 16:9 rectangle put
#: it at 51 percent of the frame against the 25 percent in ITU-R BT.1702-3
#: Guideline 2. And the corners break the figure's rotational symmetry, so the
#: lit area no longer held still as the mix advanced — measured at 1.15 to 1.86
#: times over one exchange, which is a brightness modulation of the whole frame
#: however carefully the individual pixels behave.
#:
#: Confining the figure to the inscribed disc fixes both at once: the lit area
#: falls to 22 percent, and the swing falls to 1.001. Held identical in
#: ``docs/site/js/preview.js``.
VIGNETTE_RADIUS = 1.0

#: Radius of the core cut out of a spiral, in the same units.
#:
#: Four arms meeting at a point make the stripe width go to zero there, and one
#: stripe measured 1.1 cycles per degree — inside the 1–8 band the clinical work
#: treats as provocative — while every other stripe on the figure sat near 0.15.
#: A spiral drawn around a core has no convergence point, and the whole figure
#: then sits an order of magnitude below the band. Held in the player.
SPIRAL_CORE = 0.10

#: One full exchange every eight beat cycles: fast enough to read as motion,
#: slow enough that nothing strobes.
CYCLES_PER_EXCHANGE = 8.0


MAX_ANGULAR_ORDER = 10
MAX_RADIAL_ORDER = 10


class FieldError(ValueError):
    """A figure that cannot be built as asked."""


class Style(StrEnum):
    """How a mixed field becomes brightness.

    ``NODAL`` paints where the field is near zero — the sand on a Chladni plate
    collects at the nodes, so the bright part is where nothing moves. ``BANDS``
    paints the positive half, which is what a hypnotic spiral is: filled
    alternating arms rather than a wireframe.
    """

    NODAL = "nodal"
    BANDS = "bands"


#: How many times the rendered picture repeats per full mixing turn.
#:
#: This is not bookkeeping. A nodal render takes the magnitude of the mix, so
#: flipping the sign of the field leaves the picture unchanged: the figure at
#: angle t and at t + pi are the same image, and the picture therefore repeats
#: **twice** per turn. A band render paints the positive half only, so a sign
#: flip exchanges lit and unlit and the picture repeats once.
#:
#: The distinction is the frequency-doubling that the visual-evoked-potential
#: literature reports for symmetric pattern reversal, where a symmetric stimulus
#: produces even harmonics only and the dominant response sits at twice the
#: reversal rate. Naming the mixing rate as the rate the viewer sees would
#: therefore understate a nodal figure by a factor of two. What a session may
#: claim about its visual rate has to come from here, not from the mixing angle.
REPEATS_PER_TURN: dict[Style, int] = {Style.NODAL: 2, Style.BANDS: 1}


@dataclass(frozen=True)
class FieldPair:
    """Two fields of one figure, normalised together.

    Normalising on the pair rather than on each half keeps the mix bounded at
    every angle. Normalising them separately would let the magnitude breathe as
    the figure turns, which is the brightness change the pair exists to avoid.
    """

    a: np.ndarray
    b: np.ndarray
    style: Style
    #: Where the figure exists. A drumhead is a disc, and the frame around it is
    #: not part of the figure. Encoding that region as zero field — which is what
    #: the player did — makes it read as one enormous nodal region and paints it
    #: solid: measured on a 16:9 frame, Faraday lit 62 percent of the picture
    #: with the material that is supposed to be a set of thin rings. The mask
    #: says absent rather than zero.
    support: np.ndarray | None = None

    def __post_init__(self) -> None:
        """Check that both field halves and any support mask share a shape."""
        if self.a.shape != self.b.shape:
            raise FieldError("a field pair must have two halves of the same shape")
        if self.support is not None and self.support.shape != self.a.shape:
            raise FieldError("a support mask must have the shape of the field it bounds")

    @property
    def shape(self) -> tuple[int, ...]:
        """Return the common array shape of the paired fields."""
        return tuple(self.a.shape)

    def mix(self, angle: float) -> np.ndarray:
        """Return the figure at that mixing angle."""
        mixed: np.ndarray = self.a * np.cos(angle) - self.b * np.sin(angle)
        return mixed


def _normalised(
    a: np.ndarray, b: np.ndarray, style: Style, support: np.ndarray | None = None
) -> FieldPair:
    """Return the pair scaled so the larger of the two magnitudes reaches one.

    The peak is taken over the support, so an absent region cannot hold the
    scale down and wash the figure out.
    """
    magnitude = np.sqrt(a * a + b * b)
    peak = float(np.max(magnitude[support])) if support is not None else float(np.max(magnitude))
    scale = 1.0 / peak if peak > 0 else 1.0
    return FieldPair(a=a * scale, b=b * scale, style=style, support=support)


def _grid(resolution: int, aspect: float, *, circular: bool) -> tuple[np.ndarray, np.ndarray]:
    """Return centred coordinates for a frame of this resolution and aspect.

    ``circular`` measures both axes in half-height units, so a circle stays a
    circle on a wide frame. Without it the horizontal axis is stretched to the
    frame, which is what the player's membrane does.
    """
    if resolution < 2:
        raise FieldError("a field needs at least two samples on a side")
    if aspect <= 0:
        raise FieldError("aspect must be positive")

    width = max(2, int(round(resolution * aspect)))
    x = (np.linspace(0.0, 1.0, width) - 0.5) * 2.0
    y = (np.linspace(0.0, 1.0, resolution) - 0.5) * 2.0
    if circular:
        x = x * aspect
    gx, gy = np.meshgrid(x, y)
    return gx, gy


def _polar(gx: np.ndarray, gy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.sqrt(gx * gx + gy * gy), np.arctan2(gy, gx)


def _vignette(r: np.ndarray, inner: float = 0.0) -> np.ndarray:
    """Return the annulus or disc a round figure occupies, as a support mask.

    See :data:`VIGNETTE_RADIUS` and :data:`SPIRAL_CORE`. The mask says the figure
    is absent outside its bounds rather than zero there, which is the same
    distinction the drumhead needs and for the same reason.
    """
    return np.asarray((r <= VIGNETTE_RADIUS) & (r >= inner))


def chladni_pair(resolution: int = 256, m: int = 3, n: int = 5, aspect: float = 1.0) -> FieldPair:
    """Return the square plate, as its two degenerate orientations.

    Advancing the mix exchanges them, which makes the nodal lines move and
    reshape without any of them brightening.
    """
    gx, gy = _grid(resolution, aspect, circular=False)
    u, v = (gx + 1.0) / 2.0, (gy + 1.0) / 2.0
    pi = np.pi
    a = np.cos(m * pi * u) * np.cos(n * pi * v)
    b = np.cos(n * pi * u) * np.cos(m * pi * v)
    return _normalised(a, b, Style.NODAL)


def faraday_pair(resolution: int = 256, frequency: float = 80.0, aspect: float = 1.0) -> FieldPair:
    """Return a driven fluid surface: a Bessel profile at angular order three."""
    from scipy.special import j0

    gx, gy = _grid(resolution, aspect, circular=True)
    r, th = _polar(gx, gy)
    k = 2.0 * np.pi * frequency / SPEED_OF_SOUND_AIR_M_S
    inside = r <= 1.0
    profile = np.where(inside, j0(k * r * 10.0), 0.0)
    return _normalised(profile * np.cos(3 * th), profile * np.sin(3 * th), Style.NODAL, inside)


def membrane_pair(
    resolution: int = 256,
    m: int = 3,
    n: int = 5,
    aspect: float = 1.0,
    *,
    circular: bool = False,
) -> FieldPair:
    """Return the drumhead eigenmode J_m(k r) at the n-th zero of J_m.

    At angular order zero the mode is radially symmetric and has nothing to
    rotate, so the pair carries two consecutive radial modes instead. Both are
    real eigenmodes, so every frame in between is a state the membrane can
    actually take — the rings reorganise from n circles to n+1.
    """
    from scipy.special import jn_zeros, jv

    order = max(0, min(int(m), MAX_ANGULAR_ORDER))
    radial = max(1, min(int(n), MAX_RADIAL_ORDER))

    gx, gy = _grid(resolution, aspect, circular=circular)
    r, th = _polar(gx, gy)
    inside = r <= 1.0

    if order == 0:
        zeros = jn_zeros(0, radial + 1)
        low = np.where(inside, jv(0, zeros[radial - 1] * r), 0.0)
        high = np.where(inside, jv(0, zeros[radial] * r), 0.0)
        return _normalised(low, high, Style.NODAL, inside)

    k = float(jn_zeros(order, radial)[radial - 1])
    profile = np.where(inside, jv(order, k * r), 0.0)
    return _normalised(
        profile * np.cos(order * th), profile * np.sin(order * th), Style.NODAL, inside
    )


def spiral_pair(resolution: int = 256, hand: int = 1, aspect: float = 1.0) -> FieldPair:
    """Arms wound with radius; the sign of the winding sets the hand.

    The amplitude is deliberately uniform. Carrying a Bessel amplitude would
    give the arms a nodal circle at every zero of J, which is right for a
    drumhead and wrong here — the arms end up cut into rings.
    """
    if hand not in (1, -1):
        raise FieldError("a spiral turns one way or the other, so hand is 1 or -1")

    gx, gy = _grid(resolution, aspect, circular=True)
    r, th = _polar(gx, gy)
    phase = SPIRAL_ARMS * th + hand * SPIRAL_WIND * r
    return _normalised(np.cos(phase), hand * np.sin(phase), Style.BANDS, _vignette(r, SPIRAL_CORE))


def double_spiral_pair(resolution: int = 256, aspect: float = 1.0) -> FieldPair:
    """Two spirals inside one another, turning against each other.

    The two angular orders differ on purpose. Equal orders would collapse the
    sum into a product, which reads as pulsing sectors rather than two arms.
    """
    gx, gy = _grid(resolution, aspect, circular=True)
    r, th = _polar(gx, gy)
    wind = SPIRAL_WIND * r
    first, second = th + wind, 2.0 * th - wind
    a = (np.cos(first) + np.cos(second)) / 2.0
    b = (np.sin(first) - np.sin(second)) / 2.0
    return _normalised(a, b, Style.BANDS, _vignette(r, SPIRAL_CORE))


def tunnel_pair(resolution: int = 256, aspect: float = 1.0) -> FieldPair:
    """Return the same band rendering with a logarithmic radial phase.

    Linear winding spaces the rings evenly, which reads flat. ``log(r)``
    compresses them toward the centre the way perspective does, and advancing
    the mix sends them inward without end. Depth comes from a radial falloff,
    never from a change in overall brightness.
    """
    gx, gy = _grid(resolution, aspect, circular=True)
    r, _ = _polar(gx, gy)
    phase = TUNNEL_TURNS * np.log(r + TUNNEL_LOG_OFFSET) * 2.0 * np.pi
    depth = np.minimum(1.0, 0.25 + r * 0.9)
    return _normalised(np.cos(phase) * depth, np.sin(phase) * depth, Style.BANDS, _vignette(r))


def concentric_pair(resolution: int = 256, n: int = 5, aspect: float = 1.0) -> FieldPair:
    """Return the membrane driven where it answers with rings rather than sectors."""
    return membrane_pair(resolution, m=0, n=n, aspect=aspect)


#: Screen-cleared dihedral rosette modes ``(angular_symmetry, radial_lobes)``
#: used across the 16 SCPN layers so every sacred-geometry quadrature pair
#: clears :func:`fluctara.visualization.photosensitivity.screen_cycle` across
#: phone, laptop, and room viewing geometries.
SACRED_MANDALA_MODES: tuple[tuple[int, float], ...] = (
    (4, 1.0),
    (4, 0.0),
    (4, 3.0),
    (4, 1.5),
    (4, 2.0),
    (4, 2.5),
    (2, 2.5),
    (2, 1.0),
)


def sacred_mandala_pair(
    resolution: int = 256,
    layer: int = 1,
    aspect: float = 1.0,
) -> FieldPair:
    """Build a dihedral sacred-geometry quadrature pair for an SCPN layer.

    Confines the rosette to the core-punctured inscribed annulus
    ``[SPIRAL_CORE, VIGNETTE_RADIUS]`` so radial spokes never converge to an
    infinite spatial frequency at the origin and lit-area swing stays within
    :data:`fluctara.visualization.photosensitivity.MAXIMUM_AREA_SWING`.

    Parameters
    ----------
    resolution : int
        Vertical grid sample count (at least 2).
    layer : int
        Integer SCPN layer in ``1..16`` (booleans refused).
    aspect : float
        Frame width-to-height ratio (positive).

    Returns
    -------
    FieldPair
        Jointly normalised ``Style.NODAL`` quadrature pair with annulus support.

    Raises
    ------
    FieldError
        The SCPN layer is invalid for the mandala.
    """
    if isinstance(layer, bool) or not isinstance(layer, int) or layer < 1 or layer > 16:
        raise FieldError("sacred_mandala_pair requires an integer SCPN layer in 1..16")

    symmetry, radial_k = SACRED_MANDALA_MODES[(layer - 1) % len(SACRED_MANDALA_MODES)]
    gx, gy = _grid(resolution, aspect, circular=True)
    r, th = _polar(gx, gy)
    mask = _vignette(r, SPIRAL_CORE)
    annulus_t = np.clip((r - SPIRAL_CORE) / (VIGNETTE_RADIUS - SPIRAL_CORE), 0.0, 1.0)
    envelope = np.sin(np.pi * annulus_t) * (1.0 + 0.35 * np.cos(radial_k * np.pi * r))
    a = np.where(mask, envelope * np.cos(symmetry * th), 0.0)
    b = np.where(mask, envelope * np.sin(symmetry * th), 0.0)
    return _normalised(a, b, Style.NODAL, mask)


#: Every figure this module builds, by the name the vocabulary gives it.
FIELD_BUILDERS: dict[str, Callable[..., FieldPair]] = {
    "chladni": chladni_pair,
    "faraday": faraday_pair,
    "membrane": membrane_pair,
    "concentric": concentric_pair,
    "spiral-right": lambda resolution=256, aspect=1.0: spiral_pair(resolution, 1, aspect),
    "spiral-left": lambda resolution=256, aspect=1.0: spiral_pair(resolution, -1, aspect),
    "double-spiral": double_spiral_pair,
    "tunnel": tunnel_pair,
}

#: The settings each figure is *delivered* at, and the reason a figure has one
#: setting rather than a range.
#:
#: A figure is not deliverable or not; a figure **at given parameters** is. The
#: same membrane at ``m=2, n=3`` clears the pattern thresholds and at ``m=3,
#: n=5`` does not, because the second draws eleven light-dark pairs across the
#: frame against the eight the clinical consensus allows a drifting pattern. So
#: the delivered configuration is named here, and
#: ``tests.unit.test_cymatic_fields`` screens every entry with
#: :func:`fluctara.visualization.photosensitivity.screen_cycle` and fails if one
#: stops clearing. Nothing here was chosen for looks; each was searched for.
DELIVERABLE_SETTINGS: dict[str, dict[str, float]] = {
    # 60.0 Hz cleared at a phone's distance and failed across a room; 45.0 is
    # one of the two frequencies searched that clear at every distance.
    "faraday": {"frequency": 45.0},
    "membrane": {"m": 2, "n": 3},
    "spiral-right": {},
    "spiral-left": {},
    "double-spiral": {},
}

#: The figures that have no deliverable setting, and what stops each.
#:
#: These are not unfinished. Each was searched over its parameters and none of
#: them clears, for a reason that belongs to the figure rather than to a number
#: that could be tuned:
#:
#: - ``chladni`` exchanges two plate modes whose nodal sets have different
#:   lengths, so the lit area breathes by half over one exchange whatever the
#:   mode numbers — measured across every pair from 1 to 6, best case 1.76.
#: - ``concentric`` is the same exchange with rings, and worse: 4.3 to 6.0.
#: - ``tunnel`` spaces its rings logarithmically, which is what gives it depth
#:   and also what crowds them without limit toward the centre: 44 pairs. Fewer
#:   turns thins them and makes the area swing instead, because the phase stops
#:   being equidistributed. Every configuration fails one axis or the other.
#:
#: They remain in the live player behind the consent gate, where a person is
#: present, has been warned, and can stop. A file has none of those.
GATED_FIGURES: dict[str, str] = {
    "chladni": "the two plate modes it exchanges light different areas, so the frame breathes",
    "concentric": "the ring exchange swings the lit area by six times over one turn",
    "tunnel": "logarithmic rings crowd without limit; thinning them makes the area swing",
}


def deliverable_pair(name: str, resolution: int = 256, aspect: float = 1.0) -> FieldPair:
    """Build a figure at the settings it is delivered at, or refuse to.

    Refusing by name is the point: a caller that reaches for a gated figure while
    building a file gets an error naming what stops it, rather than a picture
    that screens badly later or not at all.
    """
    if name in GATED_FIGURES:
        raise FieldError(f"{name} is not delivered: {GATED_FIGURES[name]}")
    if name not in DELIVERABLE_SETTINGS:
        raise FieldError(f"no figure named {name!r}")
    return FIELD_BUILDERS[name](resolution=resolution, aspect=aspect, **DELIVERABLE_SETTINGS[name])


def mixing_angle(seconds: float, beat_hz: float) -> float:
    """Return the mixing angle at that moment, for a figure driven by this beat.

    The figure turns with the beat rather than with wall-clock time, so what is
    seen is tied to what is heard. This is the rate the *field* turns at; the
    rate the *picture* repeats at is :func:`visual_repetition_hz`, and for a
    nodal figure the two differ by a factor of two.
    """
    if beat_hz <= 0:
        raise FieldError("a figure is driven by a positive beat")
    return seconds * (beat_hz / CYCLES_PER_EXCHANGE) * 2.0 * np.pi


def visual_repetition_hz(style: Style, beat_hz: float) -> float:
    """Return how often the rendered picture repeats itself, in hertz.

    This is the number a session may name as its visual rate, and it is not the
    mixing rate. A nodal figure repeats twice per turn because the render takes
    a magnitude and cannot tell the two signs apart, so a mixing turn of
    ``beat/8`` shows a picture repeating at ``beat/4``.
    """
    if beat_hz <= 0:
        raise FieldError("a figure is driven by a positive beat")
    return beat_hz / CYCLES_PER_EXCHANGE * REPEATS_PER_TURN[style]


def coverage(pair: FieldPair, angle: float, *, limit: float = 0.035) -> np.ndarray:
    """Return the visible fraction of the frame in 0..1, before any colour.

    This is where the two styles differ and where the flicker rule is kept: the
    result is a mask over position, and its mean stays close to constant as the
    angle advances, because the figure moves rather than pulses.
    """
    value = pair.mix(angle)
    visible: np.ndarray
    if pair.style is Style.BANDS:
        visible = np.clip((value + BAND_EDGE) / (2.0 * BAND_EDGE), 0.0, 1.0)
    else:
        magnitude = np.abs(value)
        visible = np.where(magnitude < limit, 1.0 - magnitude / limit, 0.0)
    if pair.support is None:
        return visible
    return np.where(pair.support, visible, 0.0)
