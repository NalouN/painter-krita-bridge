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
from .texts import tr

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
        return True, tr("Painter is connected.")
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
            sp.logging.error("[Krita Bridge] Unexpected error:\n"
                             "{}".format(traceback.format_exc()))
            return False, tr("Painter error: {}").format(exc)
    return False, tr("Unknown action: {}").format(action)


class BridgeWidget(QWidget):
    def __init__(self, port):
        super().__init__()
        self.setObjectName("KritaBridge")
        self.setWindowTitle("Krita Bridge")
        self._port = port

        self.uv_button = QPushButton("UV Paint Over  \u2192  Krita")
        self.uv_button.setToolTip(tr("Opens the active texture set's Base Color and UVs in Krita.\n"
                                     "Paint on any layer in Krita, then press Ctrl+S or click "
                                     "'Send to Painter'."))
        self.uv_button.clicked.connect(self._on_uv)

        self.view_button = QPushButton("3D View Paint Over  \u2192  Krita")
        self.view_button.setToolTip(tr("Captures the 3D view as displayed and opens it in Krita.\n"
                                       "Switch to the 3D view only (no 2D/3D split) before clicking.\n"
                                       "The paint-over is projected onto every visible texture set."))
        self.view_button.clicked.connect(self._on_view)

        self.krita_edit = QLineEdit(_default_krita_path())
        self.krita_edit.setPlaceholderText(tr("Path to krita.exe"))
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
        self.uv_res.setToolTip(tr("Size of the Krita document for UV paint-overs.\n"
                                  "Painter then scales the layer down to the texture set resolution."))
        self.uv_res.currentIndexChanged.connect(
            lambda _: _settings().setValue("uv_resolution", self.uv_res.currentData()))
        res_row = QHBoxLayout()
        res_row.addWidget(QLabel(tr("UV resolution:")))
        res_row.addWidget(self.uv_res, 1)
        layout.addLayout(res_row)

        self.view_scale = QComboBox()
        for label, value in view_paintover.VIEW_SCALES:
            self.view_scale.addItem(label, value)
        saved = int(_settings().value("view_scale", view_paintover.DEFAULT_VIEW_SCALE))
        index = self.view_scale.findData(saved)
        self.view_scale.setCurrentIndex(
            index if index >= 0 else self.view_scale.findData(view_paintover.DEFAULT_VIEW_SCALE))
        self.view_scale.setToolTip(tr("Size of the Krita document compared to the viewport.\n"
                                      "2x or more: you can paint finer than the screen (8K at most)."))
        self.view_scale.currentIndexChanged.connect(
            lambda _: _settings().setValue("view_scale", self.view_scale.currentData()))
        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel(tr("3D view scale:")))
        scale_row.addWidget(self.view_scale, 1)
        layout.addLayout(scale_row)

        # Résolution des texture sets pendant la capture (remise comme avant ensuite) : 0 = actuelle.
        # 4K est le maximum de Painter pour un texture set.
        self.capture_res = QComboBox()
        for label, value in [(tr("Current"), 0), ("4K", 4096)]:
            self.capture_res.addItem(label, value)
        saved = int(_settings().value("capture_resolution", 4096))
        index = self.capture_res.findData(saved)
        self.capture_res.setCurrentIndex(index if index >= 0 else 1)
        self.capture_res.setToolTip(tr("Switches smaller texture sets to this resolution during the "
                                       "capture,\n"
                                       "then restores their original resolution. You will see the "
                                       "viewport\n"
                                       "update for a few seconds."))
        self.capture_res.currentIndexChanged.connect(
            lambda _: _settings().setValue("capture_resolution", self.capture_res.currentData()))
        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel(tr("Texture during capture:")))
        cap_row.addWidget(self.capture_res, 1)
        layout.addLayout(cap_row)

        layout.addWidget(QLabel(tr("Krita:")))
        layout.addLayout(path_row)
        layout.addWidget(self.status)
        layout.addStretch(1)

    def _save_path(self):
        _settings().setValue("krita_path", self.krita_edit.text().strip())

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose krita.exe"), self.krita_edit.text(),
                                              tr("Krita (krita.exe);;Executables (*.exe)"))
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
        self.set_status(tr("Preparing the session..."))
        button.setEnabled(False)
        QApplication.processEvents()  # affiche le statut avant les calculs longs

        def done(ora_path, exc):
            try:
                if exc is None:
                    self.set_status(tr("Opened in Krita:\n"
                                       "{}").format(os.path.basename(ora_path)))
                elif isinstance(exc, uv_paintover.BridgeError):
                    self.set_status(str(exc))
                    sp.logging.warning("[Krita Bridge] {}".format(exc))
                else:
                    self.set_status(tr("Error: {}").format(exc))
                    sp.logging.error("[Krita Bridge] Unexpected error: {}".format("".join(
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
            self.set_status(tr("Switching textures to high resolution for the capture..."))
            return
        done(ora_path, None)


def start_plugin():
    server = BridgeServer(_handle_message)
    port = server.start()
    widget = BridgeWidget(port)
    _state["server"] = server
    _state["widget"] = widget
    _state["dock"] = sp.ui.add_dock_widget(widget)
    sp.logging.info("[Krita Bridge] Ready, listening on 127.0.0.1:{}".format(port))


def close_plugin():
    view_paintover.cancel_pending_capture()
    if _state["server"] is not None:
        _state["server"].stop()
    if _state["dock"] is not None:
        sp.ui.delete_ui_element(_state["dock"])
    _state.update({"dock": None, "widget": None, "server": None})
