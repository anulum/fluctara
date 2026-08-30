# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authored copy for the public topic pages
# ruff: noqa: E501  -- authored SVG markup cannot be wrapped without altering it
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
                    svg='<svg viewBox="0 0 640 360" role="img" aria-labelledby="phase-desc" focusable="false"><desc id="phase-desc">Layered sinusoidal phase geometry. Four static sinusoidal lines cross a dark field at different phases.</desc><path class="wave wave-one" d="M0 184 C52 72 108 72 160 184 S268 296 320 184 S428 72 480 184 S588 296 640 184"/><path class="wave wave-two" d="M0 218 C62 120 98 120 160 218 S258 316 320 218 S418 120 480 218 S578 316 640 218"/><path class="wave wave-three" d="M0 142 C44 246 116 246 160 142 S276 38 320 142 S436 246 480 142 S596 38 640 142"/><path class="axis" d="M28 180 H612"/></svg>',
                ),
                Figure(
                    label="02 / Simulation",
                    heading="Cymatics as form",
                    caption=(
                        "A computational study of symmetry and nodal structure. It is not "
                        "footage of a material experiment and does not claim a biological "
                        "effect."
                    ),
                    svg='<svg viewBox="0 0 640 360" role="img" aria-labelledby="cymatics-desc" focusable="false"><desc id="cymatics-desc">Simulated radial cymatics study. A static radial line pattern labelled as a simulation, not a physical experiment.</desc><g class="cymatics-rings"><circle cx="320" cy="180" r="46"/><circle cx="320" cy="180" r="88"/><circle cx="320" cy="180" r="132"/><path d="M320 32 V328 M172 180 H468 M215 75 L425 285 M425 75 L215 285"/><path d="M320 48 C370 94 406 130 452 180 C406 230 370 266 320 312 C270 266 234 230 188 180 C234 130 270 94 320 48Z"/></g></svg>',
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
                    svg='<svg viewBox="0 0 640 360" role="img" aria-labelledby="stimulus-desc" focusable="false"><desc id="stimulus-desc">Static visual-stimulus protocol frame. A low-density static field of concentric arcs and vertical markers, shown without flashing or animation.</desc><g class="stimulus-field"><circle cx="320" cy="180" r="44"/><circle cx="320" cy="180" r="92"/><circle cx="320" cy="180" r="146"/><path d="M90 180 H550 M320 38 V322"/><path d="M132 102 C218 140 422 140 508 102 M132 258 C218 220 422 220 508 258"/></g></svg>',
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
            heading="This website cannot talk to a server",
            paragraphs=(
                "The public site you are reading declares a Content Security Policy with "
                "connect-src set to none. That is not a preference — it is enforced by your "
                "browser. No script on this site can open a network connection, so the pages "
                "you read here cannot be reported anywhere, and the site cannot be turned "
                "into a tracker even by someone who modifies it.",
                "The site loads no third-party scripts, no third-party stylesheets, and no "
                "third-party fonts. There is no analytics bundle, because there is no "
                "mechanism by which one could send anything.",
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
        "Practical safety guidance for structured audio sessions: comfortable volume, when "
        "to stop, when not to listen, photosensitivity, and the boundary against medical use."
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
        ("/visual/", "How visual stimulus is declared"),
        ("/evidence-architecture/", "What the evidence does and does not support"),
    ),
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
                    "HTTP API",
                    "The application and any integration talk to the same API. Request and "
                    "response shapes are typed contracts rather than conventions.",
                ),
                Row(
                    "Command line",
                    "Session generation and calibration, plus the operational commands the "
                    "service itself is run with: verified backups, restore and recovery "
                    "drills, audio routing inventory and probes, evidence migration and "
                    "export, and conformance runs.",
                ),
                Row(
                    "Native acceleration",
                    "The signal path has a compiled implementation alongside the Python one. "
                    "Both are exercised by the same test suite, and their agreement is "
                    "checked rather than assumed.",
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
        "Fluctara is developed within the Anulum Institute. It is a small project, and the "
        "person responsible for what it publishes is named."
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
    ),
    boundary=(
        "Fluctara is not a medical device and does not diagnose, treat, or replace "
        "professional care."
    ),
    related=(
        ("/evidence-architecture/", "How claims are separated and checked"),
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
                "Mainly in what is claimed. The usual pattern in this category is a headline "
                "efficacy figure and no statement of limits. Fluctara publishes what it "
                "generates and what it measures, separates technical facts from research "
                "findings from personal outcomes, and enforces that separation in the "
                "publishing process rather than relying on editorial discipline.",
            ),
        ),
        Section(
            heading="Is the audio the same every time?",
            paragraphs=(
                "Given the same parameters and seed, yes. Generation is deterministic, which "
                "is what allows a rendered file to be checked against the description of it.",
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
    title="Pricing — How a Session Built to Order Is Priced",
    description=(
        "How a Fluctara session is priced: the length it runs to, whether video is "
        "included, the formats delivered, and why nothing is for sale yet."
    ),
    heading="What a built session costs",
    lede=(
        "Most sessions are ready to download the moment you pay for them. If you want one "
        "built to a shape that is not on the shelf, that is an extra rather than the normal "
        "way through. Either way the price follows two things and nothing else: how long "
        "the session runs and whether video is included. The same session costs the same "
        "for everyone, and no price here depends on who is asking. Membership in the "
        "application is a separate thing and is set out at the end."
    ),
    sections=(
        Section(
            heading="Ready now, or built to order",
            paragraphs=(
                "The programmes listed on the programmes page are rendered in advance and "
                "wait for you. You pay, and the files are there — no queue, no render, "
                "nothing to wait for. Several of them come with video prepared the same way.",
                "Building your own is the extra. You set the length, the beat and the "
                "carrier within the bounds each programme declares, and the session is "
                "generated for you after payment. It costs three euro more than the same "
                "length off the shelf, and it is not instant, because it has to be made.",
                "The preview on the programmes page is there to show what the choices are "
                "and what they sound and look like. It is not the product and it is not a "
                "sample of one particular file.",
            ),
            rows=(
                Row(
                    "Ready-made",
                    "Rendered in advance, available immediately, and reviewed before it is "
                    "listed. This is the normal way to buy.",
                ),
                Row(
                    "Built to order — 3 EUR extra",
                    "Configured by you inside the bounds the programme declares, generated "
                    "after payment, and delivered when the render finishes.",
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
                "These are the audio prices in euro. Value-added tax is settled at checkout "
                "against the country you are buying from, so the amount you pay may differ "
                "from the amount here.",
            ),
            rows=tuple(Row(band.label, band.audio_price) for band in LENGTH_BANDS),
        ),
        Section(
            heading="With video",
            paragraphs=(
                "A session with video costs double the audio-only price. The video is a "
                "second render rather than a different edition of the first, and it arrives "
                "alongside the three audio files rather than instead of them.",
                "A video you download plays on a display nobody has measured, so it carries "
                "no calibrated visual dose and no full-field flashing. What it carries is "
                "what the preview shows: the plate and membrane figures, the spirals, and "
                "the oscilloscope, moving with the audio.",
            ),
            rows=tuple(Row(band.label, band.video_price) for band in LENGTH_BANDS),
        ),
        Section(
            heading="One video quality, chosen on measurement",
            paragraphs=(
                "Video is delivered at 1920 by 1080, thirty frames a second, H.264 in an MP4 "
                "alongside the audio. One quality rather than a choice of several, because a "
                "choice you cannot judge before buying is not a useful one.",
                "The figures below are why. They are measured on this material rather than "
                "taken from a general table: a rendered field of thin bright lines on black "
                "compresses unlike ordinary video. Four times the resolution costs eleven "
                "times the processing for a picture whose detail is a one-pixel line, and a "
                "session that took most of a day to produce would not be a session you could "
                "order.",
            ),
            rows=(
                Row(
                    "1280 by 720, 30 fps",
                    "About 0.40 GB for an hour. Cheapest to produce, and visibly coarse on "
                    "the thin nodal lines the figures are made of.",
                ),
                Row(
                    "1920 by 1080, 30 fps — what is delivered",
                    "About 0.56 GB for an hour, and roughly forty minutes of processing to "
                    "encode it. The figures rotate slowly enough that thirty frames a second "
                    "carries them without judder.",
                ),
                Row(
                    "1920 by 1080, 60 fps",
                    "About 0.92 GB and nearly double the processing, for motion that is "
                    "already smooth at thirty.",
                ),
                Row(
                    "3840 by 2160, 60 fps",
                    "About 1.81 GB and roughly seven hours of encoding for one hour of "
                    "video. Not offered.",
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
                "closes: after ninety days the file is deleted and buying it again is the "
                "only way back to it.",
                "Storage is a running cost for us, and ninety days is the window we hold "
                "a file open for. There is a second reason to close it: a file bought under "
                "your name is your data, and keeping it after nobody needs it any more is a "
                "liability rather than a service.",
            ),
        ),
        Section(
            heading="Membership is a different thing entirely",
            paragraphs=(
                "Everything above buys one file. Membership buys use of the application, "
                "where sessions are generated and played rather than downloaded, and the two "
                "do not substitute for one another: a membership does not include downloads, "
                "and a download does not include the application.",
                "These are the tiers the application carries today. Free is genuinely free "
                "and is not a trial that expires.",
            ),
            rows=(
                Row(
                    "Free",
                    "No charge. Three sessions a week, up to 20 minutes each, seven days of "
                    "history, no device integrations.",
                ),
                Row(
                    "Premium — 9.99 EUR a month, or 99.99 a year",
                    "Unlimited sessions up to 60 minutes, three device integrations, ninety "
                    "days of history, expert mode.",
                ),
                Row(
                    "Pro — 19.99 EUR a month, or 199.99 a year",
                    "Unlimited sessions up to 120 minutes, unlimited device integrations, "
                    "unlimited history, expert mode.",
                ),
                Row(
                    "Enterprise",
                    "Contact us for pricing. What it covers is agreed case by case, so there "
                    "is no listed figure to quote.",
                ),
            ),
        ),
        Section(
            heading="Nothing on this page is for sale yet",
            paragraphs=(
                "These are the prices a session will carry, not prices you can pay today. "
                "The purchase path is not open, and this page does not offer one.",
                "Before it opens, each price needs an approved payment object behind it, a "
                "tested guest checkout, verified delivery of the exact file, a reviewed "
                "licence for what you may do with it, a settled tax treatment, and a "
                "recovery path for a purchase you lose access to. Publishing a price before "
                "those exist would be advertising something that cannot be bought.",
            ),
        ),
    ),
    boundary=(
        "This page states how a session is priced. It is not an offer, it does not create a "
        "contract, and no amount here is payable, because the purchase path is not open. "
        "Prices exclude any value-added tax, which is settled at checkout. Purchased files "
        "are kept for ninety days and then deleted, so the copy you keep is the lasting one. "
        "The membership tiers are the ones the application carries today and are stated here "
        "for comparison, not sold from this page."
    ),
    related=(
        ("/programmes/", "The starting points a session is built from"),
        ("/sessions/", "What running a session actually does"),
        ("/safety/", "Listening safety"),
    ),
)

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
                "three things we can actually do: state the boundary exactly, write it inside "
                "the file so it is still legible years after the page that sold it, and make "
                "each delivered copy tell us which order it came from. Together those turn an "
                "upload from something anonymous into something traceable, which is the "
                "honest limit of what a downloadable file allows.",
            ),
        ),
        Section(
            heading="Every copy carries its own reference",
            paragraphs=(
                "A file issued to you carries a short reference in its metadata, alongside "
                "the parameters it was built from and the licence it was sold under. The "
                "reference identifies the copy. It does not identify you: it is not your "
                "name, your address or anything derived from them, and it is matched to an "
                "order only in our own records.",
                "That is deliberate, and it protects you rather than us. Metadata travels "
                "with a file, so anything written there would become public the moment the "
                "file was posted anywhere. Putting a buyer's address in it would be a "
                "disclosure we had caused, so the field refuses one.",
            ),
            rows=(
                Row(
                    "In the file",
                    "The programme, the beat and carrier, the length, the digest of the build "
                    "that produced it, the licence and its version, and an opaque copy "
                    "reference.",
                ),
                Row(
                    "Not in the file",
                    "Your name, your email address, your payment details, your country, and "
                    "the time you bought it.",
                ),
            ),
        ),
        Section(
            heading="If a copy is published anyway",
            paragraphs=(
                "We ask the platform to take it down, and the reference tells us which order "
                "it was issued against. The licence on that order ends at that point, and "
                "with it any further access to files bought under it.",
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
                "This is version 2026-08-29 of the personal use licence. Files carry the "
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
)
