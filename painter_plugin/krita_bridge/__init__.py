"""Krita Bridge : paint over Substance 3D Painter <-> Krita.

Ajoute un panneau "Krita Bridge" (menu Window > Views) avec :
  - UV Paint Over : ouvre la Base Color + les UV dans Krita, et la renvoie en fill layer.
  - 3D View Paint Over : capture la vue 3D, et reprojette le paint over dans les UV.
"""
import os
import traceback

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

import substance_painter as sp

from . import uv_paintover, view_paintover
from .bridge_server import BridgeServer

KRITA_CANDIDATES = [
    r"C:\Program Files\Krita (x64)\bin\krita.exe",
    r"C:\Program Files\Krita (x86)\bin\krita.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Krita (x64)\bin\krita.exe"),
]

UV_RESOLUTIONS = [("Texture set", 0), ("2K", 2048), ("4K", 4096), ("8K", 8192)]
DEFAULT_UV_RESOLUTION = 8192

_state = {"dock": None, "widget": None, "server": None}


def _settings():
    return QSettings("KritaBridge", "SubstancePainter")


def _default_krita_path():
    saved = _settings().value("krita_path", "")
    if saved:
        return saved
    for path in KRITA_CANDIDATES:
        if os.path.isfile(path):
            return path
    return ""


def _handle_message(message):
    action = message.get("action")
    if action == "ping":
        return True, "Painter est connecté."
    handlers = {
        "apply_uv_paintover": uv_paintover.handle_return,
        "apply_view_paintover": view_paintover.handle_return,
    }
    if action in handlers:
        try:
            return True, handlers[action](message)
        except uv_paintover.BridgeError as exc:
            sp.logging.warning("[Krita Bridge] {}".format(exc))
            return False, str(exc)
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Erreur inattendue :\n{}".format(traceback.format_exc()))
            return False, "Erreur Painter : {}".format(exc)
    return False, "Action inconnue : {}".format(action)


