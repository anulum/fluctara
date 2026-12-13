# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Localised typed request vocabulary
"""Finite phrase catalogues for the V2 typed request interpreter."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

Language = Literal["en", "sk", "de", "fr", "es"]


class NLIntent(StrEnum):
    """Language-independent interpretation returned to clients."""

    START_SESSION = "start_session"
    STOP_SESSION = "stop_session"
    GET_RECOMMENDATION = "get_recommendation"
    SHOW_PROGRESS = "show_progress"
    ADJUST_INTENSITY = "adjust_intensity"
    HELP = "help"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Catalogue:
    """Keep each locale's keywords, goal labels, replies and completions together.

    The first synonym for each goal is its display label.
    """

    intents: dict[NLIntent, tuple[str, ...]]
    goals: dict[str, tuple[str, ...]]
    replies: dict[NLIntent, str]
    suggestions: tuple[str, ...]


CATALOGUES: dict[Language, Catalogue] = {
    "en": Catalogue(
        intents={
            NLIntent.START_SESSION: ("start", "begin", "launch", "initiate"),
            NLIntent.STOP_SESSION: ("stop", "end", "finish", "quit", "cancel"),
            NLIntent.GET_RECOMMENDATION: ("recommend", "suggest", "what should"),
            NLIntent.SHOW_PROGRESS: ("progress", "history", "stats", "report"),
            NLIntent.ADJUST_INTENSITY: ("louder", "quieter", "increase", "decrease", "adjust"),
            NLIntent.HELP: ("help", "how", "guide", "explain"),
        },
        goals={
            "relaxation": ("relaxation", "relax", "calm", "unwind", "stress", "stressed"),
            "focus": ("focus", "concentrate", "work", "study"),
            "sleep": ("sleep", "rest", "bedtime", "tired"),
            "meditation": ("meditation", "meditate", "mindful", "present"),
            "energy": ("energy", "energise", "energize", "boost", "wake"),
            "creativity": ("creativity", "create", "creative", "inspiration", "flow"),
        },
        replies={
            NLIntent.START_SESSION: "Request to start a session",
            NLIntent.STOP_SESSION: "Request to stop the session.",
            NLIntent.GET_RECOMMENDATION: "Request for a protocol recommendation",
            NLIntent.SHOW_PROGRESS: "Request to open recent progress.",
            NLIntent.ADJUST_INTENSITY: "Request to adjust intensity.",
            NLIntent.HELP: "Try asking for a session, a suggestion or your progress.",
            NLIntent.UNKNOWN: "No match. Try asking for help.",
        },
        suggestions=(
            "Start a relaxation session",
            "Start a focus session",
            "Start a meditation session",
            "Show my progress",
            "Recommend a protocol for sleep",
            "Increase intensity",
            "Stop the current session",
            "How do I begin?",
        ),
    ),
    "sk": Catalogue(
        intents={
            NLIntent.START_SESSION: ("spusti", "začni", "začať", "spustiť", "štart"),
            NLIntent.STOP_SESSION: ("zastav", "ukonči", "skonči", "zruš", "stop"),
            NLIntent.GET_RECOMMENDATION: ("odporuč", "navrhni", "poraď"),
            NLIntent.SHOW_PROGRESS: ("pokrok", "história", "históriu", "štatistiky"),
            NLIntent.ADJUST_INTENSITY: ("zvýš", "zníž", "uprav", "hlasnejšie", "tichšie"),
            NLIntent.HELP: ("pomoc", "pomôž", "ako", "vysvetli"),
        },
        goals={
            "relaxation": ("relaxácia", "relaxáciu", "relax", "oddych", "pokoj", "stres"),
            "focus": (
                "sústredenie",
                "sústrediť",
                "sústredenia",
                "koncentrácia",
                "práca",
                "štúdium",
            ),
            "sleep": ("spánok", "spať", "zaspávanie", "odpočinok"),
            "meditation": ("meditácia", "meditáciu", "meditovať", "všímavosť"),
            "energy": ("energia", "energiu", "povzbudenie", "prebudenie"),
            "creativity": ("tvorivosť", "kreativita", "kreativitu", "inšpirácia"),
        },
        replies={
            NLIntent.START_SESSION: "Žiadosť o spustenie relácie",
            NLIntent.STOP_SESSION: "Žiadosť o zastavenie relácie.",
            NLIntent.GET_RECOMMENDATION: "Žiadosť o odporúčanie protokolu",
            NLIntent.SHOW_PROGRESS: "Žiadosť o zobrazenie pokroku.",
            NLIntent.ADJUST_INTENSITY: "Žiadosť o úpravu intenzity.",
            NLIntent.HELP: "Skús požiadať o reláciu, odporúčanie alebo zobrazenie pokroku.",
            NLIntent.UNKNOWN: "Nerozumiem požiadavke. Skús napísať „pomoc“.",
        },
        suggestions=(
            "Spusti relaxáciu",
            "Spusti sústredenie",
            "Spusti meditáciu",
            "Ukáž môj pokrok",
            "Odporuč protokol na spánok",
            "Zvýš intenzitu",
            "Zastav reláciu",
            "Ako začať?",
        ),
    ),
    "de": Catalogue(
        intents={
            NLIntent.START_SESSION: ("starte", "starten", "beginne", "beginnen", "start"),
            NLIntent.STOP_SESSION: ("stoppe", "stopp", "beende", "abbrechen", "stop"),
            NLIntent.GET_RECOMMENDATION: ("empfehle", "empfiehl", "empfehlen", "vorschlagen"),
            NLIntent.SHOW_PROGRESS: ("fortschritt", "verlauf", "statistik", "bericht"),
            NLIntent.ADJUST_INTENSITY: ("lauter", "leiser", "erhöhe", "verringere", "ändere"),
            NLIntent.HELP: ("hilfe", "hilf", "wie", "erkläre"),
        },
        goals={
            "relaxation": ("Entspannung", "entspannen", "ruhe", "stress"),
            "focus": ("Fokus", "konzentration", "konzentrieren", "lernen"),
            "sleep": ("Schlaf", "schlafen", "einschlafen", "müde"),
            "meditation": ("Meditation", "meditieren", "achtsamkeit"),
            "energy": ("Energie", "aufwachen", "wach"),
            "creativity": ("Kreativität", "kreativ", "inspiration"),
        },
        replies={
            NLIntent.START_SESSION: "Anfrage zum Start einer Sitzung",
            NLIntent.STOP_SESSION: "Anfrage zum Beenden der Sitzung.",
            NLIntent.GET_RECOMMENDATION: "Anfrage nach einer Protokollempfehlung",
            NLIntent.SHOW_PROGRESS: "Anfrage zum Anzeigen des Fortschritts.",
            NLIntent.ADJUST_INTENSITY: "Anfrage zur Änderung der Intensität.",
            NLIntent.HELP: "Frage nach einer Sitzung, einer Empfehlung oder deinem Fortschritt.",
            NLIntent.UNKNOWN: "Keine Übereinstimmung. Versuche es mit „Hilfe“.",
        },
        suggestions=(
            "Starte eine Sitzung zur Entspannung",
            "Starte eine Sitzung für Konzentration",
            "Starte eine Meditation",
            "Zeige meinen Fortschritt",
            "Empfiehl ein Protokoll für Schlaf",
            "Erhöhe die Intensität",
            "Beende die Sitzung",
            "Wie beginne ich?",
        ),
    ),
    "fr": Catalogue(
        intents={
            NLIntent.START_SESSION: ("commence", "démarrer", "démarre", "lance", "commencer"),
            NLIntent.STOP_SESSION: ("arrête", "terminer", "termine", "annule", "stop"),
            NLIntent.GET_RECOMMENDATION: ("recommande", "suggère", "conseille"),
            NLIntent.SHOW_PROGRESS: ("progrès", "progression", "historique", "statistiques"),
            NLIntent.ADJUST_INTENSITY: ("augmente", "diminue", "ajuste", "baisse"),
            NLIntent.HELP: ("aide", "comment", "explique"),
        },
        goals={
            "relaxation": ("relaxation", "détente", "détendre", "calme", "stress"),
            "focus": ("concentration", "concentrer", "travail", "étude"),
            "sleep": ("sommeil", "dormir", "repos", "fatigue"),
            "meditation": ("méditation", "méditer", "conscience"),
            "energy": ("énergie", "réveil", "réveiller"),
            "creativity": ("créativité", "inspiration", "créer"),
        },
        replies={
            NLIntent.START_SESSION: "Demande de lancement d’une séance",
            NLIntent.STOP_SESSION: "Demande d’arrêt de la séance.",
            NLIntent.GET_RECOMMENDATION: "Demande de recommandation de protocole",
            NLIntent.SHOW_PROGRESS: "Demande d’affichage des progrès.",
            NLIntent.ADJUST_INTENSITY: "Demande de réglage de l’intensité.",
            NLIntent.HELP: "Demandez une séance, une recommandation ou vos progrès.",
            NLIntent.UNKNOWN: "Aucune correspondance. Essayez « aide ».",
        },
        suggestions=(
            "Lance une séance de relaxation",
            "Lance une séance de concentration",
            "Lance une méditation",
            "Affiche mes progrès",
            "Recommande un protocole pour le sommeil",
            "Augmente l’intensité",
            "Arrête la séance",
            "Comment commencer ?",
        ),
    ),
    "es": Catalogue(
        intents={
            NLIntent.START_SESSION: ("inicia", "empieza", "comenzar", "comienza", "iniciar"),
            NLIntent.STOP_SESSION: ("detén", "termina", "cancela", "detener"),
            NLIntent.GET_RECOMMENDATION: ("recomienda", "sugiere", "aconseja"),
            NLIntent.SHOW_PROGRESS: ("progreso", "historial", "estadísticas", "informe"),
            NLIntent.ADJUST_INTENSITY: ("sube", "baja", "aumenta", "ajusta", "reduce"),
            NLIntent.HELP: ("ayuda", "cómo", "explica"),
        },
        goals={
            "relaxation": ("relajación", "relajar", "calma", "estrés"),
            "focus": ("concentración", "concentrarme", "enfoque", "estudiar"),
            "sleep": ("sueño", "dormir", "descanso", "descansar"),
            "meditation": ("meditación", "meditar", "atención"),
            "energy": ("energía", "despertar", "impulso"),
            "creativity": ("creatividad", "crear", "inspiración"),
        },
        replies={
            NLIntent.START_SESSION: "Solicitud de inicio de sesión",
            NLIntent.STOP_SESSION: "Solicitud de fin de sesión.",
            NLIntent.GET_RECOMMENDATION: "Solicitud de recomendación de protocolo",
            NLIntent.SHOW_PROGRESS: "Solicitud de consulta del progreso.",
            NLIntent.ADJUST_INTENSITY: "Solicitud de ajuste de la intensidad.",
            NLIntent.HELP: "Pide una sesión, una recomendación o tu progreso.",
            NLIntent.UNKNOWN: "Sin coincidencias. Prueba con «ayuda».",
        },
        suggestions=(
            "Inicia una sesión de relajación",
            "Inicia una sesión de concentración",
            "Inicia una meditación",
            "Muestra mi progreso",
            "Recomienda un protocolo para dormir",
            "Aumenta la intensidad",
            "Detén la sesión",
            "¿Cómo comenzar?",
        ),
    ),
}
