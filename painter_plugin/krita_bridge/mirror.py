"""Bouton « Appliquer un miroir » : remet un paint over de la vue 3D de l'autre côté du modèle, sans Krita.

Le dernier envoi de la session est projeté une deuxième fois, sur le modèle retourné, dans son propre dossier de calques.
Un dossier où l'utilisateur a rangé plusieurs paint over se choisit aussi : leurs miroirs vont ensemble dans un seul dossier."""
import traceback

import substance_painter as sp

from . import storage, uv_paintover, view_paintover
from .panel_style import COLOR_OK, COLOR_WARNING
from .texts import tr
from .uv_paintover import BridgeError

SAME_SIDES = 0.85  # part de la surface qui a son pareil de l'autre côté, sous laquelle prévenir


def paint_overs():
    """Paint over de la vue 3D qui ont un calque dans le projet, du plus récent au plus ancien :
    ``[{"session", "mirrored": a déjà un miroir}]``. BridgeError s'il n'y en a pas, ou si Painter est occupé."""
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if uv_paintover._project_locked():
        raise BridgeError(tr("Painter is busy. Try again in a moment."))
    linked = uv_paintover.linked_sessions()
    keys = [key for key in uv_paintover._stored_layers() if uv_paintover.layer_exists(key)]
    found = []
    for session_id in reversed(storage.list_sessions()):
        if session_id not in linked:
            continue
        try:
            session = uv_paintover._load_session(session_id)
        except (BridgeError, OSError, ValueError):
            continue
        if session.get("mode") == "view":
            prefix = session_id + uv_paintover.MIRROR + "/"
            found.append({"session": session, "mirrored": any(key.startswith(prefix) for key in keys)})
    if not found:
        raise BridgeError(tr("There is no 3D view paint-over in this project yet. Click '3D view', paint in Krita and send "
                             "it to Painter first."))
    return found


def _original_uids():
    """{identifiant d'un dossier ou calque de paint over de la vue 3D: sa session}, sans les miroirs."""
    groups = sp.project.Metadata(uv_paintover.METADATA_CONTEXT).get("groups") or {}
    nodes = list(groups.items()) + [(key, entry.get("layer")) for key, entry in uv_paintover._stored_layers().items()]
    return {int(uid): uv_paintover.session_of_layer(key) for key, uid in nodes
            if uid is not None and "/" in key and uv_paintover.MIRROR + "/" not in key}


def _inside(folder, owners, visible_only):
    """Sessions rangées dans ce dossier et ses sous-dossiers, de haut en bas."""
    result = []
    for node in folder.sub_layers():
        if visible_only and not node.is_visible():
            continue
        if int(node.uid()) in owners:
            result.append(owners[int(node.uid())])
        elif isinstance(node, sp.layerstack.GroupLayerNode):
            result += _inside(node, owners, visible_only)
    return result


def folders(found):
    """Dossiers de l'utilisateur qui contiennent des paint over de ``found`` (voir ``paint_overs``) :
    ``[{"name", "uids", "sessions": de bas en haut, "mirrored"}]``. Les paint over masqués sont laissés de côté, sauf s'ils le
    sont tous. Le même dossier présent dans plusieurs texture sets ne compte qu'une fois."""
    known = {item["session"]["session_id"]: item for item in found}
    owners = {uid: session_id for uid, session_id in _original_uids().items() if session_id in known}
    parents = {}
    for uid in owners:
        node = uv_paintover._find_node(uid)
        node = node.get_parent() if node is not None else None
        while node is not None:
            if int(node.uid()) not in owners:
                parents[int(node.uid())] = node
            node = node.get_parent()
    result = {}
    for uid, node in parents.items():
        inside = _inside(node, owners, True) or _inside(node, owners, False)
        inside = tuple(dict.fromkeys(reversed(inside)))
        if inside:
            name = str(node.get_name())
            result.setdefault((name, frozenset(inside)), {
                "name": name, "uids": [], "sessions": [known[key]["session"] for key in inside],
                "mirrored": all(known[key]["mirrored"] for key in inside)})["uids"].append(uid)
    return list(result.values())


