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
    "The beat and carrier in the heading are the main phase — the part of the session it "
    "was built around. They are not what plays for the whole length. Every programme here "
    "opens in the alpha band, wherever it is going afterwards, and most come back up before "
    "they finish. The full phase plan is on this page, and it is the honest picture of what "
    "you would actually hear."
)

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
        "Delta is the slowest band we publish, below four hertz. A beat this slow is felt "
        "as a long swell rather than heard as a pulse, and it sits below the three-hertz "
        "floor of the photosensitivity risk band, so no delta programme raises the "
        "flashing question at all."
    ),
    "theta": (
        "Theta runs from four to eight hertz. It is the band most of this catalogue sits "
        "in, and the one with the strongest published literature behind it — the reviewed "
        "trials on procedural anxiety cluster here."
    ),
    "alpha": (
        "Alpha runs from eight to thirteen hertz. It is the most-studied band in the "
        "consumer category and the one people usually mean when they say brainwave audio, "
        "which also makes it the band with the most overstated marketing around it."
    ),
    "beta": (
        "Beta runs from thirteen to thirty hertz. The beat is fast enough to be heard as a "
        "distinct flutter rather than a swell, and every beta programme sits inside the "
        "three-to-sixty-hertz band that matters for photosensitivity — which is why the "
        "visual layer, if you add one, never flashes at the beat."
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
        lede=(
            "The only session here that reaches the delta band, and the only one that never brings "
            "you back up. It opens in alpha like everything else in the catalogue and then keeps "
            "descending."
        ),
        signal=(
            "Two and a half hertz is the slowest beat we publish. At this rate you stop "
            "hearing a pulse and start feeling a swell — the two channels drift in and out "
            "of step slowly enough that the ear reads it as the sound breathing rather than "
            "as a rhythm to track."
        ),
        phase_plan=(
            "Three phases across forty-five minutes, and the beat falls at every step: ten hertz "
            "for the first ten minutes, six for the next ten, then two and a half for the "
            "remaining twenty-five. It crosses three bands on the way down — alpha, theta, "
            "delta — which no other programme here does, and it has no return phase. The "
            "session simply ends at the bottom."
        ),
        not_claimed=(
            "The name says induction, and it is the name this programme has always had. "
            "What it is, is a forty-five minute structured audio session built to the "
            "parameters above: it opens in alpha, descends through theta, and spends its "
            "long middle in delta, which is the shape it was designed around. It belongs at "
            "the end of a wind-down you already have. It is not a treatment for insomnia — "
            "sleep that stays broken is a matter for a clinician, and audio is not one."
        ),
        suited_to=(
            "People who already have a wind-down and want something to occupy the last part "
            "of it. Long enough that you are not meant to hear the end."
        ),
    ),
    "instant-calm": OfferCopy(
        lede=(
            "The shortest session here, and the one to start with if you have not tried "
            "structured audio before. Ten minutes, ten hertz, nothing complicated."
        ),
        signal=(
            "Ten hertz sits in the middle of the alpha band — the most-studied rate in the "
            "category, and the one most consumer products build around. It is a distinct, "
            "steady flutter that most people notice within the first minute."
        ),
        phase_plan=(
            "Three phases in ten minutes, and the only programme in the catalogue that stays "
            "inside one band from start to finish. Eight hertz for three minutes, ten for five, "
            "ten and a half for the last two — it drifts slightly upward rather than settling "
            "down, which is what makes it usable in the middle of a day."
        ),
        not_claimed=(
            "Instant refers to the length, not to a result. Ten minutes at ten hertz — the "
            "most-studied rate in the category — drifting slightly upward rather than "
            "settling down, which is what makes it usable in the middle of a day."
        ),
        suited_to=(
            "A first try, or a break in the middle of something. It is also the excerpt the "
            "preview player uses, so you can hear this one before deciding anything."
        ),
    ),
    "deep-focus-and-flow-state": OfferCopy(
        lede=(
            "The longest session in the catalogue and the one with the most phases. Built to "
            "run underneath an hour of work rather than to be listened to."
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
            "Flow state is a term from psychology with a specific meaning, and this "
            "programme does not produce it. Our own evidence record says cognitive outcomes "
            "are the least supported domain in the published literature; that record is "
            "published on this site, and it applies to this programme exactly as it applies "
            "to everyone else's. What you get is a structured session of a known length and "
            "shape, and a full account of what it is made of."
        ),
        suited_to=(
            "A work block you have already decided to do. It runs underneath the work rather "
            "than asking to be listened to, which is what the two-block shape is for."
        ),
    ),
    "zen-meditation": OfferCopy(
        lede=(
            "The one programme in the catalogue built on a carrier that comes from "
            "astronomy rather than from a musical tradition."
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
            "A half-hour theta session with no ambition to be anything else. The plainest "
            "programme in the catalogue, deliberately."
        ),
        signal=(
            "Six hertz is the middle of the theta band, and theta is where the published "
            "trials on procedural anxiety cluster. That does not make this programme those "
            "trials — none of them tested audio generated by Fluctara — but of the rates we "
            "publish, this is the one with the strongest literature behind it."
        ),
        phase_plan=(
            "Three phases across thirty minutes: eight minutes of unwinding at ten hertz, fifteen "
            "at six, then seven minutes back at ten. Symmetrical, and half the session is the "
            "middle — the plainest arch in the catalogue."
        ),
        not_claimed=(
            "Recovery here names a use, not a physiological process. Nothing is being "
            "repaired, restored, or measured. What it is, is half an hour of theta in the "
            "plainest arch in the catalogue — eight minutes down, fifteen at the bottom, "
            "seven back up."
        ),
        suited_to=(
            "The end of a demanding day, or the gap after something strenuous. The plainest "
            "arch in the catalogue, and the one that asks least of you."
        ),
    ),
    "twenty-minute-power-nap": OfferCopy(
        lede=(
            "Twenty minutes, and the length is the design. Short enough that you are not "
            "meant to reach the part of sleep that makes waking unpleasant."
        ),
        signal=(
            "Five and a half hertz sits in the lower theta band, below the relaxation "
            "programmes and above the delta sleep session. It is a deliberate middle: slower "
            "than winding down, faster than settling in for the night."
        ),
        phase_plan=(
            "Three phases across twenty minutes, and it is the only sleep-category programme that "
            "comes back up. Eight hertz to drop, five and a half for the ten-minute middle, "
            "then twelve hertz for the last five — faster than it started. The session is built "
            "to return you, not to leave you at the bottom."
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
            "Fifteen minutes at the slow end of beta, built to be the first thing rather "
            "than a break in the middle of something."
        ),
        signal=(
            "Fourteen hertz is the same beat as the hour-long focus session, in a quarter of "
            "the time and with a very different shape. The rate is where the two programmes "
            "agree; almost nothing else about them does."
        ),
        phase_plan=(
            "Three phases across fifteen minutes, rising the whole way: ten hertz, then fourteen "
            "for the eight-minute middle, then sixteen to finish. It ends at its fastest, which "
            "is the exact reverse of the sleep programmes and the reason it is where it is in "
            "the day."
        ),
        not_claimed=(
            "Activation describes the shape of the phase plan — quiet to active — and "
            "nothing about you. It is not a stimulant, it does not replace sleep you did not "
            "get, and it makes no claim about alertness. What it is, is fifteen minutes that "
            "rise the whole way and end at their fastest, which is the reverse of every "
            "sleep programme here."
        ),
        suited_to=("A morning routine that already exists and has fifteen minutes in it."),
    ),
    "study-and-learning-enhancement": OfferCopy(
        lede=(
            "Forty-five minutes at the top of the alpha band, sized to a long study block "
            "rather than to a task."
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
            "The name says enhancement, and the evidence does not support the word. "
            "**Cognition is the least supported domain in the published literature** — the "
            "reviews say so themselves, and one of the two evidence records we publish is "
            "about exactly that. What this is instead is a forty-five minute session at the "
            "top of the alpha band, with its whole phase plan on this page: a known shape, "
            "for a known length, and the reasoning behind every number in it."
        ),
        suited_to=(
            "Somebody who already studies with audio and wants something structured instead "
            "of a playlist. It is a container for a study block you were going to do "
            "anyway."
        ),
    ),
    "creative-flow-state": OfferCopy(
        lede=(
            "Forty minutes at the slow edge of alpha, right against the theta boundary — the "
            "most ambiguous rate in the catalogue, chosen on purpose."
        ),
        signal=(
            "Eight hertz is the floor of the alpha band. One step slower and it would be "
            "theta and this would be a meditation programme. Sitting exactly on the boundary "
            "is the whole idea of it."
        ),
        phase_plan=(
            "Four phases across forty minutes, and it spends its middle sitting on the alpha-theta "
            "boundary rather than crossing it decisively: ten hertz, then 7.83, then eight for "
            "the twenty-minute main block, then twelve to finish. The whole session moves "
            "through a range of about four hertz, which is narrow — the ambiguity is the point, "
            "not the distance travelled."
        ),
        not_claimed=(
            "Creativity is not something we claim to affect, and not something anyone has "
            "shown how to measure. The name describes the use somebody might put it to. Same "
            "caution as the focus programmes: cognitive claims are the weakest ground in this "
            "category. What is on offer is forty minutes sitting on the alpha-theta boundary, "
            "which is the most unusual shape in the catalogue and a deliberate one."
        ),
        suited_to=(
            "Open-ended work with no defined finish, which is the shape the alpha-theta "
            "middle was chosen for."
        ),
    ),
    "afternoon-energy-recharge": OfferCopy(
        lede=(
            "Twelve minutes and the fastest beat in the catalogue. The shortest of the three "
            "beta programmes, and the sharpest."
        ),
        signal=(
            "Eighteen hertz is the quickest beat we publish. It is unmistakably a flutter "
            "rather than a swell — pronounced, and meant to be. The morning session at "
            "fourteen hertz is the softer of the two beta rates, if that is what you are "
            "after."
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
            "The mid-afternoon dip, if you have twelve minutes. The shortest session in the "
            "catalogue and the sharpest, for the point in the day that usually needs it."
        ),
    ),
    "528-hz-cellular-healing": OfferCopy(
        lede=(
            "Thirty-five minutes of theta on the most marketed carrier in the entire "
            "category — and the one that needs the most said about it."
        ),
        signal=(
            "Seven hertz in the upper theta band, the same rate as the meditation session. "
            "What differs is the carrier and the length, not the structure of the beat."
        ),
        phase_plan=(
            "Three phases across thirty-five minutes on a single unchanging carrier — one of two "
            "programmes here where the pitch never moves. Ten hertz for five minutes, seven for "
            "twenty-five, then ten again. The middle is the longest single phase in the whole "
            "catalogue."
        ),
        not_claimed=(
            "The name puts a frequency and the word healing in the same phrase, and it is "
            "the name this programme has always carried. So, plainly: **there is no cellular "
            "effect and none is claimed.** 528 hertz is a pitch with a twentieth-century "
            "story attached to it. This is not a medical device and it does not diagnose, "
            "treat, cure or prevent anything. What it is, is thirty-five minutes of theta on "
            "a tone a great many people simply like the sound of."
        ),
        suited_to=(
            "Somebody who likes the tone and wants a half-hour theta session built on it. "
            "The sound is the reason to choose this one; the story attached to the number is "
            "not part of what is being sold."
        ),
    ),
    "theta-gateway-deep-meditation": OfferCopy(
        lede=(
            "Forty-five minutes, five phases, and the slowest theta rate in the catalogue. "
            "Marked advanced because the length and the depth both ask something of you."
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
        lede=(
            "Twenty minutes at the alpha floor, built for the hour before something rather "
            "than for the thing itself."
        ),
        signal=(
            "Eight and a half hertz sits just inside alpha, a half step above its boundary. "
            "It is the settling end of the band rather than the alert end — which is the "
            "opposite of what the name might lead you to expect, and is deliberate."
        ),
        phase_plan=(
            "Three phases across twenty minutes, and it deliberately ends faster than its middle: "
            "ten hertz to centre, eight and a half for the eight-minute main phase, then "
            "fourteen for the last seven. The quiet part is in the middle. The session is built "
            "to leave you active, not settled."
        ),
        not_claimed=(
            "There is no performance effect here and none is claimed. Nothing about this has "
            "been tested with athletes, in competition, or against any measure of "
            "performance. The name describes when somebody might use it."
        ),
        suited_to=("The waiting time before something you have already trained for."),
    ),
    "natural-pain-relief": OfferCopy(
        lede=(
            "Twenty-five minutes of low theta on the lowest carrier in the catalogue. The "
            "programme whose name we take the most seriously."
        ),
        signal=(
            "Four hertz is exactly on the theta floor — one step slower and it would be "
            "delta. Paired with a 174 hertz carrier it is the lowest-sitting programme here "
            "in both senses, which makes it physically the darkest-sounding of the fifteen."
        ),
        phase_plan=(
            "Three phases across twenty-five minutes, symmetrical around a long middle: ten hertz "
            "for five minutes, four hertz for fifteen, then ten again. The middle holds one "
            "rate without variation for longer than any other three-phase plan here."
        ),
        not_claimed=(
            "**This is not a treatment for pain and not a medical device.** It does not "
            "diagnose, treat, cure or prevent any condition, and it is not an alternative to "
            "seeing somebody about pain you are in. The published literature we have read and "
            "published records for is about anxiety in procedural settings; we will not "
            "stretch it to cover this. The name is the name this programme has always had. "
            "What it is, is twenty-five minutes of low theta on the lowest carrier in the "
            "catalogue, which makes it the darkest-sounding and stillest session of the "
            "fifteen."
        ),
        suited_to=(
            "Somebody already under care who wants a quiet twenty-five minutes to "
            "themselves. It is the darkest-sounding session in the catalogue and the "
            "stillest, which is the whole of what it offers."
        ),
    ),
    "sacred-connection": OfferCopy(
        lede=(
            "Forty-five minutes, five phases, and the highest carrier in the catalogue. The "
            "most openly traditional programme of the fifteen."
        ),
        signal=(
            "Four hertz at the theta floor, the same rate as the pain-management session but "
            "carried nearly six times higher. The carrier is what makes these two feel "
            "nothing like each other despite sharing a beat."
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
