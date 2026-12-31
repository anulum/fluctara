# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authored copy for the per-offer preview pages
"""Hold the authored copy for each build offer as reviewable data.

The numbers a page shows — band, beat, carrier, phases, minutes, difficulty —
are **not** here. They live once in ``operations/catalogue/build_offers.json``
and the renderer merges them. Restating a carrier frequency in prose is how a
page ends up disagreeing with the catalogue it was generated from.

What is here is what a number cannot say: what the signal is, where the carrier
comes from, how the phase plan moves, and what the programme does not claim.

**Facts that several offers share are written once.** Three offers use a 396 Hz
carrier and three use 528 Hz; the note explaining a carrier is keyed by the
frequency, not repeated per programme. The same holds for the four EEG bands.

**On the names.** Five of the fifteen are outcome claims — the owner has settled
that the names stay as they are. This module is therefore where the honesty
lives: the name is the name, and the prose beside it states plainly what is
being sold and what is not. A page that amplified its own title would put the
site in contradiction with its own evidence record.

This module must not import ``fluctara``. The Pages workflow runs a bare
interpreter with no package installed, so a site generator that imports the
package breaks every deploy.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Said on every offer page, because it is the single most load-bearing fact
#: about this catalogue and the one a visitor is least likely to know.
CARRIER_PRINCIPLE = (
    "The carrier is the pitch you actually hear. The binaural difference — the part that "
    "makes this a structured session rather than a tone — lives between the two channels "
    "and is set by the beat, not by the carrier. Choosing one carrier over another is a "
    "tonal choice, the way picking a key is a tonal choice. It is not a functional one."
)

#: Said on every offer page, next to the headline numbers, because a reader who
#: does not know this will misread every programme in the catalogue.
PHASE_SHAPE_PRINCIPLE = (
    "The beat and carrier above describe the first main phase, not what plays for the whole "
    "length. Every programme starts in the alpha band. The plan below shows the frequencies "
    "and duration of each phase. In programmes with two main phases, check both rows for "
    "changes in the beat."
)

#: Use the template descriptions for two otherwise ambiguous titles in the phase
#: table. The recording metadata and the names used by the player stay unchanged.
PHASE_TITLES = {
    ("instant_calm", "emergence"): "Balanced return",
    ("pre_performance", "induction"): "Alpha centring",
}

#: Said on every offer page. The catalogue is not open for sale.
OFFER_STATE_NOTICE = (
    "This is one of the starting points a session is built from, published in full — "
    "phase plan, parameters and an excerpt you can hear — so the whole range is visible "
    "before anything is priced. Nothing is on sale yet; when it is, what you buy is built "
    "to the plan on this page."
)

#: Said on every offer page once the catalogue is open for sale. It *replaces*
#: OFFER_STATE_NOTICE rather than sitting beside it: the two make opposite
#: statements about the same page, and a page carrying both is a page that lies.
ON_SALE_STATE_NOTICE = (
    "This is one of the starting points a session is built from, published in full — "
    "phase plan, parameters and an excerpt you can hear — so you can see what you are "
    "buying before you buy it. What arrives is rendered to the plan on this page, in "
    "three formats, at one price."
)

#: The sentence a page carries is a function of the catalogue's state, so an
#: offer cannot be rendered in one state while carrying the other's sentence.
OFFER_STATE_NOTICES = {
    "preview": OFFER_STATE_NOTICE,
    "on_sale": ON_SALE_STATE_NOTICE,
}


@dataclass(frozen=True)
class CarrierNote:
    """Where one carrier frequency comes from, told once for every offer using it."""

    #: The short label shown beside the frequency.
    tradition: str
    #: What the tradition is, historically, without endorsing or mocking it.
    account: str
    #: What is checkable about the number, and what is not.
    standing: str


@dataclass(frozen=True)
class OfferCopy:
    """The authored prose for one offer. Numbers come from the catalogue record."""

    #: One paragraph under the hero. Describes the session, never an outcome.
    lede: str
    #: How this particular beat sits inside its band, and why this one was chosen.
    signal: str
    #: What the phase plan does across its declared phases.
    phase_plan: str
    #: What the name might be read to promise, and what is actually being sold.
    not_claimed: str
    #: Practical, non-claiming guidance on when a person might reach for it.
    suited_to: str


#: The four bands, written once. Boundaries are half-open and gapless, matching
#: ``OFFER_BANDS`` in the catalogue generator: delta [0.5, 4), theta [4, 8),
#: alpha [8, 13), beta [13, 30).
BAND_NOTES: dict[str, str] = {
    "delta": (
        "Delta starts at half a hertz and ends just below four. In the main phase a beat of "
        "two and a half hertz can sound like a long swell. The audio beat does not establish "
        "that flashing visuals are safe. Follow the separate warnings in the visual preview."
    ),
    "theta": (
        "Theta starts at four hertz and ends just below eight. More programmes in this "
        "catalogue have their main phase in theta than in any other band."
    ),
    "alpha": (
        "Alpha starts at eight hertz and ends just below thirteen. Every programme in this "
        "catalogue opens with a beat in this range. The band describes the audio signal."
    ),
    "beta": (
        "Beta starts at thirteen hertz and ends just below thirty. A beat in this range can "
        "sound like a distinct flutter. The browser preview lists the visual rate separately. "
        "Read its warning before enabling flashing."
    ),
}


#: The eight distinct carriers in the catalogue, each written once.
CARRIER_NOTES: dict[str, CarrierNote] = {
    "174": CarrierNote(
        tradition="Solfeggio",
        account=(
            "The lowest tone of the extended Solfeggio set, described in that tradition as a "
            "foundation or a settling tone."
        ),
        standing=(
            "The Solfeggio set is a twentieth-century construction attributed to a medieval "
            "hymn. The hymn is a real historical object; the frequency assignments are not "
            "found in it and were worked out much later."
        ),
    ),
    "285": CarrierNote(
        tradition="Solfeggio",
        account=(
            "A tone the Solfeggio tradition associates with restoration and with returning "
            "something to its original form."
        ),
        standing=(
            "The Solfeggio set is a twentieth-century construction attributed to a medieval "
            "hymn. The hymn is real; the frequency assignments were worked out much later "
            "and are not found in it."
        ),
    ),
    "396": CarrierNote(
        tradition="Solfeggio",
        account=(
            "The first tone of the classic six, sung as UT, associated in the tradition with "
            "releasing fear."
        ),
        standing=(
            "A twentieth-century assignment to a medieval hymn tone. The hymn is documented; "
            "the hertz value is a later addition and is not a historical measurement."
        ),
    ),
    "432": CarrierNote(
        tradition="Alternative concert pitch",
        account=(
            "An alternative tuning for the A above middle C. Verdi argued for a pitch near "
            "this value in the 1880s, and an Italian decree of the period adopted it."
        ),
        standing=(
            "The historical argument about orchestral pitch is real and documented. The "
            "modern claims that 432 hertz differs from 440 in its effect on a listener are "
            "not established, and we make none."
        ),
    ),
    "440": CarrierNote(
        tradition="Standard concert pitch",
        account=(
            "The A above middle C as standardised internationally, and the reference nearly "
            "every instrument you have heard is tuned to."
        ),
        standing=(
            "This one is simply a standard. It carries no tradition and claims nothing, "
            "which is exactly why it is used where a neutral carrier is wanted."
        ),
    ),
    "528": CarrierNote(
        tradition="Solfeggio",
        account=(
            "Sung as MI in the tradition, and by a distance the most marketed tone in the "
            "whole category."
        ),
        standing=(
            "The claims attached to this frequency are the strongest in the Solfeggio set "
            "and the least supported. It is a pleasant carrier and it is a cultural artefact. "
            "It is not a treatment, and nothing here suggests it is."
        ),
    ),
    "963": CarrierNote(
        tradition="Solfeggio",
        account=(
            "The highest tone of the extended set, associated in the tradition with return "
            "and with completion."
        ),
        standing=(
            "A twentieth-century assignment, like the rest of the set. It is published here "
            "as cultural context, which is what it is."
        ),
    ),
    "136.1": CarrierNote(
        tradition="Cosmic octave",
        account=(
            "Calculated by Hans Cousto in 1978 by taking the length of the Earth's orbital "
            "year as a period and doubling that frequency up through roughly forty-eight "
            "octaves until it lands in hearing range. It is the tone usually tuned to OM."
        ),
        standing=(
            "The arithmetic is checkable and correct — you can redo it with the orbital "
            "period and a calculator. What that arithmetic means for a listener is a "
            "separate question, and it is not established."
        ),
    ),
}


OFFER_COPY: dict[str, OfferCopy] = {
    "deep-sleep-induction": OfferCopy(
        lede=("A listening sequence for an evening wind-down. The beat slows in three steps."),
        signal=(
            "Two and a half hertz is the slowest beat in the catalogue. In the final phase you "
            "may hear the sound swell and fade as the two channels drift in and out of step."
        ),
        phase_plan=(
            "Three phases across forty-five minutes, and the beat falls at every step: ten hertz "
            "for the first ten minutes, six for the next ten, then two and a half for the "
            "remaining twenty-five. It crosses three bands on the way down — alpha, theta, "
            "delta — which no other programme here does, and it has no return phase. The "
            "session simply ends at the bottom."
        ),
        not_claimed=(
            "Induction is part of the programme name. This forty-five-minute session starts in "
            "alpha, moves through theta and ends with twenty-five minutes in delta. It fits at "
            "the end of an evening routine. It is not a treatment for insomnia. Talk to a "
            "clinician about persistent sleep problems."
        ),
        suited_to=(
            "For the last part of an evening routine. The session ends in its slowest phase, "
            "without a faster closing passage."
        ),
    ),
    "instant-calm": OfferCopy(
        lede=(
            "A ten-minute introduction to structured sound. Hear a short sample made with the "
            "settings of the middle phase."
        ),
        signal=(
            "The steady flutter in the main phase is a ten-hertz beat in the alpha band. The "
            "beat starts a little slower and ends a little faster."
        ),
        phase_plan=(
            "Three phases in ten minutes, and the only programme in the catalogue that stays "
            "inside one band from start to finish. Eight hertz for three minutes, ten for five, "
            "ten and a half for the last two — it drifts slightly upward rather than settling "
            "down, which is what makes it usable in the middle of a day."
        ),
        not_claimed=(
            "Instant refers to the short duration and promises no result. The main phase holds "
            "ten hertz for five of the ten minutes. The slight rise in the beat suits a break "
            "in the middle of the day."
        ),
        suited_to=(
            "For a first listen or a short break. The player lets you hear a sample made "
            "separately for this programme before you decide."
        ),
    ),
    "deep-focus-and-flow-state": OfferCopy(
        lede=(
            "An hour-long accompaniment for a work block, with two long passages and a short "
            "interlude."
        ),
        signal=(
            "Fourteen hertz is just inside the beta band, at the slow end. Fast enough to "
            "read as a flutter rather than a swell, slow enough that it does not become the "
            "thing you are paying attention to."
        ),
        phase_plan=(
            "Five phases across an hour, and it is the only programme here with two main blocks "
            "rather than one. Twenty-five minutes at fourteen hertz, a three-minute reset back "
            "down to ten, then a second twenty-five-minute block a hertz faster than the first. "
            "It is the shape of two work periods with a break between them, and the break is "
            "part of the design rather than a gap in it."
        ),
        not_claimed=(
            "The name describes a setting for work. We make no claim that the programme "
            "induces a flow state. Our evidence review found that cognitive outcomes were the "
            "least supported. The hour includes two work blocks separated by a three-minute "
            "break. The plan above gives the beat and carrier for each phase."
        ),
        suited_to=(
            "A work block you have already decided to do. It runs underneath the work rather "
            "than asking to be listened to, which is what the two-block shape is for."
        ),
    ),
    "zen-meditation": OfferCopy(
        lede=(
            "A four-part listening piece for meditation, built around a sustained 136.1 Hz carrier."
        ),
        signal=(
            "Seven hertz sits in the upper theta band, near the alpha boundary. It is slow "
            "enough to settle and quick enough to stay perceptible, which is why it recurs "
            "in meditation-adjacent material across the category."
        ),
        phase_plan=(
            "Four phases across thirty minutes on a single carrier — one of only two programmes "
            "here where the pitch never changes and the beat does all the moving. Ten hertz "
            "settling, then 7.83 for the descent, then seven for a fifteen-minute stillness, "
            "then back to ten to finish. That 7.83 is the Schumann value, the resonance of the "
            "cavity between the Earth and the ionosphere, and it appears in this catalogue "
            "three times as a beat rather than as a carrier."
        ),
        not_claimed=(
            "The name borrows a word from a specific tradition to describe a length and a "
            "shape. It is not instruction in that tradition, it comes from no lineage, and "
            "it is not endorsed by anyone within one."
        ),
        suited_to=(
            "An existing sitting practice that you want a timer and a floor for. Thirty "
            "minutes on one unchanging carrier, with the beat doing all the moving."
        ),
    ),
    "deep-relaxation-and-recovery": OfferCopy(
        lede=(
            "A thirty-minute piece for a quiet break, with a long central passage and a "
            "seven-minute return."
        ),
        signal=(
            "Six hertz is the midpoint of the theta band. The dental studies in our review did "
            "not test recordings by Fluctara and do not establish any effect of this "
            "programme."
        ),
        phase_plan=(
            "Three phases across thirty minutes. Eight minutes at ten hertz, fifteen at six, "
            "then seven back at ten. The middle accounts for exactly half the session."
        ),
        not_claimed=(
            "Recovery describes an intended use. The programme does not measure or promise a "
            "physical change. In this half-hour session the middle fifteen minutes use a theta "
            "beat, with eight minutes of alpha before and seven after."
        ),
        suited_to=(
            "The end of a demanding day, or the gap after something strenuous. The plainest "
            "arch in the catalogue, and the one that asks least of you."
        ),
    ),
    "twenty-minute-power-nap": OfferCopy(
        lede=(
            "A twenty-minute piece for a rest break, with a slower middle and a brighter closing "
            "passage."
        ),
        signal=(
            "Five and a half hertz sits in the lower theta band, below the relaxation "
            "programmes and above the delta sleep session. It is a deliberate middle: slower "
            "than winding down, faster than settling in for the night."
        ),
        phase_plan=(
            "The twenty-minute session begins with five minutes at eight hertz. The beat slows "
            "to five and a half hertz for ten minutes, then rises to twelve for the last five. "
            "This is the only programme in the sleep category that ends faster than it starts."
        ),
        not_claimed=(
            "This is a twenty-minute audio session, not a nap. Whether you sleep is up to "
            "you and your afternoon. The length is chosen on the same reasoning people "
            "usually give for short naps; that reasoning is about sleep, not about this file."
        ),
        suited_to=(
            "An afternoon where you have twenty minutes and somewhere to put your head. Set "
            "your own alarm — the audio ending is not one."
        ),
    ),
    "morning-activation": OfferCopy(
        lede=(
            "A fifteen-minute morning piece with a rising beat and a change of pitch near the end."
        ),
        signal=(
            "The main phase runs at fourteen hertz, the same beat as the first work block of "
            "the hour-long focus session. This programme takes a quarter of the time and "
            "follows a different pattern."
        ),
        phase_plan=(
            "Three phases across fifteen minutes. The beat starts at ten hertz, rises to "
            "fourteen for the eight-minute middle and finishes at sixteen. The rising pattern "
            "is designed for the morning."
        ),
        not_claimed=(
            "Activation describes how the beat changes. The programme is not a stimulant, "
            "cannot replace lost sleep and makes no claim about alertness. Over fifteen "
            "minutes the beat rises in two steps and finishes at its fastest."
        ),
        suited_to=("A morning routine that already exists and has fifteen minutes in it."),
    ),
    "study-and-learning-enhancement": OfferCopy(
        lede=(
            "A listening programme for a study period. The title describes its intended setting."
        ),
        signal=(
            "Twelve hertz sits at the fast edge of alpha, just below the beta boundary. It "
            "is the briskest beat in this catalogue that is still an alpha rate."
        ),
        phase_plan=(
            "Four phases across forty-five minutes, and the shape is not what the name suggests. "
            "It opens at ten and a half, works at twelve for twenty minutes — then drops to "
            "seven and a half hertz for a fifteen-minute phase before coming back to ten. The "
            "long slow stretch after the work block is the largest part of the second half."
        ),
        not_claimed=(
            "The name says enhancement, and the evidence does not support the word. **In our "
            "review, cognitive outcomes were the least supported** — one of the evidence "
            "records on this site covers that question. This forty-five-minute session "
            "includes a twenty-minute main phase near the top of the alpha band. The full "
            "phase plan here shows every rate and duration."
        ),
        suited_to=(
            "Somebody who already studies with audio and wants something structured instead "
            "of a playlist. It is a container for a study block you were going to do "
            "anyway."
        ),
    ),
    "creative-flow-state": OfferCopy(
        lede=("A four-part accompaniment for time spent drawing, writing or making music."),
        signal=(
            "Eight hertz is the lower edge of the alpha band. The beat moves from theta back "
            "into alpha at the start of the main phase."
        ),
        phase_plan=(
            "The forty-minute session has four phases. It starts at ten hertz for eight "
            "minutes, drops to 7.83 for seven minutes, holds eight for twenty minutes and ends "
            "at twelve for five minutes."
        ),
        not_claimed=(
            "We make no claim about creativity and do not measure it in this session. The "
            "title suggests a use. As with the focus programmes, cognitive effects have the "
            "weakest support in our evidence review. The forty-minute session spends twenty "
            "minutes at eight hertz, the lower edge of the alpha band."
        ),
        suited_to=(
            "Open-ended work with no defined finish, which is the shape the alpha-theta "
            "middle was chosen for."
        ),
    ),
    "afternoon-energy-recharge": OfferCopy(
        lede=("A short afternoon listening break with a six-minute central passage."),
        signal=(
            "Eighteen hertz is the fastest beat in the catalogue. The pronounced flutter is "
            "deliberate. For a slower beta beat, the main phase of the morning session runs at "
            "fourteen hertz."
        ),
        phase_plan=(
            "Three phases across twelve minutes: ten hertz, eighteen for the six-minute middle, "
            "then fourteen to finish. It comes down at the end rather than holding its fastest "
            "rate, which is the difference between this and the morning session."
        ),
        not_claimed=(
            "Energy and recharge name the slot in the day this was built for. Neither is a "
            "claim about your body. It is not a substitute for rest, food, or a break away "
            "from a screen."
        ),
        suited_to=(
            "For a mid-afternoon break when you have twelve minutes. This short session has "
            "the fastest beat in the catalogue and a pronounced flutter in the middle."
        ),
    ),
    "528-hz-cellular-healing": OfferCopy(
        lede=(
            "A listening study in the modern Solfeggio tradition. “Healing” is part of the title. "
            "A cellular effect from this audio has not been established."
        ),
        signal=(
            "The main phase has a seven-hertz beat, just like the main phase of the Zen "
            "programme. This session has three phases and a constant carrier of 528 hertz. The "
            "Zen programme has four phases and a different carrier."
        ),
        phase_plan=(
            "Three phases across thirty-five minutes on a single carrier. This is one of two "
            "programmes whose carrier never changes. Five minutes at ten hertz, twenty-five at "
            "seven and five more at ten. The middle phase is among the longest in the "
            "catalogue."
        ),
        not_claimed=(
            "The title pairs a frequency with the word “Healing”. **No cellular effect has "
            "been established and none is claimed.** 528 hertz is a pitch with a "
            "twentieth-century story attached to it. This is not a medical device and it does "
            "not diagnose, treat, cure or prevent any condition. The thirty-five-minute "
            "session includes twenty-five minutes of theta on a tone many people simply like "
            "the sound of."
        ),
        suited_to=(
            "For someone who enjoys this tone and wants a thirty-five-minute session with a "
            "theta main phase. The reason to choose it is the sound. The story attached to the "
            "number is not part of the offer."
        ),
    ),
    "theta-gateway-deep-meditation": OfferCopy(
        lede=(
            "A five-stage listening piece for a longer meditation. “Gateway” names the transition "
            "into its central passage."
        ),
        signal=(
            "Four and a half hertz is near the floor of theta, one step above the delta "
            "boundary. Slow enough that it stops feeling like a rhythm and starts feeling "
            "like the sound moving."
        ),
        phase_plan=(
            "Five phases across forty-five minutes, and it takes fifteen of them to arrive. Ten "
            "hertz, then six and a half, then twenty minutes at four and a half, then seven, "
            "then ten to land. Two phases down and two phases back, which is what the advanced "
            "marking is really about — it is a long way in and a long way out."
        ),
        not_claimed=(
            "Gateway is a word from the wider tradition of this material, used here to "
            "describe a shape. It is not a door, there is nothing on the other side of it "
            "that we are offering, and nothing here is an altered-state technique."
        ),
        suited_to=(
            "An established practice and a free afternoon. It is a long way in and a long "
            "way out, which is what the advanced marking means and what it is for."
        ),
    ),
    "pre-performance-peak-state": OfferCopy(
        lede=("A twenty-minute listening piece for the period before a rehearsal or performance."),
        signal=(
            "The main phase uses a beat of eight and a half hertz, half a hertz above the "
            "lower edge of alpha. It is the slowest beat in this programme."
        ),
        phase_plan=(
            "The twenty-minute session has three phases. Five minutes at ten hertz lead into "
            "eight minutes at eight and a half. The last seven minutes use a faster beat of "
            "fourteen hertz."
        ),
        not_claimed=(
            "We make no claim about performance. We have not tested the programme with "
            "athletes, in competition or against any measure of performance. The name "
            "describes when someone might use it."
        ),
        suited_to=("The waiting time before something you have already trained for."),
    ),
    "natural-pain-relief": OfferCopy(
        lede=(
            "A three-phase listening piece on the theme of comfort. Pain relief from this "
            "recording has not been established."
        ),
        signal=(
            "Four hertz is the lower edge of the theta band. Delta lies just below that "
            "boundary. In the main phase the four-hertz beat is paired with a low carrier of "
            "174 hertz."
        ),
        phase_plan=(
            "Three phases across twenty-five minutes. Five minutes at ten hertz, fifteen at "
            "four, then five back at ten. Two equal stretches frame the long middle phase with "
            "its steady beat."
        ),
        not_claimed=(
            "**This is not a treatment for pain and not a medical device.** It does not "
            "diagnose, treat, cure or prevent any condition and cannot replace a consultation "
            "about pain. The dental trials in our review did not test this programme. Their "
            "results do not establish pain relief from this recording. The programme keeps its "
            "original name. The twenty-five-minute session includes fifteen minutes with a low "
            "carrier and a beat at the lower edge of theta."
        ),
        suited_to=(
            "For someone already under care who wants twenty-five quiet minutes to themselves. "
            "The low carrier gives the middle phase its dark tone."
        ),
    ),
    "sacred-connection": OfferCopy(
        lede=(
            "A five-part contemplative composition. Its spiritual imagery gives each stage a place "
            "in the story."
        ),
        signal=(
            "The main beat is four hertz, at the lower edge of theta. The programme on the "
            "theme of comfort uses the same beat. Here the main carrier is nearly six times as "
            "high."
        ),
        phase_plan=(
            "Five phases across forty-five minutes, and the carrier travels further than in any "
            "other programme — from 396 up through 528 to 963 at the centre, then down through "
            "432 to 256 to finish. The beat descends from ten to four and returns. It is the "
            "widest pitch journey in the catalogue by a distance."
        ),
        not_claimed=(
            "This one is offered as what it is: a piece of contemporary spiritual practice, "
            "built on a tone from a twentieth-century tradition. It is not a claim about the "
            "world, it comes from no lineage and speaks for none, and it belongs to no faith "
            "that has endorsed it. If the frame is not yours, this is simply a long, high, "
            "slow session and there is no hidden argument in it."
        ),
        suited_to=(
            "A practice that already has a place for something like this. It is the widest "
            "pitch journey in the catalogue, which is a reason to choose it even if the frame "
            "is not yours."
        ),
    ),
}


__all__ = [
    "BAND_NOTES",
    "CARRIER_NOTES",
    "CARRIER_PRINCIPLE",
    "OFFER_COPY",
    "OFFER_STATE_NOTICE",
    "OFFER_STATE_NOTICES",
    "ON_SALE_STATE_NOTICE",
    "PHASE_SHAPE_PRINCIPLE",
    "CarrierNote",
    "OfferCopy",
]
