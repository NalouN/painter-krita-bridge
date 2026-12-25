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
    "Painter is connected.":
        "Painter est connecté.",
    "Opens the chosen channel of the active texture set and its UVs in Krita.\n"
    "Paint on any layer in Krita, then press Ctrl+S or click 'Send to Painter'.":
        "Ouvre dans Krita le canal choisi du texture set actif, avec ses UV.\n"
        "Peins sur n'importe quel calque dans Krita, puis fais Ctrl+S ou clique sur 'Envoyer vers Painter'.",
    "Captures the 3D view as displayed and opens it in Krita.\n"
    "Painter switches to the 3D view by itself if it is hidden.\n"
    "The paint-over is projected onto every visible texture set.":
        "Capture la vue 3D telle qu'elle est affichée et l'ouvre dans Krita.\n"
        "Painter passe tout seul en vue 3D si elle est cachée.\n"
        "Le paint over est reprojeté sur tous les texture sets visibles.",
    "Path to krita.exe":
        "Chemin vers krita.exe",
    "Size of the Krita document for UV paint-overs.\n"
    "Painter then scales the layer down to the texture set resolution.":
        "Taille du document Krita pour le paint over UV.\n"
        "Painter réduit ensuite le calque à la résolution du texture set.",
    "Size of the Krita document compared to the viewport.\n"
    "2x or more: you can paint finer than the screen (8K at most).":
        "Agrandissement du document Krita par rapport au viewport.\n"
        "2x ou plus : tu peins plus fin que l'écran (limité à 8K).",
    "Switches smaller texture sets to this resolution during the capture,\n"
    "then restores their original resolution. You will see the viewport\n"
    "update for a few seconds.":
        "Passe les texture sets plus petits à cette résolution le temps de la capture,\n"
        "puis remet leur résolution d'origine. Le viewport se recalcule sous tes yeux\n"
        "pendant quelques secondes.",
    "Settings":
        "Réglages",
    "Krita was not found. Show where it is installed.":
        "Krita est introuvable. Indique où il est installé.",
    "Setup needed":
        "À configurer",
    "Ready":
        "Prêt",
    "Failed":
        "Échec",
    "v{} available":
        "v{} disponible",
    "Installed version: v{}":
        "Version installée : v{}",
    "Click to open the download page. Then close Painter and Krita\n"
    "and run Install.bat from the new version.":
        "Clique pour ouvrir la page de téléchargement. Ferme ensuite Painter et Krita,\n"
        "puis lance Install.bat de la nouvelle version.",
    "Choose krita.exe":
        "Choisir krita.exe",
    "Krita (krita.exe);;Executables (*.exe)":
        "Krita (krita.exe);;Exécutables (*.exe)",
    "Preparing the session...":
        "Préparation de la session...",
    "Unknown action: {}":
        "Action inconnue : {}",
    "Resolution":
        "Résolution",
    "3D view":
        "Vue 3D",
    "Scale":
        "Échelle",
    "Location":
        "Emplacement",
    "'{}' already has a Krita document.":
        "« {} » a déjà un document Krita.",
    "It is open, or opening, in Krita.":
        "Il est ouvert dans Krita, ou en cours d'ouverture.",
    "Last saved: {}":
        "Dernier enregistrement : {}",
    "Careful: the layer in Painter contains more recent strokes than this document. "
    "Sending from it would replace them.":
        "Attention : le calque dans Painter contient des traits plus récents que ce document. "
        "Un envoi depuis ce document les remplacerait.",
    "Your latest strokes were not saved in Krita, but Painter received them.":
        "Tes derniers traits n'ont pas été enregistrés dans Krita, mais Painter les a reçus.",
    "They will be merged into one layer.":
        "Ils seront réunis dans un seul calque.",
    "Neighboring Normal layers will be merged.":
        "Les calques en mode Normal qui se suivent seront réunis.",
    "The document saved on {} has your separate layers, without these strokes. "
    "Sending from it would remove them from Painter.":
        "Le document enregistré le {} contient tes calques séparés, mais pas ces traits. "
        "Un envoi depuis ce document les retirerait de Painter.",
    "Recover my strokes":
        "Retrouver mes traits",
    "Open the saved document":
        "Ouvrir le document enregistré",
    "Recovered paint":
        "Peinture retrouvée",
    "Documents":
        "Documents",
    "Opens the folder of your Krita documents: one folder per paint-over, named by date.":
        "Ouvre le dossier de tes documents Krita : un dossier par paint over, nommé par sa date.",
    "Open ({})":
        "Ouvrir ({})",
    "Clean up...":
        "Nettoyer...",
    "Frees the space used by old paint-overs. You choose what to delete.":
        "Libère la place prise par les anciens paint overs. Tu choisis quoi supprimer.",
    "Working files ({})":
        "Fichiers de travail ({})",
    "Previews and images already sent to Painter, Krita's backup copies (.ora~), and documents you opened without "
    "painting. Your other Krita documents stay intact, and so do files less than 10 minutes old.":
        "Aperçus et images déjà envoyés à Painter, copies de secours de Krita (.ora~), et documents ouverts sans rien "
        "peindre. Tes autres documents Krita restent intacts, et les fichiers de moins de 10 minutes aussi.",
    "Painter is busy. Try again in a moment.":
        "Painter est occupé. Réessaie dans un instant.",
    "{} Krita document(s) ({})":
        "{} document(s) Krita ({})",
    "over 7 days old":
        "de plus de 7 jours",
    "over 30 days old":
        "de plus de 30 jours",
    "over 90 days old":
        "de plus de 90 jours",
    "of any age":
        "de tout âge",
    "Moved to the Recycle Bin, so you can restore them. Documents open in Krita, or used by a layer of the open "
    "Painter project, are always kept. Those of your other projects are not: they could no longer be reopened.":
        "Déplacés dans la Corbeille, donc récupérables. Les documents ouverts dans Krita, ou liés à un calque du projet "
        "Painter ouvert, sont toujours gardés. Pas ceux de tes autres projets : ils ne pourraient plus être rouverts.",
    "Clean up":
        "Nettoyer",
    "{} GB":
        "{} Go",
    "{} MB":
        "{} Mo",
    "{} freed, {} document(s) in the Recycle Bin":
        "{} libérés, {} document(s) dans la Corbeille",
    "{} item(s) could not be deleted. Close Krita and try again.":
        "{} élément(s) n'ont pas pu être supprimés. Ferme Krita et recommence.",
    "Cancel":
        "Annuler",
    "Show Krita":
        "Afficher Krita",
    "Reopen it":
        "Le rouvrir",
    "Start a new one":
        "En commencer un nouveau",
    "Undock the 3D view":
        "Détacher la vue 3D",
    "Opens Painter's 3D view in its own window when a document opens in Krita,\n"
    "for example to keep it on a second screen.":
        "Ouvre la vue 3D de Painter dans sa propre fenêtre quand un document s'ouvre dans Krita,\n"
        "par exemple pour la garder sur un deuxième écran.",
    "The 3D view could not be undocked. Open it in a window from the layout menu above Painter's view.":
        "Impossible de détacher la vue 3D. Ouvre-la dans une fenêtre depuis le menu de disposition au-dessus de la "
        "vue de Painter.",
    "Current":
        "Actuelle",
    "Texture (capture)":
        "Texture (capture)",
    "Painter's 3D view could not be shown. Go back to the painting mode, choose \"3D only\" in the layout menu above "
    "Painter's view (F2), then try again.":
        "Impossible d'afficher la vue 3D de Painter. Reviens au mode peinture, choisis « 3D only » dans le menu de "
        "disposition au-dessus de la vue de Painter (F2), puis réessaie.",
    "Showing the 3D view for the capture...":
        "Affichage de la vue 3D pour la capture...",
    "Switching textures to high resolution for the capture...":
        "Texture en haute résolution le temps de la capture...",
    "Painter error: {}":
        "Erreur Painter : {}",
    "Opened in Krita":
        "Ouvert dans Krita",
    "Error: {}":
        "Erreur : {}",
    "Message too long":
        "Message trop long",
    "No free port: {}":
        "Aucun port libre : {}",
    "This plugin needs Substance 3D Painter {} or later (installed: {}).":
        "Ce plugin a besoin de Substance 3D Painter {} ou plus récent (installé : {}).",
    "Each new send makes the Painter project file bigger. When your paint is final, use File > Remove unused "
    "resources in Painter, then save.":
        "Chaque nouvel envoi alourdit le fichier du projet Painter. Quand ta peinture est terminée, fais Fichier > "
        "Supprimer les ressources inutilisées dans Painter, puis enregistre.",
    "JSON object expected":
        "objet JSON attendu",
    "Invalid message: {}":
        "Message invalide : {}",
    "The {} export produced no file.":
        "L'export du canal {} n'a produit aucun fichier.",
    "Painter is busy: the paint-over will be applied as soon as possible.":
        "Painter est occupé : le paint over sera appliqué dès que possible.",
    "No project is open.":
        "Aucun projet ouvert.",
    "UDIMs are not supported by the UV paint-over yet.":
        "Les UDIM ne sont pas encore gérés par le paint over UV.",
    "Invalid session ID.":
        "Identifiant de session invalide.",
    "Nothing to send: every layer except the reference layers is empty.":
        "Rien à envoyer : tous les calques hors références sont vides.",
    "Invalid session token.":
        "Jeton de session invalide.",
    "This session's Painter project is no longer open.":
        "Le projet Painter de cette session n'est plus ouvert.",
    "Paint-over applied to '{}'.":
        "Paint over appliqué sur '{}'.",
    "{} export failed: {}":
        "Export du canal {} échoué : {}",
    "Mesh export failed: {}":
        "Export du mesh échoué : {}",
    "Invalid path to Krita: {}":
        "Chemin de Krita invalide : {}",
    "Texture set '{}' has no {} channel.":
        "Le texture set '{}' n'a pas de canal {}.",
    "Channel":
        "Canal",
    "Channel to paint, in UV and in the 3D view.\n"
    "Roughness: paint in gray. Black is glossy, white is matte.":
        "Canal à peindre, en UV et en vue 3D.\n"
        "Roughness : peins en gris. Le noir est brillant, le blanc est mat.",
    "No texture set has a {} channel.":
        "Aucun texture set n'a de canal {}.",
    "Nothing is painted anymore: the layers in Painter are now empty.":
        "Plus rien n'est peint : les calques dans Painter sont maintenant vides.",
    "This project already has 3D view documents.":
        "Ce projet a déjà des documents vue 3D.",
    "The dates match the folder names in Painter's layer stack.":
        "Les dates sont celles des dossiers dans la pile de calques de Painter.",
    "{} - open in Krita":
        "{} - ouvert dans Krita",
    "{} - unsaved strokes":
        "{} - traits pas enregistrés",
    "Could not read back {}":
        "Impossible de relire {}",
    "Could not start Krita: {}":
        "Impossible de lancer Krita : {}",
    "Unknown session: {}":
        "Session inconnue : {}",
    "Unreadable image: {}":
        "Image illisible : {}",
    "Image path rejected: {}":
        "Chemin d'image refusé : {}",
    "1x (screen)":
        "1x (écran)",
    "Could not capture the 3D view.":
        "Capture de la vue 3D impossible.",
    "The exported mesh has no faces.":
        "Le mesh exporté ne contient aucune face.",
    "A capture is already in progress.":
        "Une capture est déjà en cours.",
    "No compatible texture set found (UDIMs are not supported).":
        "Aucun texture set compatible (sans UDIM) trouvé.",
    "Mesh (visible edges)":
        "Maillage (arêtes visibles)",
    "Alignment check":
        "Contrôle alignement",
    "3D View (Painter)":
        "Vue 3D (Painter)",
    "The paint-over does not touch any visible surface of the mesh.":
        "Le paint over ne touche aucune surface visible du mesh.",
    "Projection applied to: {}.":
        "Projection appliquée sur : {}.",
    "This message does not match the session mode.":
        "Ce message ne correspond pas au mode de la session.",
    "Could not write {}":
        "Impossible d'écrire {}",
    "numpy is not installed for Painter, and the 3D view needs it. Close Painter and Krita, then run "
    "Install.bat again.":
        "numpy n'est pas installé pour Painter : il est nécessaire pour la vue 3D. Ferme Painter et Krita, "
        "puis relance Install.bat.",
    "The Krita Bridge plugin was stopped in Painter. Send again.":
        "Le plugin Krita Bridge a été arrêté dans Painter. Renvoie ta peinture.",
    "Receiving from Krita...":
        "Réception depuis Krita...",
    "Received, projecting onto the model...":
        "Reçu, projection sur le modèle...",
    "Received, waiting for Painter...":
        "Reçu, en attente de Painter...",
    "Received from Krita at {}":
        "Reçu de Krita à {}",
    "Receiving failed at {}":
        "Échec de la réception à {}",
    "Replaced by a more recent send.":
        "Remplacé par un envoi plus récent.",
    "Invalid camera movement.":
        "Mouvement de caméra invalide.",
    "3D view not found.":
        "Vue 3D introuvable.",
    "Painter cannot apply this blending mode: {}. The paint was sent as seen in Krita, with the texture it was "
    "painted on.":
        "Painter ne peut pas appliquer ce mode de fusion : {}. La peinture est envoyée telle que tu la vois dans Krita, "
        "avec la texture sur laquelle elle a été peinte.",
    "Blending mode with no equivalent in Painter, applied as Normal: {}.":
        "Mode de fusion sans équivalent dans Painter, appliqué en Normal : {}.",
    " (projected at {}, switch the texture set to {} to see more detail)":
        " (projeté en {}, passe le texture set en {} pour voir plus de détail)",
    "Invalid layer list (at most {} layers with a blending mode).":
        "Liste de calques invalide ({} calques avec mode de fusion au maximum).",
    " (projected at {}, export at {} to keep all the detail)":
        " (projeté en {}, exporte en {} pour garder tout le détail)",
}

_FRENCH_UI = _is_french()


def tr(text):
    return FRENCH.get(text, text) if _FRENCH_UI else text
