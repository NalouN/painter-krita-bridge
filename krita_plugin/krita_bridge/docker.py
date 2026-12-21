"""Panneau Krita : renvoie le paint over (tous les calques hors références) vers Substance 3D Painter."""
import json
import os
import socket
import time

from krita import DockWidget, Extension, Krita
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QCheckBox, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .texts import tr

SETTINGS_GROUP = "krita_bridge"
TIMEOUT_S = 600  # une projection 3D par mode de fusion : quelques dizaines de secondes chacune

_dockers = []

# Pour les sessions créées avant que Painter n'écrive "reference_layers" dans session.json.
DEFAULT_REFERENCES = {
    "uv": ("UV Guide", "Base Color (Painter)"),
    "view": ("Maillage (arêtes visibles)", "Contrôle alignement", "Vue 3D (Painter)"),
}
UV_BASE_LAYER = "Base Color (Painter)"  # référence gardée visible à l'envoi en mode UV


class BridgeError(Exception):
    pass


def _auto_send_enabled():
    return Krita.instance().readSetting(SETTINGS_GROUP, "auto_send", "true") == "true"


def _set_auto_send(enabled):
    Krita.instance().writeSetting(SETTINGS_GROUP, "auto_send", "true" if enabled else "false")


def _session_for(doc):
    if doc is None or not doc.fileName():
        return None, None
    session_dir = os.path.dirname(os.path.abspath(doc.fileName()))
    path = os.path.join(session_dir, "session.json")
    if not os.path.isfile(path):
        return None, None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f), session_dir