def _passthrough(group, channel):
    """Laisse agir les modes de fusion sur les calques du dessous, sauf si l'utilisateur a choisi un autre mode."""
    if group.get_blending_mode(channel) == sp.layerstack.BlendingMode.Normal:
        group.set_blending_mode(sp.layerstack.BlendingMode.Passthrough, channel)


def _add_group(session, target, folder):
    """Crée le dossier du miroir de ``session`` dans celui qui réunit les miroirs de ``folder``, dans le même ordre que les
    originaux. Rien si ce miroir existe déjà (il reste où il est), ou si l'original n'est pas dans ce dossier."""
    key = view_paintover._layer_key(session, target, 0)
    metadata = sp.project.Metadata(uv_paintover.METADATA_CONTEXT)
    groups = metadata.get("groups") or {}
    original = key.replace(uv_paintover.MIRROR, "", 1)
    source = uv_paintover._find_node(groups.get(original)) or uv_paintover._find_node(
        uv_paintover._stored_layers().get(original, {}).get("layer"))
    while source is not None and int(source.uid()) not in folder["uids"]:
        source = source.get_parent()
    if source is None or uv_paintover._find_node(groups.get(key)) or view_paintover._has_layers(session, target):
        return
    channel = getattr(sp.textureset.ChannelType, uv_paintover.session_channel(session))
    gathered = metadata.get("mirror_folders") or {}
    with sp.layerstack.ScopedModification("Krita Paint Over"):
        parent = uv_paintover._find_node(gathered.get(str(int(source.uid()))))
        if parent is None:  # sous le dossier entier : aucun miroir ne cache une peinture d'origine
            parent = sp.layerstack.insert_group(sp.layerstack.InsertPosition.below_node(source))
            parent.set_name(folder["name"] + " - mirror")
            gathered[str(int(source.uid()))] = int(parent.uid())
            metadata.set("mirror_folders", gathered)
        _passthrough(parent, channel)

        def sibling(other):
            node = uv_paintover._find_node(groups.get(key.replace(session["session_id"], other["session_id"], 1)))
            holder = node.get_parent() if node is not None else None
            return node if holder is not None and int(holder.uid()) == int(parent.uid()) else None

        place = [other["session_id"] for other in folder["sessions"]].index(session["session_id"])
        below = next(filter(None, map(sibling, reversed(folder["sessions"][:place]))), None)
        above = next(filter(None, map(sibling, folder["sessions"][place + 1:])), None)
        if below is not None:
            position = sp.layerstack.InsertPosition.above_node(below)
        elif above is not None:
            position = sp.layerstack.InsertPosition.below_node(above)
        else:
            position = sp.layerstack.InsertPosition.inside_node(parent, sp.layerstack.NodeStack.Substack)
        group = sp.layerstack.insert_group(position)
        group.set_name(storage.group_name(session["session_id"], True, True))
        _passthrough(group, channel)
    groups[key] = int(group.uid())
    metadata.set("groups", groups)


def start_folder(folder, axis, done):
    """Comme ``start``, pour tous les paint over d'un dossier (voir ``folders``), l'un après l'autre. Un échec n'arrête pas les
    suivants. ``done(état, erreur, fini)`` : ``fini`` est faux pour l'avancement."""
    project, total = str(sp.project.get_uuid()), len(folder["sessions"])
    waiting, messages = list(folder["sessions"]), []
    counts = {"done": 0, "warning": False}

    def failed(session, exc):
        if isinstance(exc, BridgeError):
            text = str(exc)
        else:
            text = tr("Error: {}").format(exc)
            sp.logging.error("[Krita Bridge] Unexpected error: {}".format("".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__))))
        messages.append("{}: {}".format(storage.group_name(session["session_id"], True), text))

    def step():
        if not waiting:
            finish()
            return
        if not sp.project.is_open() or str(sp.project.get_uuid()) != project:
            done(None, BridgeError(tr("The Painter project was closed or changed in the meantime.")), True)
            return
        session = waiting.pop(0)
        done({"text": tr("Projecting onto the other side... ({}/{})").format(total - len(waiting), total),
              "color": COLOR_WARNING}, None, False)

        def one_done(status, exc, finished=True):
            if not finished:
                done(status, None, True)  # Painter peut oublier la suite s'il ferme le projet : rendre le bouton
                return
            if exc is not None:
                failed(session, exc)
            else:
                counts["done"] += 1
                counts["warning"] |= status["color"] == COLOR_WARNING
                if status["message"] and status["message"] not in messages:
                    messages.append(status["message"])
            uv_paintover.when_unlocked(step)

        try:
            start(session, axis, one_done, folder)
        except Exception as exc:  # pylint: disable=broad-except
            one_done(None, exc)

    def finish():
        complete = counts["done"] == total
        done({"text": tr("Mirror applied to {} of {} paint-overs").format(counts["done"], total),
              "color": COLOR_OK if complete and not counts["warning"] else COLOR_WARNING,
              "message": "\n\n".join(messages)}, None, True)

    step()


