"""Emplacement des sessions, qui contiennent les documents Krita (module pur).

Jusqu'à la 0.2.0, elles étaient dans le dossier temporaire, que Windows peut nettoyer.
"""
import os
import re
import tempfile
import zipfile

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


def folder_size(folder):
    """Taille d'un dossier, en octets."""
    size = 0
    for parent, _, files in os.walk(folder):
        for name in files:
            try:
                size += os.path.getsize(os.path.join(parent, name))
            except OSError:
                pass  # supprimé entre-temps
    return size


def last_used(folder):
    """Date de la dernière modification d'un fichier de la session."""
    return max((os.path.getmtime(os.path.join(folder, name)) for name in os.listdir(folder)),
               default=os.path.getmtime(folder))


def last_sent(folder):
    """(couleur, masque) du dernier envoi UV de Krita, pleine résolution ou aperçu, ou None."""
    pairs = [(os.path.join(folder, name), os.path.join(folder, name[:-4] + "_mask.png"))
             for name in os.listdir(folder)
             if name.startswith(("krita_return_", "krita_live_")) and name.endswith(".png")]
    pairs = [pair for pair in pairs if all(map(os.path.isfile, pair))]
    return max(pairs, key=lambda pair: os.path.getmtime(pair[0]), default=None)


def work_files(folder):
    """Fichiers qui ne servent plus : images déjà appliquées par Painter et copies de secours de Krita (.ora~).

    Garde le dernier envoi : il permet de retrouver des traits pas enregistrés dans Krita."""
    names = os.listdir(folder)
    sent = {name: int(match.group(1)) for name, match in
            ((name, re.match(r"krita_(?:return|live)_([0-9]+)", name)) for name in names) if match}
    keep = {name for name, stamp in sent.items() if stamp == max(sent.values())}
    keep.update(map(os.path.basename, last_sent(folder) or ()))
    return [os.path.join(folder, name) for name in names if name not in keep and (
        re.fullmatch(r"(krita_live|krita_return|return_color|return_mask|projected)_.*\.png", name) or
        (name.endswith((".ora~", ".kra~")) and name[:-1] in names and
         zipfile.is_zipfile(os.path.join(folder, name[:-1]))))]  # sinon, la copie est peut-être la seule bonne