def _send_message(port, message):
    with socket.create_connection(("127.0.0.1", int(port)), timeout=TIMEOUT_S) as sock:
        sock.sendall((json.dumps(message) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        raise BridgeError(tr("Painter did not answer."))
    reply = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
    if not reply.get("ok"):
        raise BridgeError(reply.get("message", tr("Unknown error in Painter.")))
    return reply.get("message", "OK")


def _walk(nodes, parent_visible=True):
    """Parcourt toute la pile de calques : (calque, visible en tenant compte des groupes parents)."""
    for node in nodes:
        visible = parent_visible and node.visible()
        yield node, visible
        yield from _walk(node.childNodes(), visible)


def _is_reference(name, references):
    # startswith : une référence dupliquée par Krita (« ... Copy ») reste une référence.
    return any(name == ref or name.startswith(ref + " ") for ref in references)


def _bgra_image(raw, width, height):
    """QImage indépendante à partir des pixels BGRA 8 bits de Krita (= QImage.Format_ARGB32)."""
    data = bytes(raw)
    if len(data) != width * height * 4:
        raise BridgeError(tr("Unexpected pixel data ({} bytes).").format(len(data)))
    return QImage(data, width, height, width * 4, QImage.Format_ARGB32).copy()


def _coverage_mask(layers, width, height):
    """Masque (niveaux de gris) blanc là où au moins un des calques a un pixel, noir ailleurs.

    Se base sur les pixels propres de chaque calque : un calque en mode Color ou Multiply compte
    là où il est peint, même si son effet dépend de ce qu'il y a dessous."""
    acc = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    acc.fill(Qt.transparent)
    painter = QPainter(acc)
    for node in layers:
        raw = bytes(node.projectionPixelData(0, 0, width, height))
        if len(raw) != width * height * 4:
            continue
        painter.drawImage(0, 0, QImage(raw, width, height, width * 4, QImage.Format_ARGB32))
        del raw
    painter.end()
    alpha = acc.convertToFormat(QImage.Format_Alpha8)
    del acc
    ptr = alpha.constBits()
    ptr.setsize(alpha.byteCount())
    bits = bytes(ptr)
    if not any(bits):
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    # Seuil : alpha > 0 -> opaque. Table de couleurs = seuillage fait en C++, rapide même en 8K.
    index = QImage(bits, width, height, alpha.bytesPerLine(), QImage.Format_Indexed8)
    index.setColorTable([0xFF000000] + [0xFFFFFFFF] * 255)
    return index.convertToFormat(QImage.Format_Grayscale8)


def _is_empty(image):
    probe = image.convertToFormat(QImage.Format_Alpha8)
    ptr = probe.constBits()
    ptr.setsize(probe.byteCount())
    return not any(bytes(ptr))


def _units(nodes, is_reference, opacity=1.0):
    """Éléments à fusionner, de bas en haut : ``(calque, mode de fusion, opacité)``.

    Un groupe pass-through est traversé (ses calques agissent sur ce qui est dessous) ; un groupe
    isolé compte comme un seul calque, avec son propre mode."""
    for node in nodes:
        if not node.visible() or is_reference(node):
            continue
        own = opacity * node.opacity() / 255.0
        if node.type() == "grouplayer" and node.passThroughMode():
            yield from _units(node.childNodes(), is_reference, own)
        else:
            yield node, node.blendingMode(), own


def _blend_passes(units, width, height):
    """Images ``[(mode Krita, QImage)]`` de bas en haut : une par calque ayant un mode de fusion,
    les calques Normal qui se suivent étant réunis. Les calques vides sont ignorés."""
    passes = []
    for node, mode, opacity in units:
        # projectionPixelData : masques et contenu du groupe compris, sans l'opacité du calque.
        image = _bgra_image(node.projectionPixelData(0, 0, width, height), width, height)
        if opacity <= 0 or _is_empty(image):
            continue
        merge = mode == "normal" and passes and passes[-1][0] == "normal"
        if merge or opacity < 1.0:
            if merge:
                target = passes.pop()[1].convertToFormat(QImage.Format_ARGB32_Premultiplied)
            else:
                target = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
                target.fill(Qt.transparent)
            painter = QPainter(target)
            painter.setOpacity(opacity)
            painter.drawImage(0, 0, image)
            painter.end()
            image = target.convertToFormat(QImage.Format_ARGB32)
        passes.append((mode, image))
    if not passes:
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    return passes


def _export_images(doc, session, width, height):
    """(images, masque, remarque) à envoyer à Painter. ``images`` : ``[(mode de fusion, QImage)]`` ;
    masque = None en vue 3D (l'alpha de chaque image sert de masque).

    - Mode UV : ce que tu vois dans Krita (Base Color de référence + tes calques, avec leurs modes
      de fusion), guides masqués, limité à la zone couverte par tes calques. Un calque en mode
      Color recolore donc bien la texture.
    - Mode vue 3D : tes calques seuls sur fond transparent (la capture contient l'éclairage du
      viewport, elle ne doit pas partir dans la texture). Les calques ayant un mode de fusion
      partent séparément : Painter l'applique lui-même sur sa Base Color.

    Les calques de référence sont masqués le temps de la lecture puis réaffichés, même rangés
    dans un groupe ou dupliqués.
    """
    mode = session.get("mode")
    references = tuple(session.get("reference_layers") or DEFAULT_REFERENCES.get(mode, ()))
    keep = (UV_BASE_LAYER,) if mode == "uv" else ()
    nodes = list(_walk(doc.topLevelNodes()))
    refs = [n for n, _ in nodes if _is_reference(n.name(), references)]
    ref_ids = {id(n) for n in refs}
    hidden = [n for n in refs if n.visible() and not _is_reference(n.name(), keep)]
    user = [n for n, vis in nodes if vis and id(n) not in ref_ids and n.type() != "grouplayer"]
    if not user:
        raise BridgeError(tr("No visible layer to send: paint on a layer other than the reference "
                             "layers ({}).").format(", ".join(references)))
    note = ""
    units = []
    if mode != "uv":
        units = list(_units(doc.topLevelNodes(), lambda n: _is_reference(n.name(), references)))
        if all(blend == "normal" for _, blend, _ in units):
            units = []  # aucun mode particulier : l'image composée par Krita suffit
        elif any(n.type() == "filterlayer" for n, _, _ in units):
            units = [u for u in units if u[0].type() != "filterlayer"]
            note = tr(" Filter layers were skipped (not compatible with blending modes in the 3D view).")
    was_modified = doc.modified()
    for node in hidden:
        node.setVisible(False)
    try:
        doc.refreshProjection()
        doc.waitForDone()
        if units:
            return _blend_passes(units, width, height), None, note
        image = _bgra_image(doc.pixelData(0, 0, width, height), width, height)
    finally:
        for node in hidden:
            node.setVisible(True)
        doc.refreshProjection()
        # Masquer / réafficher ne doit pas marquer le document comme modifié (après un Ctrl+S).
        doc.setModified(was_modified)

    if mode == "uv":
        # Couleur pleine (pas de noir hors des traits, sinon il déborde quand Painter
        # redimensionne : liseré sombre) + masque séparé.
        mask = _coverage_mask(user, width, height)
        return [("normal", image.convertToFormat(QImage.Format_RGB32))], mask, note
    if _is_empty(image):
        raise BridgeError(tr("Nothing to send: every layer except the reference layers is empty."))
    return [("normal", image)], None, note


def send_to_painter(doc):
    """Exporte le paint over (voir ``_export_images``) et l'envoie à Painter.
    Renvoie le message de Painter."""
    session, session_dir = _session_for(doc)
    if session is None:
        raise BridgeError(tr("This document was not opened from Substance Painter (session.json not found)."))

    if doc.colorModel() != "RGBA" or doc.colorDepth() != "U8":
        raise BridgeError(tr("The document must stay in 8-bit RGBA (currently: {} {}).").format(
            doc.colorModel(), doc.colorDepth()))

    width, height = doc.width(), doc.height()
    images, mask, note = _export_images(doc, session, width, height)
    stamp = int(time.time() * 1000)
    layers = []
    while images:  # chaque image est libérée dès qu'elle est écrite (256 Mo en 8K)
        blend, image = images.pop(0)
        suffix = "_{}".format(len(layers)) if layers else ""
        out_path = os.path.join(session_dir, "krita_return_{}{}.png".format(stamp, suffix))
        saved = image.save(out_path, "PNG")
        del image
        if not saved:
            raise BridgeError(tr("Could not write {}").format(out_path))
        layers.append({"image": out_path, "blend": blend})
    message = {
        "action": "apply_uv_paintover" if session.get("mode") == "uv" else "apply_view_paintover",
        "session_id": session["session_id"],
        "token": session["token"],
        "image": layers[0]["image"],
    }
    if session.get("mode") != "uv":
        message["layers"] = layers
    if mask is not None:
        mask_path = os.path.join(session_dir, "krita_return_{}_mask.png".format(stamp))
        if not mask.save(mask_path, "PNG"):
            raise BridgeError(tr("Could not write {}").format(mask_path))
        message["mask"] = mask_path

    try:
        return _send_message(session["port"], message) + note
    except OSError as exc:
        raise BridgeError(tr("Could not reach Painter on port {} ({}). Is Painter open with the plugin "
                             "enabled?").format(session["port"], exc))


def _report(text, error=False):
    for docker in list(_dockers):
        try:
            docker.set_status(text)
        except RuntimeError:
            _dockers.remove(docker)
    if error and not _dockers:
        QMessageBox.warning(None, "Krita Bridge", text)


def _send_active_document():
    doc = Krita.instance().activeDocument()
    _report(tr("Sending to Painter..."))
    try:
        _report(send_to_painter(doc))
    except Exception as exc:  # pylint: disable=broad-except
        _report(str(exc), error=True)


class KritaBridgeExtension(Extension):
    def setup(self):
        notifier = Krita.instance().notifier()
        notifier.setActive(True)
        notifier.imageSaved.connect(self._on_image_saved)

    def createActions(self, window):
        action = window.createAction("krita_bridge_send", tr("Send to Substance Painter"), "tools/scripts")
        action.triggered.connect(_send_active_document)

    def _on_image_saved(self, filename):
        if not _auto_send_enabled():
            return
        target = os.path.normcase(os.path.abspath(filename))
        for doc in Krita.instance().documents():
            if doc.fileName() and os.path.normcase(os.path.abspath(doc.fileName())) == target:
                if _session_for(doc)[0] is None:
                    return
                _report(tr("Save detected, sending to Painter..."))
                try:
                    _report(send_to_painter(doc))
                except Exception as exc:  # pylint: disable=broad-except
                    _report(str(exc), error=True)
                return


class KritaBridgeDocker(DockWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Krita Bridge")
        widget = QWidget(self)
        layout = QVBoxLayout(widget)

        self.send_button = QPushButton(tr("Send to Painter"))
        self.send_button.clicked.connect(_send_active_document)
        self.auto_check = QCheckBox(tr("Send automatically on every save (Ctrl+S)"))
        self.auto_check.setChecked(_auto_send_enabled())
        self.auto_check.toggled.connect(_set_auto_send)
        self.status = QLabel(tr("Paint on any layer: everything is sent except the reference layers."))
        self.status.setWordWrap(True)

        layout.addWidget(self.send_button)
        layout.addWidget(self.auto_check)
        layout.addWidget(self.status)
        layout.addStretch(1)
        self.setWidget(widget)
        _dockers.append(self)

    def set_status(self, text):
        self.status.setText(text)
        self.status.repaint()  # l'envoi bloque Krita : afficher le statut tout de suite

    def _show_first_time(self):
        """Affiche le panneau à la première session, une seule fois : s'il est fermé, il le reste."""
        app = Krita.instance()
        if app.readSetting(SETTINGS_GROUP, "docker_shown", "false") != "true":
            app.writeSetting(SETTINGS_GROUP, "docker_shown", "true")
            self.setVisible(True)
            self.raise_()

    def canvasChanged(self, canvas):
        session, _ = _session_for(Krita.instance().activeDocument())
        self.send_button.setEnabled(session is not None)
        if session is not None:
            self._show_first_time()
            if session.get("mode") == "view":
                self.status.setText(tr("Painter session: 3D view"))
            else:
                self.status.setText(tr("Painter session: UVs of '{}'").format(session.get("texture_set", "?")))