def start(session, axis, done, folder=None):
    """Projette le dernier envoi de ``session`` de l'autre côté. ``axis`` : 0, 1, 2 (X, Y, Z), ou None pour le chercher.
    Appelle ``done(état, erreur, fini)`` à la fin, ``état`` étant les arguments de ``set_status`` du panneau ; deux fois si
    Painter est occupé : un état d'attente (``fini`` faux), puis le résultat. ``folder`` : voir ``_add_group``."""
    sent = storage.last_view_sent(storage.session_dir(session["session_id"]))
    if sent is None:
        raise BridgeError(tr("The image of this paint-over was removed by the cleanup. Reopen it with '3D view', press "
                             "Ctrl+S in Krita, then try again."))
    # Le projet est le bon, puisqu'il contient le calque ; son identifiant change avec « Enregistrer sous ».
    session = dict(session, project_uuid=str(sp.project.get_uuid()))
    layers = [dict(uv_paintover.layer_identity(layer), image=layer["image"], mask=layer["mask"]) for layer in sent]
    view_paintover._prepare_session(session, layers)  # avant "mirror" : regarde les calques de la peinture d'origine
    mirror = session["mirror"] = {"axis": axis}
    mirror["exists"] = any(view_paintover._has_layers(session, target) for target in session["targets"])
    factor, limit = view_paintover.projection_scale(), view_paintover.projection_limit()
    state = {"waiting": False, "applied": ""}

    def report(hint):
        """État du panneau une fois les calques en place. ``hint`` : voir ``uv_paintover.size_hint``."""
        name = "XYZ"[mirror["found"]]
        sp.logging.info("[Krita Bridge] Mirror of {} on {} = {:.4f} ({:.1%} of the surface matches).".format(
            session["session_id"], name, mirror["offset"], mirror["score"]))
        if mirror.get("empty"):
            done({"text": tr("The mirror is now empty"), "color": COLOR_WARNING,
                  "message": tr("There is no paint to add on the other side anymore.")}, None, True)
            return
        warning = "" if mirror["score"] >= SAME_SIDES else tr(
            "Both sides of the model are not quite the same: check the result. If the paint landed in the wrong place, "
            "apply the mirror again with another direction.")
        done({"text": tr("Mirror applied (direction {})").format(name), "color": COLOR_WARNING if warning else COLOR_OK,
              "message": "\n\n".join(filter(None, [warning, hint.strip()])), "detail": state["applied"]}, None, True)

    def add_layers(result):
        projected, ideals, _ = result
        if folder is not None and ideals is not None:
            for t_index in projected:
                _add_group(session, session["targets"][t_index], folder)
        state["applied"] = view_paintover._apply(session, result)

    def apply(result):
        # Pas apply_or_defer : la fin d'un envoi différé s'affiche comme une peinture reçue de Krita.
        if sp.project.is_busy():
            state["waiting"] = True
            sp.project.execute_when_not_busy(lambda: apply_later(result))
            return ""
        add_layers(result)
        return ""

    def apply_later(result):
        try:
            uv_paintover._check_project(session)
            add_layers(result)
            hint = uv_paintover.size_hint()
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc, True)
            return
        report(hint)

    def finished(hint, exc):
        if exc is not None:
            done(None, exc, True)
        elif state["waiting"]:
            done({"text": tr("Mirror ready, waiting for Painter..."), "color": COLOR_WARNING}, None, False)
        else:
            report(hint)

    uv_paintover.run_send({}, session, lambda check: view_paintover._project(session, layers, factor, limit, check),
                          apply, finished, "Mirror")