class BridgeWidget(QWidget):
    def __init__(self, port):
        super().__init__()
        self.setObjectName("KritaBridge")
        self.setWindowTitle("Krita Bridge")
        self._port = port

        self.uv_button = QPushButton("UV Paint Over  \u2192  Krita")
        self.uv_button.setToolTip("Ouvre la Base Color du texture set actif et ses UV dans Krita.\n"
                                  "Dans Krita, peins dans le groupe 'PaintOver' puis clique "
                                  "'Envoyer vers Painter'.")
        self.uv_button.clicked.connect(self._on_uv)

        self.view_button = QPushButton("3D View Paint Over  \u2192  Krita")
        self.view_button.setToolTip("Capture la vue 3D telle qu'elle est affichée et l'ouvre dans Krita.\n"
                                    "Passe en vue 3D seule (pas de split 2D/3D) avant de cliquer.\n"
                                    "Le paint over est reprojeté sur tous les texture sets visibles.")
        self.view_button.clicked.connect(self._on_view)

        self.krita_edit = QLineEdit(_default_krita_path())
        self.krita_edit.setPlaceholderText("Chemin vers krita.exe")
        self.krita_edit.editingFinished.connect(self._save_path)
        browse = QToolButton()
        browse.setText("...")
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.krita_edit)
        path_row.addWidget(browse)

        self.status = QLabel("Port {}".format(port))
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.uv_button)
        layout.addWidget(self.view_button)
        self.uv_res = QComboBox()
        for label, value in UV_RESOLUTIONS:
            self.uv_res.addItem(label, value)
        saved = int(_settings().value("uv_resolution", DEFAULT_UV_RESOLUTION))
        index = self.uv_res.findData(saved)
        self.uv_res.setCurrentIndex(index if index >= 0 else self.uv_res.findData(DEFAULT_UV_RESOLUTION))
        self.uv_res.setToolTip("Taille du document Krita pour le paint over UV.\n"
                               "Painter réduit ensuite le calque à la résolution du texture set.")
        self.uv_res.currentIndexChanged.connect(
            lambda _: _settings().setValue("uv_resolution", self.uv_res.currentData()))
        res_row = QHBoxLayout()
        res_row.addWidget(QLabel("Résolution UV :"))
        res_row.addWidget(self.uv_res, 1)
        layout.addLayout(res_row)

        self.view_scale = QComboBox()
        for label, value in view_paintover.VIEW_SCALES:
            self.view_scale.addItem(label, value)
        saved = int(_settings().value("view_scale", view_paintover.DEFAULT_VIEW_SCALE))
        index = self.view_scale.findData(saved)
        self.view_scale.setCurrentIndex(
            index if index >= 0 else self.view_scale.findData(view_paintover.DEFAULT_VIEW_SCALE))
        self.view_scale.setToolTip("Agrandissement du document Krita par rapport au viewport.\n"
                                   "2x ou plus : tu peins plus fin que l'écran (limité à 8K).")
        self.view_scale.currentIndexChanged.connect(
            lambda _: _settings().setValue("view_scale", self.view_scale.currentData()))
        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel("Échelle vue 3D :"))
        scale_row.addWidget(self.view_scale, 1)
        layout.addLayout(scale_row)

        # Résolution des texture sets pendant la capture (remise comme avant ensuite) : 0 = actuelle.
        # 4K est le maximum de Painter pour un texture set.
        self.capture_res = QComboBox()
        for label, value in [("Actuelle", 0), ("4K", 4096)]:
            self.capture_res.addItem(label, value)
        saved = int(_settings().value("capture_resolution", 4096))
        index = self.capture_res.findData(saved)
        self.capture_res.setCurrentIndex(index if index >= 0 else 1)
        self.capture_res.setToolTip("Passe les texture sets plus petits à cette résolution le temps de la capture,\n"
                                    "puis remet leur résolution d'origine. Le viewport se recalcule sous tes yeux\n"
                                    "pendant quelques secondes.")
        self.capture_res.currentIndexChanged.connect(
            lambda _: _settings().setValue("capture_resolution", self.capture_res.currentData()))
        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel("Texture pendant la capture :"))
        cap_row.addWidget(self.capture_res, 1)
        layout.addLayout(cap_row)

        layout.addWidget(QLabel("Krita :"))
        layout.addLayout(path_row)
        layout.addWidget(self.status)
        layout.addStretch(1)

    def _save_path(self):
        _settings().setValue("krita_path", self.krita_edit.text().strip())

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir krita.exe", self.krita_edit.text(),
                                              "Krita (krita.exe);;Exécutables (*.exe)")
        if path:
            self.krita_edit.setText(path)
            self._save_path()

    def set_status(self, text):
        self.status.setText(text)

    def _on_uv(self):
        size = self.uv_res.currentData() or None
        self._run(self.uv_button,
                  lambda krita, port, done: uv_paintover.start_uv_paintover(krita, port, size))

    def _on_view(self):
        scale = self.view_scale.currentData() or 1
        capture = self.capture_res.currentData() or None
        self._run(self.view_button,
                  lambda krita, port, done: view_paintover.start_view_paintover(
                      krita, port, scale, capture, on_done=done))

    def _run(self, button, start):
        """``start(krita, port, done)`` renvoie le chemin du .ora, ou None si la session sera prête
        plus tard (capture différée) : ``done(ora_path, erreur)`` est alors appelé à la fin."""
        self._save_path()
        self.set_status("Préparation de la session...")
        button.setEnabled(False)
        QApplication.processEvents()  # affiche le statut avant les calculs longs

        def done(ora_path, exc):
            try:
                if exc is None:
                    self.set_status("Ouvert dans Krita :\n{}".format(os.path.basename(ora_path)))
                elif isinstance(exc, uv_paintover.BridgeError):
                    self.set_status(str(exc))
                    sp.logging.warning("[Krita Bridge] {}".format(exc))
                else:
                    self.set_status("Erreur : {}".format(exc))
                    sp.logging.error("[Krita Bridge] Erreur inattendue : {}".format("".join(
                        traceback.format_exception(type(exc), exc, exc.__traceback__))))
                button.setEnabled(True)
            except RuntimeError:  # panneau fermé entre-temps
                pass

        try:
            ora_path = start(self.krita_edit.text().strip(), self._port, done)
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc)
            return
        if ora_path is None:
            self.set_status("Texture en haute résolution le temps de la capture...")
            return
        done(ora_path, None)


def start_plugin():
    server = BridgeServer(_handle_message)
    port = server.start()
    widget = BridgeWidget(port)
    _state["server"] = server
    _state["widget"] = widget
    _state["dock"] = sp.ui.add_dock_widget(widget)
    sp.logging.info("[Krita Bridge] Prêt, écoute sur 127.0.0.1:{}".format(port))


def close_plugin():
    view_paintover.cancel_pending_capture()
    if _state["server"] is not None:
        _state["server"].stop()
    if _state["dock"] is not None:
        sp.ui.delete_ui_element(_state["dock"])
    _state.update({"dock": None, "widget": None, "server": None})
