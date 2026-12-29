"""Emplacement des sessions, qui contiennent les documents Krita (module pur).

Jusqu'à la 0.2.0, elles étaient dans le dossier temporaire, que Windows peut nettoyer.
"""
import hashlib
import json
import os
import re
import tempfile
import zipfile

UNSAVED_MARKER = "unsaved_send.txt"  # sa date : dernier envoi d'une peinture pas enregistrée dans le document
SEND_DELAY_S = 60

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


def digest(paths, *details):
    """Empreinte d'un envoi : contenu des images et réglages qui changent le résultat."""
    result = hashlib.blake2b(repr(details).encode("utf-8"), digest_size=16)
    for path in paths:
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                result.update(chunk)
        result.update(b"|")
    return result.hexdigest()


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


def group_name(session_id, view, mirror=False):
    """Nom du dossier d'une session dans Painter, avec sa date : « Krita 3D View (2026-12-23 13:47) »."""
    match = re.match(r"(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)", session_id)
    date = " ({}-{}-{} {}:{})".format(*match.groups()) if match else ""
    return ("Krita 3D View" if view else "Krita UV") + (" - mirror" if mirror else "") + date


def last_sent(folder):
    """(couleur, masque) du dernier envoi UV de Krita, pleine résolution ou aperçu, ou None."""
    pairs = [(os.path.join(folder, name), os.path.join(folder, name[:-4] + "_mask.png"))
             for name in os.listdir(folder)
             if name.startswith(("krita_return_", "krita_live_")) and name.endswith(".png")]
    pairs = [pair for pair in pairs if all(map(os.path.isfile, pair))]
    return max(pairs, key=lambda pair: os.path.getmtime(pair[0]), default=None)


def last_view_sent(folder):
    """Images du dernier envoi vue 3D de Krita, de bas en haut : ``[{"image", "mask" ou None, "blend", "name"}]``, ou None.

    Krita écrit leur liste dans un .json, après les images : sans lui, l'envoi a été interrompu."""
    names = os.listdir(folder)
    lists = sorted(((int(match.group(1)), match.group()) for match in
                    (re.fullmatch(r"krita_(?:return|live)_([0-9]+)\.json", name) for name in names) if match), reverse=True)
    for _, name in lists:
        try:
            with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
                layers = [{"image": os.path.join(folder, os.path.basename(entry["image"])),
                           "mask": os.path.join(folder, os.path.basename(entry["mask"])) if entry.get("mask") else None,
                           "blend": str(entry.get("blend", "normal")), "name": str(entry.get("name") or "")}
                          for entry in json.load(f)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if layers and all(os.path.isfile(path) for layer in layers for path in (layer["image"], layer["mask"]) if path):
            return layers
    return None


def recovery_path(found):
    """Où écrire un document reconstruit. ``found`` : voir ``uv_paintover.documents``.

    Un document que Krita n'a jamais enregistré est remplacé. Sinon il contient les calques de l'utilisateur : nouveau nom."""
    if found["saved"] is None:
        return found["path"]
    folder, name = os.path.split(found["path"])
    base = re.sub(r"_recovered\d*$", "", os.path.splitext(name)[0])
    number = 1
    while os.path.exists(os.path.join(folder, "{}_recovered{}.ora".format(base, number))):
        number += 1
    return os.path.join(folder, "{}_recovered{}.ora".format(base, number))


def latest_document(folder):
    """Document Krita enregistré le plus récemment, ou None."""
    # .kra : l'utilisateur a fait « Enregistrer sous ». Un point au début : sauvegarde automatique de Krita.
    paths = [os.path.join(folder, name) for name in os.listdir(folder)
             if name.endswith((".ora", ".kra")) and not name.startswith(".")]
    return max(paths, key=os.path.getmtime, default=None)


def saved_time(session, path):
    """Heure du dernier enregistrement dans Krita, ou None si le document est resté tel que Painter l'a créé."""
    saved = os.path.getmtime(path)
    if not path.endswith(".ora"):
        return saved  # enregistré par l'utilisateur dans un autre format
    created = session.get("ora_time") or os.path.getmtime(
        os.path.join(os.path.dirname(path), "session.json"))  # session créée avant ``ora_time``
    return saved if saved > created + 0.001 else None


def is_outdated(folder, saved):
    """Vrai si Painter a reçu de la peinture que le document enregistré ne contient pas."""
    for name in os.listdir(folder):
        if name == UNSAVED_MARKER or name.startswith("krita_live_"):
            if os.path.getmtime(os.path.join(folder, name)) > saved:
                return True
    return False


def _load(folder):
    try:
        with open(os.path.join(folder, "session.json"), "r", encoding="utf-8") as f:
            session = json.load(f)
    except (OSError, ValueError):
        return {}
    return session if isinstance(session, dict) else {}


def _document_has_everything(folder):
    """Vrai seulement si on est sûr que le document enregistré, lisible, contient toute la peinture envoyée."""
    session, path = _load(folder), latest_document(folder)
    if path is None or "ora_time" not in session or not zipfile.is_zipfile(path):  # sans ora_time : avant la 0.3.0,
        return False  # Krita ne signalait pas les envois pas enregistrés
    saved = saved_time(session, path)
    if saved is None or is_outdated(folder, saved):
        return False
    # Un envoi suit l'enregistrement de quelques secondes ; plus tard, garder l'image par prudence.
    return all(os.path.getmtime(os.path.join(folder, name)) <= saved + SEND_DELAY_S
               for name in os.listdir(folder) if name.startswith("krita_return_"))


def is_unused(folder):
    """Vrai si l'utilisateur n'a rien peint : document jamais enregistré, rien d'envoyé, aucun fichier inconnu."""
    session, path = _load(folder), latest_document(folder)
    return (bool(session) and path is not None and saved_time(session, path) is None and
            all(re.fullmatch(r"session\.json|krita_open\.txt|mesh\.obj|capture\.png|(basecolor|roughness|normal|base_.*)\.png|"
                             r"(uv|view)_paintover.*\.ora", name) for name in os.listdir(folder)))


def work_files(folder):
    """Fichiers qui ne servent plus : images déjà appliquées par Painter et copies de secours de Krita (.ora~).

    Garde le dernier envoi si le document enregistré ne le contient pas : il permet de retrouver ces traits."""
    names = os.listdir(folder)
    keep = set()
    if not _document_has_everything(folder):
        sent = {name: int(match.group(1)) for name, match in
                ((name, re.match(r"krita_(?:return|live)_([0-9]+)", name)) for name in names) if match}
        keep = {name for name, stamp in sent.items() if stamp == max(sent.values())}
        keep.update(map(os.path.basename, last_sent(folder) or ()))
        for layer in last_view_sent(folder) or ():
            image = os.path.basename(layer["image"])
            keep.update((image, os.path.basename(layer["mask"] or ""), "_".join(image[:-4].split("_")[:3]) + ".json"))
    return [os.path.join(folder, name) for name in names if name not in keep and (
        re.fullmatch(r"(krita_live|krita_return|return_color|return_mask|projected)_.*\.(png|json)", name) or
        (name.endswith((".ora~", ".kra~")) and name[:-1] in names and
         zipfile.is_zipfile(os.path.join(folder, name[:-1]))))]  # sinon, la copie est peut-être la seule bonne
