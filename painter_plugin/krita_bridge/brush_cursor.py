"""Masque le pinceau de Painter pendant qu'on travaille dans Krita.

Même caché derrière Krita, Painter dessine son pinceau sous la souris, donc dans le panneau « Vue Painter ».
Il ne le fait pas quand un calque de remplissage est sélectionné : on sélectionne celui de Krita, et la
sélection d'origine revient dès que l'utilisateur retourne dans Painter.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

import substance_painter as sp

from .uv_paintover import _find_node, _stored_layers

# Sélection à remettre : {"project", "nodes": [uid], "type": SelectionType ou None, "layer": uid du calque Krita,
# "group": uid de son dossier s'il était replié}
_saved = {}


def start():
    QGuiApplication.instance().applicationStateChanged.connect(_on_state_changed)


def stop():
    restore()
    try:
        QGuiApplication.instance().applicationStateChanged.disconnect(_on_state_changed)
    except (RuntimeError, TypeError):
        pass  # jamais connecté


def _on_state_changed(state):
    if state == Qt.ApplicationState.ApplicationActive:
        restore()


def _selected():
    return sp.layerstack.get_selected_nodes(sp.textureset.get_active_stack())


def _selection_type(nodes):
    try:
        return sp.layerstack.get_selection_type(nodes[0]) if len(nodes) == 1 else None
    except Exception:  # pylint: disable=broad-except
        return None  # un effet n'a pas de partie sélectionnée


def _collapsed_group(layer):
    """Dossier replié qui contient ce calque, ou None : le sélectionner va le déplier."""
    try:
        group = layer.get_parent()
        return int(group.uid()) if group is not None and group.is_collapsed() else None
    except Exception:  # pylint: disable=broad-except
        return None  # calque hors d'un dossier


def _collapse(uid):
    group = _find_node(uid) if uid is not None else None
    if group is not None:
        group.set_collapsed(True)


def hide():
    """Sélectionne un calque de Krita, sauf si l'utilisateur est dans Painter. Simple confort : jamais d'erreur."""
    if QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive:
        return
    try:
        if not sp.project.is_open() or sp.project.is_busy():
            return
        if _saved and _find_node(_saved["layer"]) is None:
            restore()  # calque supprimé par un envoi : repartir de la vraie sélection
        ours = [int(entry["layer"]) for entry in _stored_layers().values() if entry.get("layer") is not None]
        nodes = _selected()
        uids = [int(n.uid()) for n in nodes]
        if not ours or (len(uids) == 1 and uids[0] in ours):
            return
        before = {"project": str(sp.project.get_uuid()), "nodes": uids, "type": _selection_type(nodes)}
        for uid in reversed(ours):
            layer = _find_node(uid)
            if layer is None:
                continue
            group = _collapsed_group(layer)
            try:
                sp.layerstack.set_selected_nodes([layer])
            except ValueError:
                continue  # calque d'un autre texture set
            _saved.clear()
            _saved.update(before, layer=uid, group=group)
            return
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.warning("[Krita Bridge] Could not hide the Painter brush: {}".format(exc))


def restore():
    """Remet la sélection d'origine, sauf si elle a changé entre-temps."""
    if not _saved:
        return
    saved = dict(_saved)
    _saved.clear()
    try:
        if not sp.project.is_open() or str(sp.project.get_uuid()) != saved["project"]:
            return
        # Calque de Krita supprimé entre-temps : Painter en a choisi un autre, pas l'utilisateur.
        if (_find_node(saved["layer"]) is not None
                and [int(n.uid()) for n in _selected()] != [saved["layer"]]):
            return
        nodes = [n for n in map(_find_node, saved["nodes"]) if n is not None]
        if nodes:
            sp.layerstack.set_selected_nodes(nodes)
            if len(nodes) == 1 and saved["type"] is not None:
                sp.layerstack.set_selection_type(nodes[0], saved["type"])
        _collapse(saved.get("group"))
    except Exception as exc:  # pylint: disable=broad-except
        sp.logging.warning("[Krita Bridge] Could not restore the layer selection: {}".format(exc))
