"""Lancement d'un autre logiciel. Module pur : sans Qt ni API de Painter."""

import subprocess


def start_detached(program, args):
    """Lance ``program`` sans attendre sa fin. Lève ``OSError`` s'il ne démarre pas.

    Ne pas utiliser ``QProcess.startDetached`` : le logiciel lancé hérite alors des fichiers ouverts par Painter, dont le
    projet .spp. Painter ne peut plus le renommer pour l'enregistrer, et plante. ``close_fds`` empêche cet héritage."""
    return subprocess.Popen([program] + list(args), close_fds=True)
