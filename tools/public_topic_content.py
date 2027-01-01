# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authored copy for the public topic pages
"""Hold the authored copy for every public topic page as reviewable data.

Rendering lives in `public_topic_site`. Keeping the words here means a copy
change is a diff against prose rather than against markup, and it lets the
generator enforce structure the author cannot forget: every page states what it
does not claim, and every page links onward.

Each factual statement in this file is drawn from the shipped implementation —
`fluctara.audio.synthesizer` for signal construction, `fluctara.audio.quality`
and `fluctara.audio.rate_profiles` for measurement, `fluctara.cli` for the
command surface. Nothing here describes a capability the engine does not have,
and nothing here promises an outcome for a listener.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Row:
    """One term-and-detail pair rendered as a definition list entry."""

    term: str
    detail: str


@dataclass(frozen=True)
class Figure:
    """One authored illustration.

    `svg` is inserted verbatim rather than escaped, because it is authored
    markup held in this file and reviewed as source. No caller supplies it, and
    nothing outside this module may set it.
    """

    label: str
    heading: str
    caption: str
    svg: str
    stamp: str = ""


@dataclass(frozen=True)
class Section:
    """One page section: a heading with prose, a definition list, or bullets."""

    heading: str
    paragraphs: tuple[str, ...] = ()
    rows: tuple[Row, ...] = ()
    bullets: tuple[str, ...] = ()
    figures: tuple[Figure, ...] = ()


@dataclass(frozen=True)
class LengthBand:
    """One published price band, and the only place a price is written.

    The price used to live twice: as prose in the pricing table and, once
    anything could be bought, again in whatever produced the purchase control.
    Two copies of a price is the one duplication a shop cannot survive — the page
    says one number and the checkout charges another, and the customer is right
    either way. Both now read this.

    ``minutes_from`` and ``minutes_to`` are inclusive, and the bands are
    contiguous and cover every length the catalogue offers; a test asserts that,
    because a session that falls between two bands has no price at all.
    """

    minutes_from: int
    minutes_to: int
    euro_audio: int
    euro_video: int

    @property
    def label(self) -> str:
        """Return the row label, written once so the table cannot disagree."""

        return f"{self.minutes_from} to {self.minutes_to} minutes"

    @property
    def audio_price(self) -> str:
        return f"{self.euro_audio} EUR"

    @property
    def video_price(self) -> str:
        return f"{self.euro_video} EUR"

    def holds(self, minutes: int) -> bool:
        """Whether a session of this length is priced by this band."""

        return self.minutes_from <= minutes <= self.minutes_to


#: Priced in bands rather than per minute, so 31 minutes and 44 cost the same.
#: Video doubles the audio price; that relation is asserted rather than assumed.
LENGTH_BANDS: tuple[LengthBand, ...] = (
    LengthBand(minutes_from=10, minutes_to=24, euro_audio=4, euro_video=8),
    LengthBand(minutes_from=25, minutes_to=45, euro_audio=7, euro_video=14),
    LengthBand(minutes_from=46, minutes_to=60, euro_audio=9, euro_video=18),
)

#: Consumer-facing VAT disclosure shown beside every listed price (98/6/EC;
#: 2005/29/EC Art. 7(4)(c)). Polar calculates applicable VAT at checkout.
PRICE_TAX_NOTE = "plus VAT where applicable, calculated at checkout"


def band_for(minutes: int) -> LengthBand:
    """Return the band that prices a session of this length, or refuse."""

    for band in LENGTH_BANDS:
        if band.holds(minutes):
            return band
    raise ValueError(f"no published price band covers {minutes} minutes")


@dataclass(frozen=True)
class TopicPage:
    """One public topic page.

    `boundary` is mandatory. The category this site competes in routinely omits
    any statement of limits; making the field required means a page cannot be
    published without one.
    """

    slug: str
    title: str
    description: str
    heading: str
    lede: str
    sections: tuple[Section, ...]
    boundary: str
    related: tuple[tuple[str, str], ...] = field(default_factory=tuple)


TECHNOLOGY = TopicPage(
    slug="technology",
    title="Signal Technology — Binaural, Monaural, and Isochronic Construction",
    description=(
        "How Fluctara constructs audio: binaural, monaural, and isochronic carriers, "
        "seeded noise, spatial placement, and the loudness measurements applied to the result."
    ),
    heading="How the signal is built",
    lede=(
        "Fluctara generates its audio rather than replaying a recording. Every session is "
        "assembled from named parameters, and those parameters are the same ones described "
        "on this page. Nothing below is a claim about what the sound does to a listener; it "
        "is a description of what the software produces."
    ),
    sections=(
        Section(
            heading="Three ways to construct a beat",
            paragraphs=(
                "A rhythmic pulse can be built in more than one way, and the methods are not "
                "interchangeable. They differ in what reaches each ear, which is why one of "
                "them needs headphones and the others do not.",
            ),
            rows=(
                Row(
                    "Binaural",
                    "Two carriers, one per ear, offset by a small difference. The pulse is a "
                    "product of hearing both at once, so the construction depends on separate "
                    "delivery to each ear. Parameters: carrier frequency, beat frequency, "
                    "amplitude, phase offset.",
                ),
                Row(
                    "Monaural",
                    "The two tones are summed before they reach the ear, so the pulse exists "
                    "in the waveform itself. It survives a single speaker. Parameters: carrier "
                    "frequency, beat frequency, amplitude, phase offset.",
                ),
                Row(
                    "Isochronic",
                    "One carrier switched on and off at a pulse rate. Parameters: carrier "
                    "frequency, pulse rate, amplitude, duty cycle, and an edge length in "
                    "samples.",
                ),
            ),
        ),
        Section(
            heading="Why the edges are a parameter",
            paragraphs=(
                "Switching a tone on and off abruptly produces a click, and a click is a wide "
                "band of frequencies nobody asked for. The isochronic generator therefore "
                "takes an explicit edge length: the number of samples over which each pulse "
                "rises and falls. The duty cycle sets how much of each period the tone is "
                "present.",
                "This is the level at which the system is specified throughout. Where a "
                "parameter changes the output, the parameter is named and exposed rather "
                "than tuned behind a preset.",
            ),
        ),
        Section(
            heading="Noise is generated, not sampled",
            paragraphs=(
                "Noise layers are synthesised by colour and carry a seed. The same seed and "
                "the same colour produce the same samples, which is what makes a rendered "
                "file reproducible rather than merely repeatable. Environmental layers — "
                "rain, forest, stream, ocean, wind, fire, night — are generated on the same "
                "basis.",
            ),
        ),
        Section(
            heading="Placement and mixing",
            paragraphs=(
                "Sources can be positioned by azimuth, elevation, and distance. A mix "
                "combines several carriers under a master amplitude with an explicit ramp, so "
                "a session does not begin at full level.",
            ),
        ),
        Section(
            heading="The output is measured against a published standard",
            paragraphs=(
                "Rendered audio is analysed rather than assumed. The quality report is bound "
                "to a schema and carries a receipt digest, so a report that has been edited "
                "after the fact stops verifying.",
                "Five source rates are supported, each with its own true-peak oversampling "
                "factor, because a true-peak reading is only meaningful at a declared "
                "interpolated rate.",
            ),
            rows=(
                Row("44.1 kHz", "Compact-disc family, four-times oversampling to 176.4 kHz."),
                Row(
                    "48 kHz",
                    "Broadcast family, four-times oversampling to 192 kHz. This is the rate "
                    "for which the EBU Loudness Test Set v5.0 minimum-requirement vectors "
                    "apply.",
                ),
                Row("88.2 kHz", "Two-times oversampling to 176.4 kHz."),
                Row("96 kHz", "Two-times oversampling to 192 kHz."),
                Row("192 kHz", "Already at the interpolated rate; no further oversampling."),
            ),
        ),
    ),
    boundary=(
        "Everything on this page describes construction and measurement. None of it is "
        "evidence that a constructed signal produces a perceptual, cognitive, or "
        "therapeutic outcome, and none of it should be read as such a claim."
    ),
    related=(
        ("/sessions/", "How a session is assembled and delivered"),
        ("/evidence-architecture/", "What the different kinds of evidence can answer"),
        ("/safety/", "Listening safety"),
    ),
)

SESSIONS = TopicPage(
    slug="sessions",
    title="Sessions and Declared Limits — From Protocol to Delivered Audio",
    description=(
        "What happens when a Fluctara session runs: protocol phases, duration scaling, "
        "the preflight that checks the current route, compilation, and the delivery record."
    ),
    heading="What running a session actually does",
    lede=(
        "A session is not a file being played. It is a protocol scaled to a chosen length, "
        "checked against the conditions that exist right now, compiled into audio, and "
        "delivered with a record of what was produced."
    ),
    sections=(
        Section(
            heading="A protocol is a shape, not a duration",
            paragraphs=(
                "A protocol describes phases and the signal inputs each phase uses. The "
                "session length you choose scales those phases; it does not reorder them or "
                "drop them. A shorter session is the same structure compressed, which is why "
                "the available lengths are enumerated rather than free-form.",
            ),
        ),
        Section(
            heading="Preflight runs before anything is compiled",
            paragraphs=(
                "Before a session is built, the system establishes what is currently "
                "possible. The result is one of several distinct states, and they are kept "
                "distinct on purpose — collapsing them into a single unavailable would hide "
                "the reason.",
            ),
            rows=(
                Row("Ready", "The requested session can be compiled and delivered as asked."),
                Row(
                    "Limited",
                    "It can be delivered, but not at everything that was requested. The "
                    "limitation is named rather than silently applied.",
                ),
                Row("Unavailable", "The route cannot deliver this session at all."),
                Row("Disconnected", "The route is not currently reachable."),
                Row(
                    "Unsafe",
                    "The combination is refused. This state fails closed: refusing is the "
                    "default when the check cannot complete.",
                ),
            ),
        ),
        Section(
            heading="Compilation and delivery",
            paragraphs=(
                "Compilation turns the scaled protocol into the exact output for the chosen "
                "route, including the supported visual layer where one applies. Stop controls "
                "remain available throughout; ending a session is a first-class action, not "
                "an interruption of one.",
                "A delivery record can describe what was compiled and what was observed "
                "during delivery. It answers a technical question — was this exact thing "
                "produced and sent — and it does not answer a question about the listener.",
            ),
        ),
        Section(
            heading="Collective listening rooms",
            paragraphs=(
                "Listeners can also join a shared room hosted by another account and listen "
                "to the same protocol on a synchronised countdown, with local audio kept in "
                "step over a WebSocket clock offset and optional host-led protocol or "
                "playback-intensity adjustments (0.5x to 1.5x within each listener's own "
                "volume limit, never overriding mute).",
                "Optional response sharing is private by default. Biometric EVS sharing "
                "requires an active biometric purpose decision; 1–5 calm and alert "
                "self-reports and short check-in notes (visible only to the writer and — "
                "when shared with the host or room — the room host) use a separate sharing "
                "control that works without biometric consent. Room-level bands (5-point "
                "EVS, 0.5-point calm and alert, and 0.1-step synchrony after about three to "
                "four minutes of shared scores) appear only when at least three consenting "
                "members contribute and remain protected against single-person subtraction.",
            ),
        ),
        Section(
            heading="Feature and hardware readiness",
            paragraphs=(
                "The application labels every surface with its product maturity in the "
                "discovery registry rather than grouping work in progress alongside shipped "
                "tools. Source presence alone is not release proof, and Lab or unavailable "
                "items are not sold as delivered capabilities.",
            ),
            rows=(
                Row(
                    "Available",
                    "Paced breathing, session tracker, audio schedule, saved sound presets, "
                    "purchased downloads library, and account security (TOTP two-factor "
                    "authentication) and privacy controls.",
                ),
                Row(
                    "Preview",
                    "Adaptive session player, collective listening rooms (Listen together), "
                    "tone studio and multichannel mixer, multi-stage "
                    "plans, protocol generator, ARSIS suggestions, sleep and mood journals, "
                    "practice analytics, NOAA SWPC space weather, COSMIC observatory, and "
                    "motionless visual gallery.",
                ),
                Row(
                    "Lab",
                    "Bluetooth LE heart-rate (0x2A37) and EEG or synthetic device integration "
                    "(Premium), closed-loop HRV biofeedback (Premium), live cymatics studio, "
                    "headphone and per-ear calibration passport, 40 Hz gamma and vagal "
                    "rhythms, EVS / biometrics / theta–gamma inspection, single-neuron model, "
                    "SCPN physics core (Pro), and SSGF geometry lab.",
                ),
                Row(
                    "Unavailable",
                    "Wearable provider OAuth sync (Oura, WHOOP, Apple Watch), fNIRS brain "
                    "imaging, continuous glucose (CGM) context, voice check-in, conversational "
                    "AI coach, wellness forecasts, community and marketplace, VR / WebXR, 3D "
                    "spatial audio, clinical validation (outcome tracking and "
                    "real-world-evidence reporting), and partner SDK.",
                ),
            ),
        ),
    ),
    boundary=(
        "A delivery record is proof that an exact technical object was produced. It is not "
        "proof of a perceptual, therapeutic, or personal outcome, and Fluctara does not "
        "present it as one."
    ),
    related=(
        ("/technology/", "How the signal itself is constructed"),
        ("/evidence-architecture/", "Technical, research, and personal questions"),
        ("/data-and-privacy/", "What a session stores"),
    ),
)

VISUAL = TopicPage(
    slug="visual",
    title="The Visual Layer — Cymatics, Geometry, and Visual Stimulus Design",
    description=(
        "How Fluctara treats visual material: simulated cymatics, phase geometry, and "
        "visual-stimulus design with a declared rate, duration, and static alternative."
    ),
    heading="What the visuals are, and what they are not",
    lede=(
        "Fluctara produces visual material alongside sound. Some of it explains the "
        "mathematics, some of it is a simulation, and some of it is designed to be looked "
        "at. These are different things, and the site labels which is which."
    ),
    sections=(
        Section(
            heading="Three categories, kept apart",
            rows=(
                Row(
                    "Illustrative",
                    "A drawing of a relationship — phase geometry, for instance. It is "
                    "accurate as a diagram and is not a recording of anything.",
                ),
                Row(
                    "Simulated",
                    "A computed study of symmetry and nodal structure. Cymatics figures here "
                    "are computational, not footage of a physical experiment, and they are "
                    "marked as such where they appear.",
                ),
                Row(
                    "Stimulus",
                    "Visual material intended to be viewed during a session. This is the only "
                    "category with a safety dimension, and it is the one held to the "
                    "strictest declaration.",
                ),
            ),
        ),
        Section(
            heading="A stimulus must declare itself",
            paragraphs=(
                "Any visual stimulus that varies over time carries a declared rate, a "
                "declared duration, a stated intent, and a static alternative that delivers "
                "the session without the variation. The static alternative is not a "
                "degraded fallback; it is a supported way to take the session.",
                "Rate matters for reasons that have nothing to do with aesthetics. Material "
                "that flashes within certain frequency ranges can provoke seizures in "
                "people with photosensitive epilepsy, including people who have never had a "
                "seizure before. That is why a rate is never left implicit.",
            ),
        ),
        Section(
            heading="Three studies",
            paragraphs=(
                "Each of these is labelled with the category it belongs to. The label is not "
                "decoration; it is the difference between a diagram, a computation, and "
                "something designed to be looked at during a session.",
            ),
            figures=(
                Figure(
                    label="01 / Illustrative",
                    heading="Phase geometry",
                    caption=(
                        "A static view of relative phase. Four sinusoidal lines cross the "
                        "field at different phases, which is the relationship binaural "
                        "construction depends on."
                    ),
                    svg=(
                        '<svg viewBox="0 0 640 360" role="img" aria-labelledby="phase-desc" '
                        'focusable="false"><desc id="phase-desc">Layered sinusoidal phase '
                        "geometry. Four static sinusoidal lines cross a dark field at "
                        'different phases.</desc><path class="wave wave-one" d="M0 184 C52 '
                        "72 108 72 160 184 S268 296 320 184 S428 72 480 184 S588 296 640 "
                        '184"/><path class="wave wave-two" d="M0 218 C62 120 98 120 160 218 '
                        'S258 316 320 218 S418 120 480 218 S578 316 640 218"/><path '
                        'class="wave wave-three" d="M0 142 C44 246 116 246 160 142 S276 38 '
                        '320 142 S436 246 480 142 S596 38 640 142"/><path class="axis" '
                        'd="M28 180 H612"/></svg>'
                    ),
                ),
                Figure(
                    label="02 / Simulation",
                    heading="Cymatics as form",
                    caption=(
                        "A computational study of symmetry and nodal structure. It is not "
                        "footage of a material experiment and does not claim a biological "
                        "effect."
                    ),
                    svg=(
                        '<svg viewBox="0 0 640 360" role="img" '
                        'aria-labelledby="cymatics-desc" focusable="false"><desc '
                        'id="cymatics-desc">Simulated radial cymatics study. A static radial '
                        "line pattern labelled as a simulation, not a physical "
                        'experiment.</desc><g class="cymatics-rings"><circle cx="320" '
                        'cy="180" r="46"/><circle cx="320" cy="180" r="88"/><circle cx="320" '
                        'cy="180" r="132"/><path d="M320 32 V328 M172 180 H468 M215 75 L425 '
                        '285 M425 75 L215 285"/><path d="M320 48 C370 94 406 130 452 180 '
                        "C406 230 370 266 320 312 C270 266 234 230 188 180 C234 130 270 94 "
                        '320 48Z"/></g></svg>'
                    ),
                    stamp="Simulated",
                ),
                Figure(
                    label="03 / Static alternative",
                    heading="Visual stimulus design",
                    caption=(
                        "A non-flashing frame. Motion studies declare rate, duration, intent, "
                        "and a static alternative; this is what the static alternative looks "
                        "like, and it is illustrative rather than a calibrated dose."
                    ),
                    svg=(
                        '<svg viewBox="0 0 640 360" role="img" '
                        'aria-labelledby="stimulus-desc" focusable="false"><desc '
                        'id="stimulus-desc">Static visual-stimulus protocol frame. A '
                        "low-density static field of concentric arcs and vertical markers, "
                        "shown without flashing or animation.</desc><g "
                        'class="stimulus-field"><circle cx="320" cy="180" r="44"/><circle '
                        'cx="320" cy="180" r="92"/><circle cx="320" cy="180" r="146"/><path '
                        'd="M90 180 H550 M320 38 V322"/><path d="M132 102 C218 140 422 140 '
                        '508 102 M132 258 C218 220 422 220 508 258"/></g></svg>'
                    ),
                ),
            ),
        ),
        Section(
            heading="The twelve-view browser preview player",
            paragraphs=(
                "Every programme preview on this site opens the same twelve-view player. "
                "The player labels each view directly underneath the canvas so audio-derived "
                "analysis, computed plate equations, and flashing visual entrainment are never "
                "presented as the same kind of object.",
            ),
            rows=(
                Row(
                    "Audio-derived views (3)",
                    "Lissajous, oscilloscope, and spectrum. Drawn directly from per-channel "
                    "WebAudio analysers attached to the playing excerpt; for a binaural pair "
                    "the Lissajous figure rotates at the beat frequency.",
                ),
                Row(
                    "Computed plate and pattern figures (8)",
                    "Chladni, Faraday, membrane, concentric, three spirals, and tunnel. "
                    "Computed from equations and labelled as simulations rather than "
                    "measurements of the playing audio; only the five screened fields "
                    "(Faraday, membrane, right spiral, left spiral, double spiral) are placed in "
                    "delivered 1080p MP4 videos.",
                ),
                Row(
                    "Visual entrainment stimulus (1, opt-in)",
                    "The profiles have nominal rates from 2 to 40 Hz. In the preview, only a "
                    "central area pulses at the effective rate shown on each button. Every "
                    "time you open the player, you must read the photosensitivity warning and "
                    "tick the consent box before starting the pulses. Reduced motion disables "
                    "them. Entering or leaving full screen disarms them.",
                ),
            ),
        ),
        Section(
            heading="Where this is going",
            paragraphs=(
                "Selected programme excerpts, simulated cymatics, and visual-stimulus studies "
                "are being prepared for publication as a video channel. No channel address "
                "and no publication date is claimed yet, and this page will name both when "
                "they exist rather than before.",
            ),
        ),
    ),
    boundary=(
        "Visual material on this site is illustration, simulation, or declared stimulus. "
        "None of it is a measurement of a viewer, and none of it demonstrates that viewing "
        "produces an outcome."
    ),
    related=(
        ("/safety/", "Photosensitivity and listening safety"),
        ("/technology/", "The sound the visuals accompany"),
        ("/programmes/", "Preview programmes in the twelve-view player"),
    ),
)

DATA = TopicPage(
    slug="data-and-privacy",
    title="Data and Privacy — What Is Stored, Sealed, and Never Sent",
    description=(
        "A technical account of how Fluctara handles personal data: sealed profile fields, "
        "what a session records, and why this website itself cannot make network requests."
    ),
    heading="What the system knows about you",
    lede=(
        "This page is the engineering account of how data is handled. It sits alongside the "
        "Privacy Policy, which is the legal instrument; where the two describe the same "
        "thing, the policy governs."
    ),
    sections=(
        Section(
            heading="Profile fields are sealed, not merely stored",
            paragraphs=(
                "Personal profile values are held in sealed form rather than as readable "
                "text. A component that needs to act on a value opens it deliberately; "
                "nothing reads it by accident, and a stored record does not disclose its "
                "contents to anything that merely has the record.",
            ),
        ),
        Section(
            heading="Collective rooms stay private by default",
            paragraphs=(
                "Every seat in a collective listening room begins with sharing set to "
                "private for both biometric EVS scores and self-reported calm or alert "
                "feelings. A participant can widen or lower either scope at any time — "
                "including offline or after a room ends — and lowering sharing to private, "
                "leaving the room, or erasing the account removes their contribution "
                "immediately. While you share EVS scores, the room also holds your scores "
                "from the last ten 30-second ticks (five minutes) to compute synchrony — "
                "shown to nobody else and included only in your own data export; "
                "withdrawing your biometric purpose decision immediately clears your room "
                "EVS scores, EVS sharing scope, and five-minute window while leaving "
                "self-reported feelings and check-in notes intact.",
                "Released room summaries use coarse bands rather than exact group averages "
                "(5-point EVS, 0.5-point calm and alert, and 0.1-step synchrony) and are "
                "withheld whenever fewer than three consenting members contribute or when "
                "showing a band would let another member reconstruct a single hidden score. "
                "Check-in notes are shown only to the writer and — when shared with the "
                "host or room — the room host, never to other listeners and never in "
                "research exports.",
                "Collective rooms remain in room history until their host deletes the room; "
                "a participant can remove their own seat by leaving. Operator-run "
                "pseudonymised research records for ended rooms are opt-in per participant "
                "and remain disabled while the research retention rule awaits approval.",
            ),
        ),
        Section(
            heading="Network requests on this website",
            paragraphs=(
                "Every content page on this public site declares a Content Security Policy "
                "with connect-src set to none, enforced by your browser so scripts on those "
                "pages cannot open outbound fetch or WebSocket connections. The sole "
                "exception is /statistics/, whose policy permits connect-src "
                "https://app.fluctara.com: its script performs one cookie-free aggregate "
                "request to GET /api/v1/public/statistics with credentials omitted and "
                "no-referrer set, sending no account credentials or referrer header.",
                "The site loads no third-party scripts, no third-party stylesheets, and no "
                "third-party fonts, and includes no analytics bundle or tracking cookies.",
            ),
        ),
        Section(
            heading="Buying a file does not require an account",
            paragraphs=(
                "A direct purchase is handled by the payment provider, and delivery is a "
                "one-use link sent to the purchase address, authorising exactly the file that "
                "was bought. No application account is required to buy or to receive the "
                "file. An account can be linked afterwards if you want one.",
            ),
        ),
    ),
    boundary=(
        "This page describes the current implementation. It is a technical description and "
        "not a legal undertaking; the Privacy Policy and Terms of Service are the binding "
        "documents."
    ),
    related=(
        ("/privacy-policy.html", "Privacy Policy"),
        ("/terms.html", "Terms of Service"),
        ("/sessions/", "What a session records"),
    ),
)

SAFETY = TopicPage(
    slug="safety",
    title="Listening Safety — Volume, Attention, Photosensitivity, and Limits",
    description=(
        "Safety guidance for structured audio and haptic sessions: comfortable volume, when "
        "to stop, photosensitivity, tactile limits, and medical boundaries."
    ),
    heading="Listening safety",
    lede=(
        "This page exists as a page, not as a paragraph at the bottom of something else. "
        "Read it before a first session."
    ),
    sections=(
        Section(
            heading="While listening",
            bullets=(
                "Use a comfortable volume. Structured audio does not need to be loud, and a "
                "long session at a high level carries the same hearing risk as any other "
                "sustained sound.",
                "Stop if you experience discomfort, distress, dizziness, headache, nausea, or "
                "any other unwanted effect. Stopping is always the correct response; there is "
                "no benefit to continuing through it.",
                "Do not use audio sessions when full environmental attention is required — "
                "while driving, cycling, operating machinery, or supervising anyone whose "
                "safety depends on you.",
            ),
        ),
        Section(
            heading="Visual material",
            paragraphs=(
                "Visual stimulus that varies over time carries a declared rate and a static "
                "alternative. If you have photosensitive epilepsy, or have ever had a seizure "
                "of unknown cause, use the static alternative and speak to a doctor before "
                "using time-varying visual material.",
            ),
        ),
        Section(
            heading="Somatic tactile and haptic output",
            paragraphs=(
                "Body-worn vibroacoustic transducers (25–80 Hz discrete multichannel tactile "
                "stem) and paired Chromium WebHID controllers require confirming all four "
                "per-session somatic checks before output begins. Withdrawing any item during "
                "a session halts tactile output immediately.",
            ),
            bullets=(
                "No cardiac pacemaker, implanted cardioverter-defibrillator (ICD), "
                "neurostimulator, or other active electronic implant.",
                "No acute venous thrombosis or thrombophlebitis.",
                "Not pregnant while using body-worn vibration or body-contact haptic output.",
                "Intact skin at the transducer or controller contact site, with no open "
                "wounds, acute inflammation, or rash.",
            ),
            rows=(
                Row(
                    "Separate channels",
                    "Tactile output goes only to its own channel pair on a multichannel "
                    "interface (Channels 3–4 by default) or to a separately chosen audio "
                    "output, and never to the pair that carries your headphones "
                    "(Channels 1–2 by default).",
                ),
                Row(
                    "Bounded ceiling",
                    "Transducer and controller output is capped at −12 dBFS. The transducer "
                    "stem fades in and out over 12 ms, and controller pulses follow a smooth "
                    "raised-cosine envelope.",
                ),
                Row(
                    "Automatic stop",
                    "The transducer stem stops when the session pauses or stops or when you "
                    "leave the page, and mutes when tactile output is turned off or the page "
                    "is hidden. A paired controller is sent a neutral safe-zero command when "
                    "the session pauses or stops, when tactile output is turned off, when "
                    "the window loses focus, or when the page is hidden or closed.",
                ),
            ),
        ),
        Section(
            heading="Where the boundary is",
            paragraphs=(
                "Fluctara is not a medical device. It does not diagnose, treat, cure, or "
                "prevent any condition, and it is not a substitute for professional care. If "
                "you have a health concern, the person to consult is a clinician.",
                "If you are under the care of a clinician for a neurological, psychiatric, "
                "cardiac, or hearing condition, or if you are pregnant, ask them before "
                "starting. This is not because a specific risk has been demonstrated; it is "
                "because your clinician knows your situation and this software does not.",
            ),
        ),
        Section(
            heading="Reporting something",
            paragraphs=(
                "If something happened during a session that you think others should know "
                "about, write to protoscience@anulum.li. Reports are read by a person.",
            ),
        ),
    ),
    boundary=(
        "This guidance is general and cannot account for an individual situation. It does "
        "not constitute medical advice, and it does not replace a conversation with a "
        "qualified clinician."
    ),
    related=(
        ("/sensory/", "Sensory body map — body sites, haptics, and status"),
        ("/visual/", "How visual stimulus is declared"),
        ("/evidence-architecture/", "What the evidence does and does not support"),
    ),
)

#: The evidence page and the sensory atlas describe the same web application.
WEB_SLOW_WAVE_CUES = (
    "In the web app, slow-wave cues (sws_plas) stay silent until the EEG shows at least 60 "
    "seconds of steady activity resembling sleep stage N2 or N3. Waking patterns, an "
    "accelerometer reading at least 0.15 g away from rest or an unreadable signal stop the "
    "cues. These signal checks cannot replace a clinical sleep assessment. The app refuses "
    "Bluetooth A2DP, unmeasured audio routes and combined sensor and audio delays above 40 "
    "ms. For acoustic loopback, the upper bound on the round-trip delay must be below 40 ms. "
    "The audio processor uses 12 ms ramps to reduce clicks. This mode is not yet "
    "hardware-qualified. Fluctara makes no claim of overnight memory consolidation, "
    "sleep-stage enhancement, or cognitive benefit."
)

EVIDENCE_ARCHITECTURE = TopicPage(
    slug="evidence-architecture",
    title="Evidence Architecture — Three Questions That Are Not the Same Question",
    description=(
        "Fluctara separates technical verification, research findings, and personal "
        "outcomes, labels which layer a statement belongs to, and keeps correction visible."
    ),
    heading="Three questions that get confused",
    lede=(
        "Most of the disagreement about audio of this kind comes from mixing up three "
        "questions that have three different kinds of answer. Fluctara keeps them apart and "
        "labels which one a statement is answering."
    ),
    sections=(
        Section(
            heading="The three layers",
            rows=(
                Row(
                    "Technical",
                    "Can this exact object be identified? Answered by checksums, manifests, "
                    "render receipts, measured properties, and delivery records. These are "
                    "verifiable and they are the strongest thing on the site — but they say "
                    "nothing about a listener.",
                ),
                Row(
                    "Research",
                    "What does a study support? Answered by a published record that exposes "
                    "its method, its setup or population, its result, its uncertainty, its "
                    "limitations, when it expires, and whether it has been corrected.",
                ),
                Row(
                    "Personal",
                    "What will this do for me? This layer has no general answer. A technical "
                    "receipt cannot produce one and a study on a population cannot produce "
                    "one for an individual.",
                ),
            ),
        ),
        Section(
            heading="Why the separation is enforced rather than intended",
            paragraphs=(
                "Good intentions do not survive a redesign. The separation is checked by the "
                "same automation that publishes the site: a set of claims is refused "
                "publication if it lacks the fields that make it assessable, and the "
                "deployment gate rejects specific unsafe phrasing outright, including copy "
                "that was previously published and later withdrawn.",
                "That is a deliberately unusual arrangement. It means a future editor cannot "
                "quietly reintroduce a claim by writing convincing prose, because the gate "
                "does not read prose for persuasiveness.",
            ),
        ),
        Section(
            heading="Correction is part of the design",
            paragraphs=(
                "A published record can expire and can be superseded. When something is "
                "corrected, the correction is a record rather than a silent edit. If you "
                "believe something published here is wrong, write to "
                "protoscience@anulum.li and say which statement and why.",
            ),
        ),
        Section(
            heading="Case study: slow-wave acoustic stimulation and the decline effect",
            paragraphs=(
                "Closed-loop acoustic stimulation during slow-wave sleep illustrates why "
                "Fluctara separates technical timing verification from outcome claims. "
                "Early laboratory reports of overnight episodic-memory gains shrank "
                "sharply in subsequent replications and meta-analyses.",
            ),
            rows=(
                Row(
                    "Wunderlin et al. (2021)",
                    "Systematic review and meta-analysis of 10 primary studies (11 "
                    "experiments, 177 healthy participants; Sleep 44(7):zsaa296, "
                    "DOI 10.1093/sleep/zsaa296): the pooled overnight episodic-memory "
                    "effect was small and not statistically significant (Hedges' g = "
                    "0.25, p = 0.07); subgroup estimates were modestly larger for "
                    "phase-locked protocols (g = 0.36, p = 0.047, n = 8) and for young "
                    "adults with phase-locked stimulation (g = 0.44, p = 0.01, n = 6). "
                    "The authors concluded that the evidence is not sufficient to "
                    "recommend commercially available devices.",
                ),
                Row(
                    "Harlow et al. (2023)",
                    "Meta-analytic review of replicability and measurement quality "
                    "across 12 studies of audible noise-burst stimulation and overnight "
                    "word-pair retention (14 effect sizes, n = 206; Frontiers in Sleep "
                    "2:1082253, DOI 10.3389/frsle.2023.1082253): publication year "
                    "accounted for 91.8% of between-study heterogeneity, with the "
                    "predicted effect declining from d_δ = 0.99 (95% CI [0.49, 1.49]) "
                    "in 2013 to d_δ = −0.39 (95% CI [−0.73, −0.05]) by 2021, favouring "
                    "no stimulation, and the test–retest reliability of memory-"
                    "retention scores was near zero (ρ_d = 0.01, 95% CI [−0.18, 0.21]).",
                ),
                Row(
                    "Fluctara runtime boundary",
                    WEB_SLOW_WAVE_CUES,
                ),
            ),
        ),
    ),
    boundary=(
        "Nothing on this site establishes that Fluctara caused an outcome for any person. "
        "Where a technical fact is proven, that is what is proven, and it is not inferred "
        "onward into a claim about experience."
    ),
    related=(
        ("/evidence/", "Evidence Lens — published research records"),
        ("/reliability/", "Reliability — published technical records"),
        ("/safety/", "Listening safety"),
    ),
)

DEVELOPERS = TopicPage(
    slug="developers",
    title="For Developers — API, Command Line, and Integration Surface",
    description=(
        "Fluctara's programmable surface: the HTTP API, the operations command line, "
        "typed contracts, and the licensing that applies when you build on it."
    ),
    heading="Building on Fluctara",
    lede=(
        "Fluctara is software before it is a product. The generation engine, the protocol "
        "compiler, and the measurement layer are reachable programmatically."
    ),
    sections=(
        Section(
            heading="The surfaces",
            rows=(
                Row(
                    "HTTP and WebSocket API",
                    "The application and external integrations share typed REST and WebSocket "
                    "contracts rather than informal conventions.",
                ),
                Row(
                    "Native Rust acceleration",
                    "Compiled Rust crates implement the critical audio synthesis, SCPN physics, "
                    "signal-processing, and closed-loop paths alongside a Python reference floor. "
                    "Both are exercised by the shared automated test suite, and their agreement "
                    "is verified rather than assumed.",
                ),
                Row(
                    "Sensor-ready signal bus (Lab)",
                    "An experimental (Lab, Premium) Bluetooth LE heart-rate path (0x2A37) and "
                    "closed-loop HRV adaptation run atop a unified SignalFrame contract and "
                    "deterministic SensorProjector, alongside paced breathing available to every "
                    "tier, designed so EEG (LSL, BrainFlow) and wearable adapters plug in as each "
                    "hardware path qualifies.",
                ),
                Row(
                    "Command line",
                    "Session generation and synthetic baseline checks, plus the operational "
                    "commands the service itself is run with: verified backups, restore and "
                    "recovery drills, audio routing inventory and probes, evidence migration "
                    "and export, and fixture conformance runs.",
                ),
            ),
        ),
        Section(
            heading="Command-line entry points",
            paragraphs=(
                "The packaged fluctara command exposes the server, deterministic audio "
                "rendering, synthetic checks, fixture conformance, and production operations "
                "safeguards from one entry point.",
            ),
            rows=(
                Row("fluctara serve", "Start the FastAPI HTTP and WebSocket server."),
                Row(
                    "fluctara generate",
                    "Render a binaural WAV file from named carrier, beat, amplitude, duration, "
                    "sample-rate, bit-depth (16, 24, or 32 bit), and optional coloured-noise "
                    "parameters (white, pink, brown, blue, or violet).",
                ),
                Row(
                    "fluctara calibrate",
                    "Run a seeded synthetic baseline EEG band-power check at a chosen duration "
                    "and sample rate without requiring connected hardware.",
                ),
                Row(
                    "fluctara conformance and edge-sync",
                    "Replay a device-adapter conformance suite or smartwatch edge-node sync "
                    "fixture and emit a canonical JSON receipt.",
                ),
                Row(
                    "fluctara ops",
                    "Verified SQLite backups, restore checks, and staging migration safety "
                    "gates; encrypted provider-neutral recovery bundles and drills; audio "
                    "routing inventory and probes; evidence migration and export; and mail "
                    "delivery controls.",
                ),
            ),
        ),
        Section(
            heading="Licensing",
            paragraphs=(
                "The source is available under the GNU Affero General Public License, "
                "version 3 or later. If you run a modified version as a network service, the "
                "AGPL's network clause applies to you. A commercial licence is available for "
                "cases where the AGPL does not fit; write to protoscience@anulum.li.",
            ),
        ),
        Section(
            heading="Reproducibility is a design constraint",
            paragraphs=(
                "Generated audio is deterministic given its parameters and seed, and its "
                "quality report is bound to a receipt digest. This exists so that an integrator "
                "can verify that the file they received is the file that was described, "
                "rather than trusting that it is.",
            ),
        ),
    ),
    boundary=(
        "Interface details change between versions. This page describes the shape of the "
        "surface; the authoritative specification travels with the release you are using."
    ),
    related=(
        ("https://fluctara.com/manual/", "Manual of each release"),
        ("/technology/", "What the engine generates"),
        ("/reliability/", "Published technical records"),
        ("/about/", "Licensing and contact"),
    ),
)

ABOUT = TopicPage(
    slug="about",
    title="About Fluctara — Authorship, Licensing, and How to Reach a Person",
    description=(
        "Who builds Fluctara, under what licence it is published, how corrections are "
        "handled, and how to get in touch."
    ),
    heading="About this project",
    lede=(
        "Miroslav Šotek develops Fluctara at the Anulum Institute in Switzerland. Listen to "
        "a session, see how its tones were generated, and follow the changes from one phase "
        "to the next. Some programme names draw on contemplative imagery or modern tuning "
        "traditions. Each programme explains the sound behind its name."
    ),
    sections=(
        Section(
            heading="Authorship",
            rows=(
                Row("Author", "Miroslav Šotek"),
                Row("ORCID", "0009-0009-3560-0851"),
                Row("Organisation", "Anulum Institute"),
                Row("Contact", "protoscience@anulum.li"),
            ),
        ),
        Section(
            heading="Licence",
            paragraphs=(
                "The software is published under the GNU Affero General Public License, "
                "version 3 or later, with a commercial licence available separately. "
                "Purchased audio files carry their own reviewed media licence, which is "
                "stated at the point of purchase and does not affect statutory consumer "
                "rights.",
            ),
        ),
        Section(
            heading="Language",
            paragraphs=(
                "The source language of this site is British English. A German publication "
                "is pending a reviewed translation and will be published when the review is "
                "complete, not before.",
            ),
        ),
        Section(
            heading="Corrections",
            paragraphs=(
                "If something published here is wrong, saying so is useful and it will be "
                "acted on. Write to protoscience@anulum.li with the statement and the "
                "reason. Corrections are recorded rather than applied silently.",
            ),
        ),
        Section(
            heading="Staying informed",
            paragraphs=(
                "This site enforces connect-src 'none' across its content pages (while "
                "/statistics/ opens connect-src to https://app.fluctara.com, where its "
                "script performs a cookie-free aggregate request with credentials omitted "
                "and no referrer) and carries no newsletter scripts, cookies, or "
                "third-party trackers. Published Evidence Lens entries and approved "
                "Reliability records are syndicated through a deterministic Atom 1.0 feed "
                "at https://fluctara.com/feed.xml that any standard feed reader can "
                "subscribe to without creating an account.",
            ),
        ),
    ),
    boundary=(
        "Fluctara is not a medical device and does not diagnose, treat, or replace "
        "professional care."
    ),
    related=(
        ("/evidence-architecture/", "How claims are separated and checked"),
        ("/feed.xml", "Updates feed (Atom)"),
        ("/developers/", "Licensing for building on the software"),
        ("/faq/", "Common questions"),
    ),
)

FAQ = TopicPage(
    slug="faq",
    title="Frequently Asked Questions About Fluctara",
    description=(
        "Direct answers about headphones, binaural and isochronic differences, accounts, "
        "purchases, safety, and what Fluctara does and does not claim."
    ),
    heading="Questions and direct answers",
    lede=(
        "Answers here are meant to be usable on their own. Where the honest answer is that "
        "something is not established, that is the answer given."
    ),
    sections=(
        Section(
            heading="Do I need headphones?",
            paragraphs=(
                "For binaural construction, yes — it depends on each ear receiving a "
                "different tone, so a single speaker cannot deliver it. Monaural and "
                "isochronic construction do not have that requirement and work through "
                "speakers.",
            ),
        ),
        Section(
            heading="Will this help me focus, sleep, or relax?",
            paragraphs=(
                "Fluctara does not make that claim. What the software can tell you is "
                "exactly what it generated, at what parameters, and how the result measures. "
                "Whether a given session helps a given person is not something a receipt or "
                "a population study can answer for you.",
            ),
        ),
        Section(
            heading="Do I need an account to buy a file?",
            paragraphs=(
                "No. Payment is handled by the payment provider and the file arrives as a "
                "one-use link to the address you bought with. You can link an account later "
                "if you want one.",
            ),
        ),
        Section(
            heading="Is it safe?",
            paragraphs=(
                "For most people, listening at a comfortable volume is unremarkable. The "
                "cases that need care — photosensitivity, existing conditions, situations "
                "requiring full attention — are set out on the safety page, which is worth "
                "reading before a first session.",
            ),
        ),
        Section(
            heading="How is this different from other binaural beat apps?",
            paragraphs=(
                "Five verifiable differences separate Fluctara from pre-recorded beat libraries: "
                "real-time deterministic generation (Rust and WebAudio) from named parameters "
                "and a seed; a twelve-view visual player that keeps three audio-derived views "
                "(Lissajous, oscilloscope, spectrum), eight labelled computed plate and pattern "
                "figures, and an opt-in flashing visual-entrainment view strictly distinct; an "
                "experimental (Lab, Premium) biofeedback pipeline starting with Bluetooth LE "
                "heart-rate (0x2A37) alongside paced breathing available to every tier; "
                "no third-party scripts or tracking cookies on this site (CSP connect-src "
                "'none' across content pages, with /statistics/ making a cookie-free "
                "aggregate request that sends no account credentials or referrer) "
                "alongside sealed profile fields in the app; "
                "and strict separation of technical measurement, research findings, cultural "
                "traditions, and personal outcomes enforced in the publishing gate rather than "
                "left to marketing copy.",
            ),
        ),
        Section(
            heading="Is the audio the same every time?",
            paragraphs=(
                "Given the same parameters and seed, yes. Generation is deterministic, which "
                "is what allows a rendered file to be checked against the description of it.",
            ),
        ),
        Section(
            heading="What does the Free tier include, and how do memberships compare to downloads?",
            paragraphs=(
                "The application's Free tier has no charge and is not a trial that expires: "
                "three sessions a week of up to 20 minutes, seven days of history, and core "
                "frequency, modulation, safety, and Lab EVS controls with no credit card "
                f"required. Premium (9.99 CHF a month or 99.99 CHF a year, {PRICE_TAX_NOTE}) "
                f"and Pro (19.99 CHF a month or 199.99 CHF a year, {PRICE_TAX_NOTE}) are the "
                "paid tiers the application carries today, adding longer unlimited sessions, "
                "experimental Lab cymatics, biofeedback, device integrations, and "
                "research export; check the application's membership page for live billing "
                "availability. Ready-made downloads are separate one-off purchases in euro "
                f"(4 to 18 EUR, {PRICE_TAX_NOTE}) with guest checkout and no account required.",
            ),
        ),
        Section(
            heading="Can I connect heart-rate or EEG sensors?",
            paragraphs=(
                "Standard Bluetooth LE heart-rate sensors (GATT 0x2A37, including R-R intervals) "
                "and closed-loop HRV adaptation are available as experimental Lab workspaces in "
                "the application (Premium and Pro tiers; Free carries zero device integrations), "
                "alongside a deterministic synthetic simulator for testing without hardware. "
                "Visual paced breathing is available to every tier, including Free, and paces the "
                "resonance pattern from your calibration passport. Additional EEG (LSL, "
                "BrainFlow) and wearable connectors sit behind a unified SignalFrame contract "
                "and qualification register so every hardware path states clearly whether it is "
                "live, Lab, or awaiting hardware qualification.",
            ),
        ),
    ),
    boundary=(
        "These answers describe the software and its published records. They are not "
        "medical advice and do not predict an individual result."
    ),
    related=(
        ("/safety/", "Listening safety in full"),
        ("/technology/", "How the signal is constructed"),
        ("/evidence-architecture/", "Why the claims are framed this way"),
    ),
)

PRICING = TopicPage(
    slug="pricing",
    title="Pricing — Ready-Made Fluctara Programmes",
    description=(
        "How a ready-made Fluctara programme is priced: the length it runs to, whether "
        "video is included, the formats delivered, and how to check purchase availability."
    ),
    heading="What a ready-made programme costs",
    lede=(
        "The fifteen programmes on the shelf are prepared before they are listed and are "
        "available to download after a supported purchase completes. Preview listings are "
        "not offers for sale. Prices follow two things: "
        "how long the programme runs and whether its audiovisual edition is included. The "
        "same programme costs the same for everyone, and no price here depends on who is "
        "asking. Membership in the application is a separate thing and is set out at the end."
    ),
    sections=(
        Section(
            heading="Prepared before it is listed",
            paragraphs=(
                "The ready-made programmes are rendered in advance. An enabled purchase "
                "delivers prepared files rather than placing a new render in a queue. "
                "Each programme has an audio edition and an "
                "audiovisual edition prepared the same way.",
                "The downloadable shelf is deliberately separate from the Fluctara application. "
                "The application is the main product and generates interactive sessions; the "
                "ready-made shelf is the simpler route when you want a fixed reviewed programme "
                "without creating an account or entering the application.",
                "The preview on the programmes page is there to show what the choices are "
                "and what they sound and look like. It is not the product and it is not a "
                "sample of one particular file.",
            ),
            rows=(
                Row(
                    "Ready-made",
                    "Rendered in advance. A preview listing is not purchase availability; "
                    "use the programme page to check whether checkout is enabled.",
                ),
                Row(
                    "Application sessions",
                    "Generated and played inside Fluctara. Application access is separate "
                    "from a ready-made programme purchase.",
                ),
            ),
        ),
        Section(
            heading="Two things set the price",
            paragraphs=(
                "Length is the first, because a longer session is more audio to render, "
                "measure and store. Whether video is included is the second, because a "
                "rendered visual is a separate piece of work with its own file.",
                "Nothing else is priced. The carrier, the beat, the phase plan and the "
                "starting programme you build from cost the same whichever you choose, "
                "because none of them changes how much work the render is.",
            ),
            rows=(
                Row(
                    "Length",
                    "Priced in bands rather than per minute, so a session of 31 minutes and "
                    "one of 44 cost the same. The band you land in is shown before you pay.",
                ),
                Row(
                    "Audio, or audio and video",
                    "Audio is delivered in three formats at no difference in price. Video is "
                    "an addition with its own price, not a different edition of the same "
                    "thing.",
                ),
            ),
        ),
        Section(
            heading="The length bands",
            paragraphs=(
                "These are the audio prices in euro, plus VAT where applicable, calculated at "
                "checkout against the country you are buying from, so the amount you pay may "
                "differ from the amount here.",
            ),
            rows=tuple(
                Row(band.label, f"{band.audio_price} ({PRICE_TAX_NOTE})") for band in LENGTH_BANDS
            ),
        ),
        Section(
            heading="With video",
            paragraphs=(
                "A session with video costs double the audio-only price. The video is a "
                "second render rather than a different edition of the first, and it arrives "
                "alongside the three audio files rather than instead of them.",
                "A video you download plays on a display nobody has measured, so it carries "
                "no calibrated visual dose and no full-field flashing. What it carries is "
                "one of the screened Faraday, membrane, single-spiral or double-spiral "
                "fields, with its movement driven phase by phase by the audio beat. "
                "Chladni plates, concentric rings, tunnels and flashing entrainment "
                "profiles are not placed in downloaded videos.",
            ),
            rows=tuple(
                Row(band.label, f"{band.video_price} ({PRICE_TAX_NOTE})") for band in LENGTH_BANDS
            ),
        ),
        Section(
            heading="One video quality, chosen on measurement",
            paragraphs=(
                "Video is delivered at 1920 by 1080, thirty frames a second, H.264 in an MP4 "
                "alongside the audio. One quality rather than a choice of several, because a "
                "choice you cannot judge before buying is not a useful one.",
                "The figures below come from the complete fifteen-programme release rather "
                "than a general video-size table. A field of thin bright lines on black "
                "compresses differently from ordinary camera footage, and the membrane "
                "programmes carry more encoded detail than the spiral programmes. That is "
                "why one honest size cannot be quoted for every hour of this material.",
            ),
            rows=(
                Row(
                    "Delivered resolution and frame rate",
                    "1920 by 1080 at 30 fps for every programme, with H.264 High-profile "
                    "video and stereo 48 kHz AAC audio.",
                ),
                Row(
                    "Measured size range",
                    "The fifteen prepared files range from 0.51 to 1.79 GB per hour when "
                    "normalised by running time. The exact byte length belongs to each "
                    "programme and is verified before it can be offered.",
                ),
                Row(
                    "Complete audiovisual shelf",
                    "Fifteen MP4 files cover 477 minutes and occupy about 6.97 GB in total. "
                    "No alternative resolution is advertised or silently substituted.",
                ),
            ),
        ),
        Section(
            heading="What arrives",
            paragraphs=(
                "Every audio purchase includes all three formats. They are the same render, "
                "encoded three ways, not three different masters. Each file carries what it "
                "was built from inside it — the parameters, the licence, and the digest of "
                "the build that produced it — so it can still be identified years later by "
                "whoever is holding it.",
            ),
            rows=(
                Row(
                    "WAV, 48 kHz, 24-bit",
                    "The master itself, uncompressed. About 1,037 MB for a 60-minute "
                    "session. Its sample values round-trip to within one part in 8,388,607.",
                ),
                Row(
                    "FLAC, 48 kHz, 24-bit",
                    "The same samples, losslessly compressed. Smaller than the WAV by an "
                    "amount that depends on the content.",
                ),
                Row(
                    "MP3, 320 kbit/s constant",
                    "About 144 MB for a 60-minute session. Measured at 78.71 dB against the "
                    "master, where the same file at 128 kbit/s reaches 26.03 dB, and the "
                    "difference between the two channels is preserved to four decimal "
                    "places, which is the part a binaural session depends on.",
                ),
            ),
        ),
        Section(
            heading="Ninety days to download it",
            paragraphs=(
                "A file you buy stays available for ninety days, and you can download it as "
                "many times as you like within that window. Keep your own copy before it "
                "closes: after ninety days your purchase access ends and buying the programme "
                "again is the way back to the download vault.",
                "The protected catalogue master is retained so the same reviewed bytes remain "
                "available to every buyer. The ninety-day limit applies to your purchase access, "
                "not to the integrity of that shared master, and the files are never exposed as "
                "public URLs.",
            ),
        ),
        Section(
            heading="Membership is a different thing entirely",
            paragraphs=(
                f"Everything above buys one file in euro ({PRICE_TAX_NOTE} via Polar). "
                "Membership covers use of the application, where sessions are generated and "
                "played interactively rather than downloaded, and the two do not substitute for "
                "one another: a membership does not include downloads, and a download does not "
                "include the application.",
                "These are the tiers the application carries today, listed in Swiss francs (CHF) "
                "for comparison rather than sold from this page; check the application's "
                "membership page for current billing availability. Free is genuinely free, "
                "requires no credit card, and is not a trial that expires.",
            ),
            rows=(
                Row(
                    "Free",
                    "No charge. Three sessions a week, up to 20 minutes each, seven days of "
                    "history, core frequency, modulation, safety, and Lab EVS controls, no "
                    "device integrations.",
                ),
                Row(
                    f"Premium — 9.99 CHF a month, or 99.99 CHF a year ({PRICE_TAX_NOTE})",
                    "Unlimited sessions up to 60 minutes, three device integrations (Lab), "
                    "ninety days of history, analytics, and experimental Lab "
                    "workspaces for cymatics and biofeedback.",
                ),
                Row(
                    f"Pro — 19.99 CHF a month, or 199.99 CHF a year ({PRICE_TAX_NOTE})",
                    "Unlimited sessions up to 120 minutes, unlimited device integrations (Lab), "
                    "unlimited history, experimental Lab workspaces for SCPN and "
                    "SSGF, and research export.",
                ),
                Row(
                    "Enterprise",
                    "Contact us for pricing (protoscience@anulum.li). Commercial licence outside "
                    "AGPLv3 and multi-tenant deployment agreed case by case, so there is no "
                    "listed figure to quote.",
                ),
            ),
        ),
        Section(
            heading="Check availability on the programme page",
            paragraphs=(
                "This page explains pricing; it does not take payment. A programme is "
                "available to buy only when its page offers an enabled purchase action "
                "with an exact edition and price. A preview alone does not mean it is on sale.",
                "Before it opens, each price needs an approved payment object behind it, a "
                "tested guest checkout, verified delivery of the exact file, a reviewed "
                "licence for what you may do with it, a settled tax treatment, and a "
                "recovery path for a purchase you lose access to. Publishing a price before "
                "those exist would be advertising something that cannot be bought.",
            ),
        ),
    ),
    boundary=(
        "This page explains pricing, not purchase availability. Check the programme page "
        "for an enabled purchase action and the exact edition and price. "
        "Prices exclude any value-added tax, which is settled at checkout. Purchase access "
        "lasts ninety days; keep your downloaded copy before that window closes. The "
        "protected shared catalogue master is retained, not deleted when your access ends. "
        "The membership tiers are the ones the application carries today and are stated here "
        "for comparison, not sold from this page."
    ),
    related=(
        ("/programmes/", "The starting points a session is built from"),
        ("/sessions/", "What running a session actually does"),
        ("/safety/", "Listening safety"),
    ),
)

#: Duplicated from ``fluctara.licensing.personal_use`` because the Pages job
#: runs a bare interpreter with no package installed. A test binds the copies.
MEDIA_LICENCE_VERSION = "2026-08-29"

#: A version carrying this suffix names a document nobody has approved. The
#: catalogue refuses to open for sale while any of the three does, so the sale
#: cannot be switched on ahead of the review that makes the notices true.
DRAFT_VERSION_SUFFIX = "-draft"

LICENCE = TopicPage(
    slug="licence",
    title="Licence — What You May Do With a File You Buy",
    description=(
        "The personal use licence carried by every Fluctara audio and video file: what it "
        "permits, what it does not, and how one delivered copy is told from another."
    ),
    heading="What you may do with a file you buy",
    lede=(
        "A file you buy is licensed to you, for your own listening. Keep it, play it as often "
        "as you like, move it between your own devices. What the licence does not cover is "
        "passing it on — uploading it, sharing it, broadcasting it, or using it in a business "
        "— and each of those has a route that is inside the licence rather than around it. "
        "The full terms are set out here rather than behind a link, because terms nobody "
        "reads bind nobody."
    ),
    sections=(
        Section(
            heading="What the licence permits",
            paragraphs=(
                "This is the permission itself, stated before the limits, because a licence "
                "read only as a list of refusals invites the reader to test it.",
            ),
            bullets=(
                "Listen to or watch the file yourself, as often as you like, for as long as "
                "you keep it.",
                "Keep it on any device you own, and move it between them.",
                "Convert it to another format for your own playback.",
                "Play it where you are, to people who are there with you, outside any "
                "business setting.",
                "Keep your copy after the download window closes.",
            ),
        ),
        Section(
            heading="What it does not permit",
            paragraphs=(
                "The permission above ends if the file is used outside it. Ending it does not "
                "require notice and does not entitle anyone to a refund of a completed "
                "purchase.",
            ),
            bullets=(
                "Uploading it to any public or shared service, including video, music, social "
                "and file-sharing platforms.",
                "Passing it on — sending, selling, lending, or sharing the file or any part "
                "of it, including an excerpt.",
                "Broadcasting or streaming it, or playing it in any public or commercial place.",
                "Using it in a paid or professional practice, in a venue, or as part of a "
                "service offered to others.",
                "Including it in another work, product, or dataset, or using it to train a model.",
                "Removing or altering the identifying information carried inside the file.",
            ),
        ),
        Section(
            heading="The file itself does not enforce this",
            paragraphs=(
                "There is no lock on a downloaded file and we are not going to suggest "
                "otherwise. A WAV, an MP3 and an MP4 are open formats with no copy "
                "protection in them, anything of the sort would be stripped out in minutes, "
                "and every scheme that has been tried broke playback for the people who paid "
                "rather than for the people who did not.",
                "So the licence is a permission, not a mechanism. What sits behind it is "
                "two things we can actually do: state the boundary exactly, and write it "
                "inside the file so it is still legible years after the page that sold it. "
                "There is no third thing. We do not mark copies individually, so an uploaded "
                "file cannot be traced back to whoever bought it — we would rather say that "
                "than imply a capability we chose not to build.",
            ),
        ),
        Section(
            heading="Your copy is identical to everybody else's",
            paragraphs=(
                "The file you download is byte for byte the file every other buyer of the "
                "same session downloads. It carries what it was built from — the programme, "
                "the beat and carrier, the length, the digest of the build, and the licence "
                "with its version — and nothing that distinguishes your copy from anyone "
                "else's.",
                "That was a decision rather than an omission. Marking each copy would let us "
                "trace a leaked file back to an order, and it would mean the file carried "
                "something about you into every place it was ever posted. Metadata travels "
                "with a file. We would rather not be able to trace an upload than build a "
                "product that quietly tags the person who paid for it.",
                "It has a second consequence worth stating: because every copy is the same "
                "file, it is stored once and addressed by its digest. You can check that what "
                "you received is what was published, and so can anybody else.",
            ),
            rows=(
                Row(
                    "In the file",
                    "The programme, the beat and carrier, the length, the digest of the build "
                    "that produced it, and the licence with its version.",
                ),
                Row(
                    "Not in the file",
                    "Your name, your email address, your payment details, your country, the "
                    "time you bought it, and any reference that would single out your copy.",
                ),
            ),
        ),
        Section(
            heading="If a copy is published anyway",
            paragraphs=(
                "We can ask the platform to remove an unauthorised copy using evidence "
                "of our rights in the programme. Because every buyer receives identical "
                "bytes, the uploaded file alone does not identify a buyer or an order.",
                "We do not use automated content matching and do not intend to. A ten hertz "
                "beat on a two hundred hertz carrier is not distinctive enough to match "
                "reliably, and a matcher trained on it would claim other people's recordings "
                "as readily as our own. Taking down somebody else's work by accident is a "
                "worse outcome than missing a copy of ours.",
            ),
        ),
        Section(
            heading="A different use needs a different licence",
            paragraphs=(
                "Practice, venue, broadcast and commercial use are available under a separate "
                "licence. Ask at protoscience@anulum.li rather than assuming the answer is "
                "no — a therapist who wants to play a session in a consulting room is asking "
                "a reasonable question, and the personal licence is simply the wrong "
                "instrument for it.",
            ),
        ),
        Section(
            heading="What the licence does not reach",
            paragraphs=(
                "It covers the recording delivered to you. It does not claim the frequencies, "
                "the method, or the idea of a binaural session, none of which anybody owns. "
                "Nothing here restricts you from generating comparable audio yourself, from "
                "any source, including ours: the source code is published under the GNU "
                "Affero General Public License and says so.",
                f"This is version {MEDIA_LICENCE_VERSION} of the personal use licence. "
                "Files carry the "
                "version they were sold under, and a later version does not reach back and "
                "change it.",
            ),
        ),
    ),
    boundary=(
        "This page states the permission attached to a purchased media file. It is not legal "
        "advice, and it is not the licence on the Fluctara source code, which is published "
        "separately."
    ),
    related=(
        ("/pricing/", "What a session costs"),
        ("/data-and-privacy/", "What we hold about you"),
        ("/about/", "Who publishes Fluctara"),
    ),
)


#: Marker for a fact only the owner holds. The site gate refuses to publish any
#: page still containing one, so a draft cannot reach the web by being forgotten.
OWNER_PLACEHOLDER = "[[OWNER:"

#: Versions the purchase form posts. The checkout requires all three and matches
#: its field set exactly, so a version here must name a document that exists.
TERMS_VERSION = "2026-12-26"
STATUTORY_RIGHTS_NOTICE_VERSION = "2026-12-26"

TERMS = TopicPage(
    slug="terms-of-sale",
    title="Terms of Sale — Buying Fluctara Audio Sessions",
    description=(
        "What you are buying, who you are buying it from, how it is delivered, what it "
        "costs, and what happens if something is wrong."
    ),
    heading="Terms of sale",
    lede=(
        "These terms cover buying an audio session from this site. They are written to be "
        "read rather than clicked past, so they are short and they say the awkward parts "
        "out loud. They do not reduce any right the law gives you as a consumer, and where "
        "they appear to, the law wins."
    ),
    sections=(
        Section(
            heading="Who you are buying from",
            paragraphs=(
                "Two parties stand behind a purchase, and each answers for its own part. "
                "Miroslav Šotek makes the sessions and licenses them to you. Polar Software, "
                "Inc. sells them: it takes your payment, charges the tax and issues the "
                "invoice. On this page the seller always means Polar, and we always means "
                "the supplier.",
                "Fluctara is developed within the Anulum Institute; the supplier is the "
                "person, not the institute. That is stated plainly because a project name "
                "is not a party to a contract, and you are entitled to know who is. The "
                "contact address reaches a human for anything on this page.",
            ),
            rows=(
                Row(
                    "Supplier and licensor",
                    "Miroslav Šotek, Anulum Institute / ANULUM / Fortis Studio, operating "
                    "Fluctara as a Swiss sole proprietor (Einzelunternehmer) trading as "
                    "Sotek Schafft.",
                ),
                Row("Seller", "Polar Software, Inc."),
                Row("Pseudonym", "anulum"),
                Row(
                    "Address of the supplier",
                    "Obergasse 8, CH-9437 Marbach SG, Canton St. Gallen, Switzerland",
                ),
                Row(
                    "VAT",
                    "The supplier is not registered for value-added tax. The seller handles "
                    "the tax on your purchase — see the section on price and tax.",
                ),
                Row("Contact", "protoscience@anulum.li"),
            ),
        ),
        Section(
            heading="What you are buying",
            paragraphs=(
                "A licence to one ready-made programme, and the files that carry it. Not a "
                "subscription, not a service, and not access to something that could later "
                "be taken away: once a file is on your machine it is yours to keep under "
                "the file licence, and that stays true if this site closes.",
                "An audio purchase delivers the same programme in WAV, FLAC and MP3 at one "
                "price. The audiovisual edition delivers those same three audio files plus "
                "the programme's 1080p30 MP4. Buying is not a choice between audio formats.",
            ),
            bullets=(
                "What the licence lets you do, and what it does not, is set out in full on "
                "the file licence page.",
                "Every listed programme is rendered and reviewed before you buy it, then "
                "downloads immediately after payment.",
                "The audiovisual edition adds its programme-bound MP4; it does not replace "
                "any of the three audio files.",
            ),
        ),
        Section(
            heading="Price and tax",
            paragraphs=(
                "Prices are published on the pricing page and depend on two things only: "
                "how long the session runs and whether video is included. The same session "
                "costs the same for everyone, and no price depends on who is asking.",
                "Value-added tax is calculated at checkout against the country you are "
                "buying from, so the amount you pay may differ from the amount shown on the "
                "pricing page. The total is shown before you confirm, and the invoice comes "
                "from the seller.",
            ),
            rows=(
                Row("Currency", "Euro"),
                Row(
                    "Seller",
                    "Polar Software, Inc. takes the payment, calculates and remits the tax "
                    "due in your country, and issues the invoice, so your contract of sale "
                    "is with Polar.",
                ),
                Row(
                    "What that means for you",
                    "Polar answers for the money. Everything about the session itself — what "
                    "it is, whether it works, and what you may do with it — is ours, and this "
                    "page is where we say so.",
                ),
            ),
        ),
        Section(
            heading="Payment",
            paragraphs=(
                "Polar takes the payment on a page it hosts. We never see "
                "your card details and never hold them; what reaches us is that a payment "
                "succeeded, for which session, and an email address to deliver it to.",
                "If a payment fails, nothing is charged and nothing is delivered. You can "
                "try again without anything being held against the attempt.",
            ),
            rows=(
                Row("Provider", "Polar"),
                Row(
                    "What we receive",
                    "The fact of payment, the session bought, and your email address",
                ),
                Row(
                    "What we never receive",
                    "Card numbers, bank details, or anything that could be used to charge you",
                ),
            ),
        ),
        Section(
            heading="Delivery",
            paragraphs=(
                "Delivery is a download rather than a shipment. After payment you get a "
                "link by email; it opens a page listing the files your purchase covers, and "
                "each can be downloaded and re-downloaded.",
                "Downloads resume if a connection drops, and every file is checked against "
                "the digest recorded when it was made before a byte is sent — so a corrupted "
                "or substituted file is not delivered at all rather than delivered quietly.",
            ),
            rows=(
                Row("How it arrives", "A link by email to the address given at checkout"),
                Row("When", "Immediately after payment for every listed programme"),
                Row(
                    "Download window",
                    "Ninety days from purchase, with no limit on how many times you download "
                    "inside it. This is the window the pricing page states, and the two pages "
                    "say one thing on purpose.",
                ),
                Row(
                    "After it closes",
                    "Access ends and buying it again is the way back to it. Download the "
                    "files while the window is open — the licence lets you keep them for "
                    "good, and that is the part that does not expire.",
                ),
                Row(
                    "If the link stops working inside the window",
                    "Write to the contact address and it is reissued to the same email. That "
                    "covers a broken link, not an expired window.",
                ),
            ),
        ),
        Section(
            heading="Your right to change your mind",
            paragraphs=(
                "You have fourteen days from the purchase to change your mind without giving "
                "a reason, and you get your money back. That right ends early when you "
                "download a file, in any format, because a downloaded file cannot be given "
                "back. Buying here asks you to accept that before you pay. The statutory "
                "rights notice explains exactly what you are giving up and what you keep, "
                "and it is worth reading before you buy rather than after.",
                "The form “Withdraw from contract here” is linked at the foot of every page. It "
                "works without an account, and you get a confirmation with the date and time by "
                "email. A message in your own words to the contact address counts just the same.",
                "Everything you keep — the right to a file that works, matches its "
                "description, and is what was advertised — is unaffected by anything on this "
                "page.",
            ),
        ),
        Section(
            heading="If something is wrong",
            paragraphs=(
                "Write to the contact address and say what happened. A file that will not "
                "play, does not match what the page described, or never arrived is our "
                "problem to fix, and the fix is a working file. If we cannot provide one, "
                "you get your money back.",
                "We would rather hear about it than have you assume it is not worth "
                "mentioning. There is no form to fill in.",
            ),
        ),
        Section(
            heading="When you get your money back",
            paragraphs=(
                "These are all the reasons for a refund. The server records when a file of a "
                "purchase is first downloaded, so the answer does not depend on how "
                "convincing anyone is.",
                "In every other case a completed purchase is not refunded, above all once a "
                "file has been downloaded in any format. The same holds when the ninety days "
                "for downloading have passed, and when access ended because the file licence "
                "was broken.",
                "Polar can also refund a payment by its own decision under its own terms. "
                "When a purchase is refunded in full, for whatever reason, access to its files "
                "on this site ends.",
            ),
            rows=(
                Row(
                    "You changed your mind",
                    "Within fourteen days of the purchase, as long as no file of it has been "
                    "downloaded. No reason needed.",
                ),
                Row(
                    "Faulty or wrong file",
                    "Repaired or replaced. Refunded if neither is possible.",
                ),
                Row("Never delivered", "Delivered. Refunded if that is not possible."),
                Row("Paid twice", "The second payment for the same purchase is refunded."),
                Row(
                    "Required by law",
                    "Refunded wherever the law gives you that right, whatever else this page says.",
                ),
            ),
        ),
        Section(
            heading="When access can end",
            paragraphs=(
                "A file already downloaded stays yours; nothing here reaches onto your "
                "machine. We end the download link and any further purchase only where the "
                "file licence has been broken — uploading a purchased session, passing it "
                "on, or reselling it. That ends a permission you were given, and it is no "
                "reason for a refund.",
                "Access also ends when the ninety days have passed or when the purchase has "
                "been refunded in full.",
            ),
        ),
        Section(
            heading="Law, complaints, and these terms changing",
            paragraphs=(
                "If a complaint is not resolved by writing to us, you may take it to the "
                "consumer authority or the courts of the country you live in; buying from a "
                "trader in another country does not move that.",
                "These terms carry a version, and the version you agreed to is the one "
                "recorded with your purchase. Changing them later does not change what was "
                "agreed when you bought.",
            ),
            rows=(
                Row(
                    "Governing law",
                    "Swiss law, where the supplier is established. If you live in the "
                    "European Union, the European Economic Area or the United Kingdom, the "
                    "mandatory consumer protections of your own country apply as well, and "
                    "this clause does not take them from you.",
                ),
                Row(
                    "Language",
                    "These terms are written in English, and the English text decides. A "
                    "translation is there to help you read them.",
                ),
                Row("Version", TERMS_VERSION),
            ),
        ),
    ),
    boundary=(
        "Nothing on this page is legal advice, and nothing on it reduces a statutory "
        "consumer right. Fluctara is not a medical device and does not diagnose, treat, "
        "cure or prevent any condition; buying a session does not change that."
    ),
    related=(
        ("/statutory-rights/", "What you keep and what you give up"),
        ("/licence/", "What you may do with a file you buy"),
        ("/pricing/", "What a ready-made programme costs"),
        ("/terms.html", "Terms of Service, which cover the application rather than a purchase"),
    ),
)


STATUTORY_RIGHTS = TopicPage(
    slug="statutory-rights",
    title="Statutory Rights Notice — Immediate Delivery of Digital Content",
    description=(
        "The fourteen-day right to withdraw, why immediate delivery of a digital file is "
        "an exception to it, and which rights are not affected either way."
    ),
    heading="What you keep, and what you give up",
    lede=(
        "This page exists because the law requires you to be told one specific thing before "
        "you buy a file that downloads immediately, and to agree to it knowingly rather "
        "than by scrolling past. It is short on purpose."
    ),
    sections=(
        Section(
            heading="The right you normally have",
            paragraphs=(
                "When you buy from a trader at a distance you can usually change your mind "
                "within fourteen days and get your money back, without giving a reason and "
                "without anything having gone wrong. It is not a remedy for a fault; it is a "
                "right to reconsider.",
            ),
        ),
        Section(
            heading="Why a downloaded file is different",
            paragraphs=(
                "That right ends early for digital content that you asked to receive "
                "straight away. Once the download begins, the thing you would be returning "
                "is already in your hands and cannot be taken back — so the law lets a "
                "trader deliver immediately only if you have first asked for it and "
                "confirmed that you know what it ends.",
                "That is what the two tick boxes in the purchase form are. They are not "
                "administrative: with both ticked, your first download ends the right.",
            ),
            rows=(
                Row(
                    "You ask for immediate delivery",
                    "You want the files now rather than after fourteen days",
                ),
                Row(
                    "You acknowledge what that costs",
                    "You understand that the fourteen-day right to withdraw ends once the "
                    "download begins, and you will not get it back",
                ),
            ),
        ),
        Section(
            heading="Said plainly",
            paragraphs=(
                "If you tick both boxes and download the files, you cannot then change your "
                "mind and ask for the money back simply because you would rather not have "
                "bought it. That is the whole of what you are giving up, and it is worth "
                "being sure before you click rather than finding out afterwards.",
            ),
        ),
        Section(
            heading="What you keep, whatever you tick",
            paragraphs=(
                "Giving up the right to reconsider is not giving up the right to get what "
                "you paid for. None of the following is affected, and no term of ours can "
                "reduce them.",
            ),
            bullets=(
                "The file has to work, and to be the session the page described.",
                "It has to match what was advertised — the length, the beat, the carrier, "
                "and the formats.",
                "If it is faulty, wrong, or never arrives, you are entitled to a remedy: a "
                "working file, or your money back.",
                "You keep every right your national consumer law gives you, including the "
                "right to complain to your own consumer authority or court.",
            ),
        ),
        Section(
            heading="Until you download, nothing is lost",
            paragraphs=(
                "There is no way to buy here without accepting immediate delivery — every "
                "purchase is delivered at once, so both boxes are part of every purchase. "
                "Ticking them does not end the right by itself. Only a download does.",
                "If you have not downloaded any file, you can withdraw within fourteen days "
                "of buying and have your money back. You do not need a reason and you do not "
                "need to argue: whether a file was fetched is a fact we can check, so the "
                "answer does not depend on how convincing you are.",
            ),
            rows=(
                Row(
                    "If you have not downloaded",
                    "Full refund within fourteen days of the purchase, no reason required",
                ),
                Row(
                    "If you have downloaded a file, in any format",
                    "The right to withdraw has ended, and a fault is still a fault — see above",
                ),
                Row(
                    "How to withdraw",
                    "With the form “Withdraw from contract here” at the foot of every page, or "
                    "with a message in your own words",
                ),
                Row(
                    "Who to ask",
                    (
                        "Write to us. The payment sits with Polar as the seller, and "
                        "we deal with them so you do not have to"
                    ),
                ),
            ),
        ),
        Section(
            heading="Version and record",
            paragraphs=(
                "The version of this notice you agreed to is recorded with your purchase, "
                "so what you were told is recoverable later rather than being whatever this "
                "page says today.",
            ),
            rows=(Row("Version", STATUTORY_RIGHTS_NOTICE_VERSION),),
        ),
    ),
    boundary=(
        "This page describes consumer rights in general terms and is not legal advice. "
        "Where it and the law of your country differ, the law is right and this page is "
        "wrong; tell us and it will be corrected."
    ),
    related=(
        ("/terms-of-sale/", "Terms of sale"),
        ("/licence/", "What you may do with a file you buy"),
    ),
)

STATISTICS = TopicPage(
    slug="statistics",
    title="Public Statistics — Daily Aggregate Account Count — Fluctara",
    description=(
        "Daily aggregate count of registered Fluctara accounts, excluding team accounts, "
        "published from a read-only UTC snapshot with no tracking or cookies."
    ),
    heading="Public statistics",
    lede=(
        "Published from a once-daily read-only aggregate snapshot on app.fluctara.com. "
        "The figure counts registered accounts, excluding team accounts, as of the "
        "stated UTC date."
    ),
    sections=(
        Section(
            heading="What is counted",
            paragraphs=(
                "The figure on this page is the number of registered Fluctara accounts, "
                "excluding team accounts, recorded in the latest daily UTC aggregate "
                "snapshot. Accounts holding permanent owner, admin, author, or team grants "
                "are excluded so internal operator accounts are never counted as external "
                "users.",
                "The endpoint never counts live on request and never estimates a number. "
                "Before the first daily snapshot is recorded, or when JavaScript is "
                "disabled or the endpoint cannot be reached, this page reads Statistics "
                "unavailable.",
            ),
            rows=(
                Row(
                    "Registered users",
                    "Registered Fluctara accounts, excluding team accounts (accounts "
                    "holding a permanent owner, admin, author, or team grant).",
                ),
                Row(
                    "As of (UTC)",
                    "The UTC calendar date (YYYY-MM-DD) on which the daily snapshot was recorded.",
                ),
                Row(
                    "Unavailable state",
                    "Shown as Statistics unavailable before the first snapshot, without "
                    "JavaScript, or on any network or schema failure.",
                ),
            ),
        ),
        Section(
            heading="Privacy and network boundary",
            paragraphs=(
                "The underlying snapshot stores aggregate integers only: never email "
                "addresses, account identifiers, IP addresses, or session records. The "
                "public response carries only the external registered-account count, the "
                "UTC snapshot date, and the schema version.",
                "This page is the only route on fluctara.com whose Content Security "
                "Policy permits connect-src https://app.fluctara.com. Its script requests "
                "GET /api/v1/public/statistics with credentials omitted and no-referrer "
                "set, sending no account credentials, cookies, or referrer header, and "
                "writes nothing to browser storage. Every other page on fluctara.com "
                "retains connect-src 'none'.",
            ),
        ),
    ),
    boundary=(
        "An account count is an operational aggregate only. It does not measure active "
        "listening, personal benefit, clinical validation, or product efficacy, and "
        "Fluctara makes no marketing claim from this figure. Fluctara is not a medical "
        "device and does not diagnose, treat, or replace professional care."
    ),
    related=(
        ("/data-and-privacy/", "How data and browser boundaries are enforced"),
        ("/reliability/", "Reviewed public reliability notices"),
        ("/about/", "Authorship, licensing, and project background"),
    ),
)

TOPIC_PAGES: tuple[TopicPage, ...] = (
    TECHNOLOGY,
    SESSIONS,
    VISUAL,
    DATA,
    SAFETY,
    EVIDENCE_ARCHITECTURE,
    DEVELOPERS,
    ABOUT,
    FAQ,
    PRICING,
    LICENCE,
    TERMS,
    STATUTORY_RIGHTS,
    STATISTICS,
)
