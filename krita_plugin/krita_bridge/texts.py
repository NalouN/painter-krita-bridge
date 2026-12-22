"""Textes de l'interface : anglais par défaut, français si Windows est en français (module pur).

Le code écrit ``tr("English text")`` ; la traduction française se trouve dans ``FRENCH``. Un texte absent
s'affiche en anglais. ``KRITA_BRIDGE_LANG=en`` ou ``fr`` force la langue. Les logs restent en anglais.
"""
import ctypes
import os

LANG_FRENCH = 0x0C  # identifiant de langue principal de Windows


def _is_french():
    forced = os.environ.get("KRITA_BRIDGE_LANG", "").lower()
    if forced:
        return forced.startswith("fr")
    try:
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == LANG_FRENCH
    except (AttributeError, OSError):
        return False


FRENCH = {
    "Sending to Painter...":
        "Envoi vers Painter...",
    "Painter did not answer.":
        "Painter n'a pas répondu.",
    "Nothing to send: every layer except the reference layers is empty.":
        "Rien à envoyer : tous les calques hors références sont vides.",
    "This document was not opened from Substance Painter (session.json not found).":
        "Ce document n'a pas été ouvert depuis Substance Painter (session.json introuvable).",
    "Send to Substance Painter":
        "Envoyer vers Substance Painter",
    "Send to Painter":
        "Envoyer vers Painter",
    "Send automatically with Ctrl+S":
        "Envoi auto avec Ctrl+S",
    "Live (experimental)":
        "Live (expérimental)",
    "Updates Painter after each stroke, at a reduced size.\n"
    "The UV guide is hidden meanwhile. Untick to send at full resolution.":
        "Met Painter à jour après chaque trait, en taille réduite.\n"
        "Le guide UV est masqué pendant ce temps. Décoche pour envoyer en pleine résolution.",
    "Size of the live preview: smaller is faster.":
        "Taille de l'aperçu live : plus petit = plus rapide.",
    "Live: sent in {} ms":
        "Live : envoyé en {} ms",
    "Live stopped":
        "Live arrêté",
    "Show the UV guide":
        "Afficher le guide UV",
    "Show the mesh":
        "Afficher le maillage",
    "Show the alignment check":
        "Afficher le contrôle d'alignement",
    "This document does not come from Painter. To start, click a Paint Over button in Painter.":
        "Ce document ne vient pas de Painter. Pour commencer, clique sur un bouton Paint Over dans Painter.",
    "Ready":
        "Prêt",
    "No session":
        "Pas de session",
    "Sent at {}":
        "Envoyé à {}",
    "Failed at {}":
        "Échec à {}",
    "Paint on any layer: everything is sent except the reference layers.":
        "Peins sur n'importe quel calque : tout est envoyé sauf les calques de référence.",
    "Unknown error in Painter.":
        "Erreur inconnue côté Painter.",
    " Filter layers were skipped (not compatible with blending modes in the 3D view).":
        " Calques de filtre ignorés (incompatibles avec les modes de fusion en vue 3D).",
    "Unexpected pixel data ({} bytes).":
        "Données de pixels inattendues ({} octets).",
    "No visible layer to send: paint on a layer other than the reference layers ({}).":
        "Aucun calque visible à envoyer : peins sur un calque autre que les calques de référence ({}).",
    "The document must stay in 8-bit RGBA (currently: {} {}).":
        "Le document doit rester en RGBA 8 bits (actuel : {} {}).",
    "3D view":
        "Vue 3D",
    "Could not write {}":
        "Impossible d'écrire {}",
    "Could not reach Painter on port {}. Is Painter open with the plugin enabled?":
        "Impossible de joindre Painter sur le port {}. Painter est-il ouvert avec le plugin ?",
    "Could not reach Painter on port {} ({}). Is Painter open with the plugin enabled?":
        "Impossible de joindre Painter sur le port {} ({}). Painter est-il ouvert avec le plugin ?",
}

_FRENCH_UI = _is_french()


def tr(text):
    return FRENCH.get(text, text) if _FRENCH_UI else text
