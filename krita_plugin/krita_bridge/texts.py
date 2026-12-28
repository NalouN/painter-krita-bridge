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
    "Live":
        "Live",
    "Updates Painter after each stroke, at a reduced size.\n"
    "In UV, the guide is hidden meanwhile. Click again to send at full resolution.":
        "Met Painter à jour après chaque trait, en taille réduite.\n"
        "En UV, le guide est masqué pendant ce temps. Reclique pour envoyer en pleine résolution.",
    "Size of the live preview: smaller is faster.":
        "Taille de l'aperçu live : plus petit = plus rapide.",
    "Save automatically when closing":
        "Sauvegarder automatiquement en quittant",
    "With Live, closing Krita or the document saves it without asking.\n"
    "Unticked, Krita asks. Painter receives the full resolution either way.":
        "Avec Live, fermer Krita ou le document l'enregistre sans poser de question.\n"
        "Décochée, Krita demande. Painter reçoit la pleine résolution dans les deux cas.",
    "Live: sent in {} ms":
        "Live : envoyé en {} ms",
    "Live stopped":
        "Live arrêté",
    "Krita could not save the document. Save it under another name to keep your layers.":
        "Krita n'a pas pu enregistrer le document. Enregistre-le sous un autre nom pour garder tes calques.",
    "The .ora format cannot keep these layers or masks: {}. They would be missing or merged when you reopen "
    "the document.\n\nSave it as .kra to keep everything? Ctrl+S will still send your paint to Painter.":
        "Le format .ora ne peut pas garder ces calques ou masques : {}. Ils auraient disparu ou seraient fusionnés à "
        "la réouverture.\n\nEnregistrer en .kra pour tout garder ? Ctrl+S enverra toujours ta peinture à Painter.",
    "This plugin needs Krita 5 (PyQt5). It does not work with Krita 6 yet.":
        "Ce plugin a besoin de Krita 5 (PyQt5). Il ne marche pas encore avec Krita 6.",
    "Painter only has a preview of your painting, but the Krita document is saved. To send it later, "
    "click the same Paint Over button in Painter, reopen the document and press Ctrl+S.":
        "Painter n'a qu'un aperçu de ta peinture, mais le document Krita est enregistré. Pour l'envoyer plus tard, "
        "clique sur le même bouton Paint Over dans Painter, rouvre le document et fais Ctrl+S.",
    "Painter only has a preview of your painting. Save the document when Krita asks: you can send it later "
    "by clicking the same Paint Over button in Painter and reopening it.":
        "Painter n'a qu'un aperçu de ta peinture. Enregistre le document quand Krita le demande : tu pourras l'envoyer "
        "plus tard en cliquant sur le même bouton Paint Over dans Painter et en le rouvrant.",
    "Hide the Painter view":
        "Masquer la vue de Painter",
    "Show the Painter view":
        "Afficher la vue de Painter",
    "Opens a panel with Painter's 3D view, updated live.\n"
    "Painter can stay hidden behind Krita, but not minimized.\n"
    "Hide it to free up the computer: nothing is captured anymore.":
        "Ouvre un panneau avec la vue 3D de Painter, mise à jour en direct.\n"
        "Painter peut rester caché derrière Krita, mais pas réduit dans la barre des tâches.\n"
        "Masque-la pour soulager l'ordinateur : plus rien n'est capturé.",
    "Painter View":
        "Vue Painter",
    "Painter is minimized: restore its window. It can stay behind Krita.":
        "Painter est réduit dans la barre des tâches : rouvre sa fenêtre. Elle peut rester derrière Krita.",
    "Painter is not reachable. Open it with the plugin enabled.":
        "Painter est injoignable. Ouvre-le avec le plugin activé.",
    "The Painter view cannot be captured.":
        "Impossible de capturer la vue de Painter.",
    "Painter is busy: its view will appear when it answers.":
        "Painter est occupé : sa vue s'affichera dès qu'il répondra.",
    "Drag: turn the model. Right or middle drag: move. Wheel: zoom.\n"
    "Double-click: frame the model. This moves the camera in Painter too.":
        "Glisser : tourner le modèle. Glisser clic droit ou molette : déplacer. Molette : zoomer.\n"
        "Double-clic : cadrer le modèle. La caméra de Painter bouge aussi.",
    "Open a document from Painter to see its 3D view here.":
        "Ouvre un document depuis Painter pour voir sa vue 3D ici.",
    "Show the UV guide":
        "Afficher le guide UV",
    "Show the mesh":
        "Afficher le maillage",
    "Show the alignment check":
        "Afficher le contrôle d'alignement",
    "This document does not come from Painter. To start, click UV or 3D view in the Krita Bridge panel "
    "in Painter.":
        "Ce document ne vient pas de Painter. Pour commencer, clique sur UV ou Vue 3D dans le panneau "
        "Krita Bridge de Painter.",
    "Display":
        "Affichage",
    "Settings":
        "Réglages",
    "Send":
        "Envoyer",
    "Sending":
        "Envoi",
    "Preview size":
        "Taille de l'aperçu",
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
    " Filter layers above a layer with a blending mode were skipped (not possible in the 3D view).":
        " Calques de filtre placés au-dessus d'un mode de fusion ignorés (impossible en vue 3D).",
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
    "Click where the surface should face: the brush takes this color.\n"
    "Center: flat. Top: facing up. Edge: very steep.\n"
    "Works with any brush. Krita's 'Tangent normal' brushes follow the pen tilt instead.":
        "Clique vers où la surface doit être tournée : le pinceau prend cette couleur.\n"
        "Centre : à plat. Haut : vers le haut. Bord : très incliné.\n"
        "Marche avec tous les pinceaux. Les pinceaux « Tangent normal » de Krita suivent plutôt l'inclinaison du stylet.",
}

_FRENCH_UI = _is_french()


def tr(text):
    return FRENCH.get(text, text) if _FRENCH_UI else text
