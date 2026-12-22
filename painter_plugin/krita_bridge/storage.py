"""Emplacement des sessions, qui contiennent les documents Krita (module pur).

Jusqu'à la 0.2.0, elles étaient dans le dossier temporaire, que Windows peut nettoyer.
"""
import os
import tempfile

_TEMP = tempfile.gettempdir()
SESSIONS_ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or _TEMP, "KritaBridge", "sessions")
OLD_SESSIONS_ROOT = os.path.join(_TEMP, "KritaBridge", "sessions")


def _is_session(folder):
    return os.path.isfile(os.path.join(folder, "session.json"))


def session_dir(session_id):
    """Dossier d'une session. Une session pas encore déplacée reste utilisable à l'ancien emplacement."""
    folder = os.path.join(SESSIONS_ROOT, session_id)
    old = os.path.join(OLD_SESSIONS_ROOT, session_id)
    return old if not _is_session(folder) and _is_session(old) else folder


def list_sessions():
    """Identifiants de toutes les sessions, de la plus ancienne à la plus récente (ils commencent par la date)."""
    found = set()
    for root in (SESSIONS_ROOT, OLD_SESSIONS_ROOT):
        if os.path.isdir(root):
            found.update(name for name in os.listdir(root) if _is_session(os.path.join(root, name)))
    return sorted(found)


def move_old_sessions():
    """Déplace les sessions de l'ancien emplacement. Renvoie (déplacées, laissées).

    Seulement en renommant : un dossier est déplacé en entier ou pas du tout. Windows refuse si un document est
    ouvert dans Krita ou si le dossier temporaire est sur un autre disque ; la session reste alors où elle est."""
    moved = left = 0
    if os.path.normcase(SESSIONS_ROOT) == os.path.normcase(OLD_SESSIONS_ROOT) or not os.path.isdir(OLD_SESSIONS_ROOT):
        return moved, left
    for name in sorted(os.listdir(OLD_SESSIONS_ROOT)):
        old, new = os.path.join(OLD_SESSIONS_ROOT, name), os.path.join(SESSIONS_ROOT, name)
        if not _is_session(old):
            continue
        try:
            os.makedirs(SESSIONS_ROOT, exist_ok=True)
            os.rename(old, new)  # échoue si ``new`` existe : rien n'est écrasé
            moved += 1
        except OSError:
            left += 1
    return moved, left


def total_size():
    """Taille du dossier des sessions, en octets."""
    size = 0
    for folder, _, files in os.walk(SESSIONS_ROOT):
        for name in files:
            try:
                size += os.path.getsize(os.path.join(folder, name))
            except OSError:
                pass  # supprimé entre-temps
    return size
