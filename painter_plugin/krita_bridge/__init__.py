"""Krita Bridge : paint over Substance 3D Painter <-> Krita.

Ajoute un panneau "Krita Bridge" (menu Window > Views) avec :
  - UV Paint Over : ouvre un canal (Base Color, Roughness, Normal) + les UV dans Krita, et le renvoie en fill layer.
  - Paintover material, Roughness from Base Color : calques calculés par Painter (sans Krita).
  - Normal from Base Color : calcule un relief à partir de la Base Color et des maps bakées (sans Krita).
  - Apply a mirror : remet un paint over de la vue 3D de l'autre côté du modèle.
  - 3D View Paint Over : capture la vue 3D, et reprojette le paint over dans les UV.
"""
import html
import itertools
import os
import time
import traceback

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDockWidget, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget)

import substance_painter as sp

from . import (background, brush_cursor, cleanup, generators, icons, mirror, normal_from_color, panel_style, storage, uv_paintover,
               view_paintover)
from .bridge_server import BridgeServer
from .panel_style import COLOR_ICON, COLOR_MUTED, COLOR_OK, COLOR_WARNING, GENERATE_BUTTON, PAINT_BUTTON
from .texts import tr
from .updates import DOWNLOAD_PAGE, UpdateChecker
from .version import VERSION

KRITA_CANDIDATES = [
    r"C:\Program Files\Krita (x64)\bin\krita.exe",
    r"C:\Program Files\Krita (x86)\bin\krita.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Krita (x64)\bin\krita.exe"),
]

UV_RESOLUTIONS = [("Texture set", 0), ("2K", 2048), ("4K", 4096), ("8K", 8192)]
DEFAULT_UV_RESOLUTION = 8192
VIEW_DOCUMENTS = 5  # documents vue 3D proposés à la réouverture
MIRROR_DOCUMENTS, MIRROR_FOLDERS = 12, 8  # paint over et dossiers proposés par « Appliquer un miroir »

# Messages qui modifient le projet : ils attendent la fin d'un enregistrement.
PAINT_ACTIONS = ("apply_uv_paintover", "apply_view_paintover", "live_uv_paintover", "live_view_paintover")

GEAR_BUTTON = """
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 3px; }
QToolButton:hover, QToolButton:checked { background: rgba(255, 255, 255, 25); }
QToolButton:focus { border-color: #5fd3c7; }
"""

_state = {"dock": None, "widget": None, "server": None}


def _settings():
    return QSettings("KritaBridge", "SubstancePainter")


def _default_krita_path():
    saved = _settings().value("krita_path", "")
    if saved and os.path.isfile(saved):
        return saved
    for path in KRITA_CANDIDATES:
        if os.path.isfile(path):
            return path
    return saved or ""


def _error_text(exc):
    """Message pour Krita ; le détail va dans le log."""
    if isinstance(exc, uv_paintover.BridgeError):
        sp.logging.warning("[Krita Bridge] {}".format(exc))
        return str(exc)
    sp.logging.error("[Krita Bridge] Unexpected error:\n{}".format(
        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))))
    return tr("Painter error: {}").format(exc)


_receiving = []  # envois normaux de Krita en cours


def _show_status(text, color=COLOR_OK, message="", detail=""):
    """État dans le panneau, affiché tout de suite : la suite peut figer Painter."""
    widget = _state["widget"]
    if widget is None:
        return
    try:
        widget.set_status(text, color, message, detail)
        widget.layout().activate()
        widget.repaint()
    except RuntimeError:
        pass  # panneau fermé entre-temps


def _show_received(exc=None, detail=""):
    if _receiving:
        return  # un envoi plus récent est encore en cours
    if exc is None:
        _show_status(tr("Received from Krita at {}").format(time.strftime("%H:%M")), detail=detail)
    else:
        text = str(exc) if isinstance(exc, uv_paintover.BridgeError) else tr("Error: {}").format(exc)
        _show_status(tr("Receiving failed at {}").format(time.strftime("%H:%M")), COLOR_WARNING, text)


def _receive(message, handle, reply, status):
    """Traite un envoi normal, en affichant son avancement. ``handle(message, done)`` appelle ``done(texte, erreur)``."""
    _receiving.append(message)
    uv_paintover.deferred_sends.clear()  # Painter oublie les envois en attente si le projet se ferme
    _show_status(status, COLOR_WARNING)

    def done(text, exc):
        _receiving[:] = [other for other in _receiving if other is not message]
        reply(exc is None, text if exc is None else _error_text(exc))
        # Pas is_busy() : Painter recalcule aussi ses textures juste après un envoi appliqué.
        if exc is None and uv_paintover.deferred_sends:
            if not _receiving:
                _show_status(tr("Received, waiting for Painter..."), COLOR_WARNING, detail=text)
        else:
            _show_received(exc, text or "")

    try:
        handle(message, done)
    except Exception as exc:  # pylint: disable=broad-except
        done(None, exc)


def _handle_message(message, reply):
    action = message.get("action")
    if action == "ping":
        reply(True, tr("Painter is connected."))
        return
    if action in PAINT_ACTIONS:
        uv_paintover.when_unlocked(lambda: _dispatch(action, message, reply))
    else:
        _dispatch(action, message, reply)


def _dispatch(action, message, reply):
    # Ces actions répondent plus tard : les images sont préparées dans un thread.
    if action == "apply_uv_paintover":
        _receive(message, uv_paintover.handle_return, reply, tr("Receiving from Krita..."))
        return
    if action == "apply_view_paintover":
        _receive(message, view_paintover.handle_return, reply, tr("Received, projecting onto the model..."))
        return
    if action in ("live_uv_paintover", "live_view_paintover"):
        def answer(text, exc):
            brush_cursor.hide()  # la vue de Painter est peut-être affichée dans Krita
            reply(exc is None, text if exc is None else _error_text(exc))

        try:
            (uv_paintover if action == "live_uv_paintover" else view_paintover).handle_live(message, answer)
        except Exception as exc:  # pylint: disable=broad-except
            answer(None, exc)
        return
    handlers = {
        "locate_view": view_paintover.locate_view,
        "move_view": view_paintover.move_view,
    }
    if action not in handlers:
        reply(False, tr("Unknown action: {}").format(action))
        return
    try:
        text = handlers[action](message)
        if action == "locate_view":
            brush_cursor.hide()  # la vue de Painter est peut-être affichée dans Krita
    except Exception as exc:  # pylint: disable=broad-except
        reply(False, _error_text(exc))
        return
    reply(True, text)


class ChoiceDialog(QDialog):
    """Question avec un bouton par ligne : ceux de QMessageBox ont une largeur fixe dans Painter, qui coupe leur texte."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle("Krita Bridge")
        self.choice = False  # fenêtre fermée sans choisir
        self.detail = QLabel()
        layout = QVBoxLayout(self)
        for label in (QLabel(title), self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumWidth(400)
            layout.addWidget(label)
            layout.addSpacing(8)

    def add(self, text, choice):
        button = QPushButton(text)
        button.setStyleSheet("max-width: 2000px;")  # passe avant une largeur imposée par le thème de Painter
        button.clicked.connect(lambda: self._choose(choice))
        self.layout().addWidget(button)
        return button

    def _choose(self, choice):
        self.choice = choice
        self.accept()


class BridgeWidget(QWidget):
    def __init__(self, port):
        super().__init__()
        self.setObjectName("KritaBridge")
        self.setWindowTitle("Krita Bridge")
        self._port = port
        # Après les événements en cours : Painter place et dimensionne la fenêtre juste après l'avoir affichée.
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._fit_window)

        self.uv_button = self._button("UV", "uv", PAINT_BUTTON)
        self.uv_button.setToolTip(tr("Opens the chosen channel of the active texture set and its UVs in Krita.\n"
                                     "Paint on any layer in Krita, then press Ctrl+S or click "
                                     "'Send to Painter'."))
        self.uv_button.clicked.connect(self._on_uv)

        channel_row = QGridLayout()
        channel_row.setColumnStretch(1, 1)
        self.channel = self._add_choice(
            channel_row, tr("Channel"), "uv_channel",
            [(channel.label, key) for key, channel in uv_paintover.CHANNELS.items()], uv_paintover.DEFAULT_CHANNEL,
            tr("Channel to paint, in UV and in the 3D view.\n"
               "Roughness: paint in gray. Black is glossy, white is matte.\n"
               "Normal (UV only): choose directions on the sphere of the Krita Bridge panel in Krita."))

        self.view_button = self._button(tr("3D view"), "cube", PAINT_BUTTON)
        self.view_button.setToolTip(tr("Captures the 3D view as displayed and opens it in Krita.\n"
                                       "Painter switches to the 3D view by itself if it is hidden.\n"
                                       "The paint-over is projected onto every visible texture set."))
        self.view_button.clicked.connect(self._on_view)

        self.material_button = self._button(tr("Paintover material"), "brush", GENERATE_BUTTON)
        self.material_button.setToolTip(tr("Adds a hand-painted base to the active texture set: light, shadows and edges from its\n"
                                           "baked maps. Choose a preset and the colors in Properties, then paint over it."))
        self.material_button.clicked.connect(lambda: self._on_generator(self.material_button, generators.add_paintover))

        self.roughness_button = self._button(tr("Roughness from Base Color"), "drop", GENERATE_BUTTON)
        self.roughness_button.setToolTip(tr("Adds a filter to the active texture set that turns its Base Color into Roughness, and follows\n"
                                            "your changes. Adjust it in Properties. Click again to find it."))
        self.roughness_button.clicked.connect(lambda: self._on_generator(self.roughness_button, generators.add_roughness))

        self.normal_button = self._button(tr("Normal from Base Color..."), "relief", GENERATE_BUTTON)
        self.normal_button.setToolTip(tr("Creates relief in the Normal channel of the active texture set, from its Base Color\n"
                                         "and its baked maps. Click again to change it. Krita is not needed."))
        self.normal_button.clicked.connect(self._on_normal)

        self.mirror_button = self._button(tr("Apply a mirror..."), "mirror", GENERATE_BUTTON)
        self.mirror_button.setToolTip(tr("Copies a 3D view paint-over, or a whole folder of them, to the other side of the model.\n"
                                         "Choose it in the list. Click again after new strokes to update the other side."))
        self.mirror_button.clicked.connect(self._on_mirror)

        paint_row = QHBoxLayout()
        paint_row.addWidget(self.uv_button, 1)
        paint_row.addWidget(self.view_button, 1)
        paint_card, paint_layout = panel_style.card(tr("Paint in Krita"))
        paint_layout.addLayout(channel_row)
        paint_layout.addLayout(paint_row)

        generate_card, generate_layout = panel_style.card(tr("Generate in Painter"))
        for button in (self.material_button, self.roughness_button, self.normal_button, self.mirror_button):
            generate_layout.addWidget(button)

        # Message long (erreur) : affiché en entier sous les boutons, caché le reste du temps.
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: {};".format(COLOR_WARNING))
        self.message.hide()

        self.krita_missing = self._build_krita_missing()
        self.settings_box = self._build_settings()
        self.settings_toggle = QToolButton()
        self.settings_toggle.setCheckable(True)
        self.settings_toggle.setIcon(icons.icon("gear", COLOR_MUTED, COLOR_OK))
        self.settings_toggle.setIconSize(QSize(icons.GRID, icons.GRID))
        self.settings_toggle.setStyleSheet(GEAR_BUTTON)
        self.settings_toggle.setToolTip(tr("Settings"))
        self.settings_toggle.setAccessibleName(tr("Settings"))
        self.settings_toggle.clicked.connect(self._show_settings)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.version = QLabel("v" + VERSION)
        self.version.setStyleSheet("color: {};".format(COLOR_MUTED))
        self.version.setOpenExternalLinks(True)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.version)
        footer.addWidget(self.settings_toggle)

        layout = QVBoxLayout(self)
        layout.addWidget(paint_card)
        layout.addWidget(generate_card)
        layout.addWidget(self.message)
        layout.addWidget(self.krita_missing)
        layout.addWidget(self.settings_box)
        layout.addStretch(1)
        layout.addWidget(self._separator())
        layout.addLayout(footer)

        self._show_settings(_settings().value("settings_open", False, type=bool))
        self._check_krita()
        self._updates = UpdateChecker(_settings(), self._show_update, self)
        self._updates.start()

    def _build_krita_missing(self):
        """Affiché seulement si krita.exe est introuvable, pour ne pas avoir à ouvrir les réglages."""
        box = self._container()
        label = QLabel(tr("Krita was not found. Show where it is installed."))
        label.setWordWrap(True)
        label.setStyleSheet("color: {};".format(COLOR_WARNING))
        choose = QPushButton(tr("Choose krita.exe"))
        choose.clicked.connect(self._browse)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label)
        layout.addWidget(choose)
        return box

    def _build_settings(self):
        box = self._container()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)

        self._add_section(grid, "UV")
        self.uv_res = self._add_choice(
            grid, tr("Resolution"), "uv_resolution", UV_RESOLUTIONS, DEFAULT_UV_RESOLUTION,
            tr("Size of the Krita document for UV paint-overs.\n"
               "Painter then scales the layer down to the texture set resolution."))

        self._add_section(grid, tr("3D view"))
        self.view_scale = self._add_choice(
            grid, tr("Scale"), "view_scale", view_paintover.VIEW_SCALES, view_paintover.DEFAULT_VIEW_SCALE,
            tr("Size of the Krita document compared to the viewport.\n"
               "2x or more: you can paint finer than the screen (8K at most)."))
        # Résolution des texture sets pendant la capture (remise comme avant ensuite) : 0 = actuelle.
        size = view_paintover.MAX_TEXTURE_SET_SIZE
        self.capture_res = self._add_choice(
            grid, tr("Texture (capture)"), "capture_resolution", [(tr("Current"), 0), ("4K", size)], size,
            tr("Switches smaller texture sets to this resolution during the capture,\n"
               "then restores their original resolution. You will see the viewport\n"
               "update for a few seconds."))
        largest = view_paintover.MAX_PROJECTION_SIZE
        self.projection = self._add_choice(
            grid, tr("Projection (Ctrl+S)"), "projection_limit", [
                (tr("{}K (sharpest)").format(value // 1024) if value == largest else "{}K".format(value // 1024), value)
                for value in view_paintover.PROJECTION_SIZES], largest,
            tr("Largest size of the image projected onto the model with each Ctrl+S.\n"
               "4K or 2K: Painter receives it several times faster, but you lose detail\n"
               "if you raise the texture set resolution afterwards.\n"
               "Never smaller than the texture set."))

        self.undock = QCheckBox(tr("Undock the 3D view"))
        self.undock.setToolTip(tr("Opens Painter's 3D view in its own window when a document opens in Krita,\n"
                                  "for example to keep it on a second screen."))
        self.undock.setChecked(_settings().value("undock_view", False, type=bool))
        self.undock.toggled.connect(lambda checked: _settings().setValue("undock_view", checked))
        grid.addWidget(self.undock, grid.rowCount(), 0, 1, 2)

        self._add_section(grid, "Krita")
        self.krita_edit = QLineEdit(_default_krita_path())
        self.krita_edit.setPlaceholderText(tr("Path to krita.exe"))
        self.krita_edit.editingFinished.connect(self._save_path)
        browse = QToolButton()
        browse.setText("...")
        browse.setToolTip(tr("Choose krita.exe"))
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.krita_edit, 1)
        path_row.addWidget(browse)
        row = grid.rowCount()
        grid.addWidget(QLabel(tr("Location")), row, 0)
        grid.addLayout(path_row, row, 1)

        self.documents = QPushButton()
        self.documents.setToolTip(tr("Opens the folder of your Krita documents: one folder per paint-over, named by date."))
        self.documents.clicked.connect(self._open_documents)
        grid.addWidget(QLabel(tr("Documents")), row + 1, 0)
        self.clean = QPushButton(tr("Clean up..."))
        self.clean.setToolTip(tr("Frees the space used by old paint-overs. You choose what to delete."))
        self.clean.clicked.connect(self._clean_documents)
        documents_row = QHBoxLayout()
        documents_row.addWidget(self.documents, 1)
        documents_row.addWidget(self.clean)
        grid.addLayout(documents_row, row + 1, 1)
        return box

    @staticmethod
    def _button(text, icon, style):
        button = QPushButton(text)
        button.setIcon(icons.icon(icon, COLOR_ICON))
        button.setIconSize(QSize(icons.GRID, icons.GRID))
        button.setStyleSheet(style)
        return button

    @staticmethod
    def _container():
        """Widget sans fond : par défaut, Painter peint les conteneurs en gris clair."""
        box = QWidget()
        box.setObjectName("KritaBridgeBox")
        box.setStyleSheet("#KritaBridgeBox { background: transparent; }")
        return box

    @staticmethod
    def _separator():
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: rgba(255, 255, 255, 30);")
        return line

    def _add_section(self, grid, title):
        """Titre suivi d'un trait sur la même ligne."""
        label = QLabel(title)
        label.setStyleSheet("color: {};".format(COLOR_MUTED))
        header = QHBoxLayout()
        header.setContentsMargins(0, 6, 0, 0)
        header.setSpacing(8)
        header.addWidget(label)
        header.addWidget(self._separator(), 1)
        grid.addLayout(header, grid.rowCount(), 0, 1, 2)

    def showEvent(self, event):  # pylint: disable=invalid-name
        super().showEvent(event)
        if not event.spontaneous():  # pas au retour d'une fenêtre réduite
            self._fit_timer.start(0)

    def _fit_window(self):
        """Donne à la fenêtre flottante la hauteur de son contenu. Ancré, le panneau suit la mise en page de Painter."""
        parents, dock = [], self.parentWidget()
        while dock is not None and not isinstance(dock, QDockWidget):
            parents.append(dock)
            dock = dock.parentWidget()
        if dock is None or not dock.isFloating() or not self.isVisible():
            return
        layout = self.layout()
        layout.activate()
        for parent in parents + [dock]:  # sinon la fenêtre garde son ancienne hauteur minimale et ne rétrécit pas
            if parent.layout() is not None:
                parent.layout().activate()
        needed = layout.totalHeightForWidth(self.width()) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
        screen = dock.screen().availableGeometry()
        frame = dock.frameGeometry().height() - dock.height()
        height = min(dock.height() - self.height() + needed, screen.height() - frame)
        dock.resize(dock.width(), height)
        # Les réglages ouverts ne doivent pas dépasser en bas de l'écran.
        overflow = dock.frameGeometry().bottom() - screen.bottom()
        if overflow > 0:
            dock.move(dock.x(), max(screen.top(), dock.y() - overflow))

    def _show_settings(self, visible):
        self.settings_box.setVisible(visible)
        self.settings_toggle.setChecked(visible)
        _settings().setValue("settings_open", bool(visible))
        if visible:
            self._show_documents_size()
        self._fit_timer.start(0)

    def _show_documents_size(self):
        self.documents.setText(tr("Open ({})").format(
            cleanup.size_text(storage.folder_size(storage.SESSIONS_ROOT))))

    def _clean_documents(self):
        dialog = None
        try:
            dialog = cleanup.CleanupDialog(self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            freed, recycled, failed = dialog.run()
        except uv_paintover.BridgeError as exc:
            self.set_status(tr("Failed"), COLOR_WARNING, str(exc))
            return
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Cleanup failed: {}".format(traceback.format_exc()))
            self.set_status(tr("Failed"), COLOR_WARNING, tr("Error: {}").format(exc))
            return
        finally:
            if dialog is not None:
                dialog.deleteLater()
        self._show_documents_size()
        done = tr("{} freed, {} document(s) in the Recycle Bin").format(cleanup.size_text(freed), recycled)
        if failed:
            self.set_status(done, COLOR_WARNING, tr("{} item(s) could not be deleted. Close Krita and try again.").format(
                failed))
        else:
            self.set_status(done)

    def _open_documents(self):
        try:
            os.makedirs(storage.SESSIONS_ROOT, exist_ok=True)
            os.startfile(storage.SESSIONS_ROOT)
        except OSError as exc:
            self.set_status(tr("Failed"), COLOR_WARNING, tr("Error: {}").format(exc))

    def _show_update(self, latest):
        self.version.setText('<a href="{}" style="color:{}"><b>(!)</b> {}</a>'.format(
            DOWNLOAD_PAGE, COLOR_WARNING, tr("v{} available").format(latest)))
        self.version.setToolTip(tr("Installed version: v{}").format(VERSION) + "\n" +
                                tr("Click to open the download page. Then close Painter and Krita\n"
                                   "and run Install.bat from the new version."))

    def stop_updates(self):
        self._updates.stop()

    @staticmethod
    def _add_choice(grid, label, key, choices, default, tooltip):
        """Ligne « libellé + liste » dont la valeur est mémorisée dans QSettings sous ``key``."""
        combo = QComboBox()
        for text, value in choices:
            combo.addItem(text, value)
        try:
            index = combo.findData(type(default)(_settings().value(key, default)))
        except (TypeError, ValueError):
            index = -1
        combo.setCurrentIndex(index if index >= 0 else combo.findData(default))
        combo.setToolTip(tooltip)
        combo.currentIndexChanged.connect(lambda _: _settings().setValue(key, combo.currentData()))
        row = grid.rowCount()
        grid.addWidget(QLabel(label), row, 0)
        grid.addWidget(combo, row, 1)
        return combo

    def _save_path(self):
        _settings().setValue("krita_path", self.krita_edit.text().strip())
        self._check_krita()

    def _check_krita(self):
        """Affiche ou retire la demande de krita.exe. Renvoie True si Krita est trouvé."""
        path = self.krita_edit.text().strip()
        self.krita_edit.setToolTip(path)
        found = os.path.isfile(path)
        was_missing = not self.krita_missing.isHidden()
        self.krita_missing.setVisible(not found)
        if not found:
            self.set_status(tr("Setup needed"), COLOR_WARNING)
        elif was_missing or not self.status.text():
            self.set_status(tr("Ready"))
        return found

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose krita.exe"), self.krita_edit.text(),
                                              tr("Krita (krita.exe);;Executables (*.exe)"))
        if path:
            self.krita_edit.setText(path)
            self._save_path()

    def set_status(self, text, color=COLOR_OK, message="", detail=""):
        """``text`` : état court en bas du panneau. ``message`` : texte long sous les boutons."""
        self.status.setText('<span style="color:{}">\u25cf</span> {}'.format(color, html.escape(text)))
        self.status.setToolTip("\n".join(filter(None, [detail, "Port {}".format(self._port)])))
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def _ask_reopen(self, found):
        """Fonction qui ouvre le document choisi, None pour un nouveau document, False pour annuler."""
        view = found["session"]["mode"] == "view"
        box = ChoiceDialog(self, self._document_name(found) if view else
                           tr("'{}' already has a Krita document.").format(found["session"]["texture_set"]))
        mode = view_paintover if view else uv_paintover
        if found["window"] is not None:
            detail = tr("It is open, or opening, in Krita.")
            default = box.add(tr("Show Krita"), uv_paintover.reopen_document)
        elif found["sent"] is not None:
            detail = tr("Your latest strokes were not saved in Krita, but Painter received them.") + " " + (
                tr("Neighboring Normal layers will be merged.") if view else tr("They will be merged into one layer."))
            default = box.add(tr("Recover my strokes"), mode.recover_document)
            if found["saved"] is not None:
                detail += "\n\n" + tr("The document saved on {} has your separate layers, without these strokes. "
                                      "Sending from it would remove them from Painter.").format(self._date(found["saved"]))
                box.add(tr("Open the saved document"), uv_paintover.reopen_document)
        else:
            detail = tr("Last saved: {}").format(self._date(found["saved"]))
            if found["outdated"]:
                detail += "\n\n" + tr("Careful: the layer in Painter contains more recent strokes than this document. "
                                      "Sending from it would replace them.")
            default = box.add(tr("Reopen it"), uv_paintover.reopen_document)
        new = box.add(tr("Start a new one"), None)
        box.add(tr("Cancel"), False)
        box.detail.setText(detail)
        (new if found["outdated"] and found["sent"] is None else default).setDefault(True)
        box.exec()
        return box.choice

    @staticmethod
    def _date(timestamp):
        return time.strftime("%d/%m/%Y %H:%M", time.localtime(timestamp))

    @staticmethod
    def _document_name(found):
        return storage.group_name(found["session"]["session_id"], True)

    def _choose_view(self, found):
        """Document vue 3D à rouvrir, parmi les plus récents : même résultat que ``_ask_reopen``, avec le document."""
        box = ChoiceDialog(self, tr("This project already has 3D view documents."))
        box.detail.setText(tr("The dates match the folder names in Painter's layer stack."))
        for item in found:
            name = self._document_name(item)
            if item["window"] is not None:
                name = tr("{} - open in Krita").format(name)
            elif item["sent"] is not None:
                name = tr("{} - unsaved strokes").format(name)
            box.add(name, item)
        # Le plus courant : peindre sous un autre angle.
        box.add(tr("Start a new one"), None).setDefault(True)
        box.add(tr("Cancel"), False)
        box.exec()
        if not box.choice:
            return box.choice, None
        item = box.choice
        if item["window"] is None and (item["sent"] is not None or item["outdated"]):
            return self._ask_reopen(item), item
        return uv_paintover.reopen_document, item

    def _on_uv(self):
        size = self.uv_res.currentData() or None
        channel_id = self.channel.currentData()
        try:
            found = uv_paintover.existing_document(channel_id)
        except Exception:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Existing document not checked: {}".format(traceback.format_exc()))
            found = None
        open_existing = self._ask_reopen(found) if found is not None else None
        if open_existing is False:
            return

        def start(krita, port, _done):
            if open_existing is not None:
                return open_existing(found, krita, port)
            return uv_paintover.start_uv_paintover(krita, port, size, channel_id)

        self._run(self.uv_button, start)

    def _on_view(self):
        scale = self.view_scale.currentData() or 1
        capture = self.capture_res.currentData() or None
        channel_id = self.channel.currentData()
        try:
            found = list(itertools.islice(uv_paintover.documents("view", channel_id), VIEW_DOCUMENTS))
        except Exception:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Existing documents not checked: {}".format(traceback.format_exc()))
            found = []
        open_existing, document = self._choose_view(found) if found else (None, None)
        if open_existing is False:
            return

        def start(krita, port, done):
            if open_existing is not None:
                return open_existing(document, krita, port)
            return view_paintover.start_view_paintover(krita, port, scale, capture, done, channel_id,
                                                       lambda text: self.set_status(text, COLOR_WARNING))

        self._run(self.view_button, start)

    def _on_generator(self, button, add):
        """Ajoute un calque calculé par Painter. ``add()`` renvoie (état, avertissement)."""
        button.setEnabled(False)
        try:
            text, warning = add()
            self.set_status(text, COLOR_WARNING if warning else COLOR_OK, warning)
        except Exception as exc:  # pylint: disable=broad-except
            self._show_failure(exc)
        finally:
            button.setEnabled(True)

    def _on_normal(self):
        self.normal_button.setEnabled(False)
        self.set_status(tr("Exporting the maps..."), COLOR_WARNING)
        QApplication.processEvents()

        def done(text, exc):
            try:
                if exc is None:
                    self.set_status(text or tr("Ready"), message=uv_paintover.size_hint().strip())
                else:
                    self._show_failure(exc)
                self.normal_button.setEnabled(True)
            except RuntimeError:  # panneau fermé entre-temps
                pass

        try:
            normal_from_color.start(self, lambda text: self.set_status(text, COLOR_WARNING), done)
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc)

    def _choose_mirror(self, found, folders):
        """(paint over ou dossier choisi, ou False ; axe imposé ou None)."""
        box = ChoiceDialog(self, tr("Which paint-over do you want on the other side?"))
        detail = tr("The dates match the folder names in Painter's layer stack.")
        if len(found) > MIRROR_DOCUMENTS:
            detail += "\n" + tr("Only the {} most recent are listed.").format(MIRROR_DOCUMENTS)
        box.detail.setText(detail)
        axis = QComboBox()
        for text, value in ((tr("Automatic"), None), ("X", 0), ("Y", 1), ("Z", 2)):
            axis.addItem(text, value)
        axis.setToolTip(tr("Automatic finds the direction in which both sides of the model look the same.\n"
                           "Choose X, Y or Z if the paint lands on the wrong side."))
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Direction")))
        row.addWidget(axis, 1)
        box.layout().addLayout(row)
        box.layout().addSpacing(8)
        for folder in folders[:MIRROR_FOLDERS]:
            name = tr("{} ({} paint-overs)").format(folder["name"], len(folder["sessions"]))
            button = box.add(tr("{} - update the mirror").format(name) if folder["mirrored"] else name, folder)
            button.setIcon(icons.icon("folder", COLOR_ICON))
        if folders:
            box.layout().addSpacing(8)
        for item in found[:MIRROR_DOCUMENTS]:
            name = self._document_name(item)
            channel_id = uv_paintover.session_channel(item["session"])
            if channel_id != uv_paintover.DEFAULT_CHANNEL:
                name += " - " + uv_paintover.CHANNELS[channel_id].label
            box.add(tr("{} - update the mirror").format(name) if item["mirrored"] else name, item)
        box.add(tr("Cancel"), False).setDefault(True)
        box.exec()
        return box.choice, axis.currentData()

    def _on_mirror(self):
        try:
            found = mirror.paint_overs()
            item, axis = self._choose_mirror(found, mirror.folders(found))
        except Exception as exc:  # pylint: disable=broad-except
            self._show_failure(exc)
            return
        if not item:
            return
        self.mirror_button.setEnabled(False)
        self.set_status(tr("Projecting onto the other side..."), COLOR_WARNING)

        def done(status, exc, finished=True):
            try:
                if exc is None:
                    self.set_status(**status)
                else:
                    self._show_failure(exc)
                self.mirror_button.setEnabled(finished)
            except RuntimeError:  # panneau fermé entre-temps
                pass

        try:
            if "sessions" in item:
                mirror.start_folder(item, axis, done)
            else:
                # En attente de Painter : rendre le bouton, car Painter oublie la suite s'il ferme le projet.
                mirror.start(item["session"], axis, lambda status, exc, _finished=True: done(status, exc))
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc)

    def _show_failure(self, exc):
        if isinstance(exc, MemoryError):
            exc = uv_paintover.BridgeError(
                tr("Not enough memory. Close other programs or lower the texture set resolution, then try again."))
        if isinstance(exc, uv_paintover.BridgeError):
            self.set_status(tr("Failed"), COLOR_WARNING, str(exc))
            sp.logging.warning("[Krita Bridge] {}".format(exc))
        else:
            self.set_status(tr("Failed"), COLOR_WARNING, tr("Error: {}").format(exc))
            sp.logging.error("[Krita Bridge] Unexpected error: {}".format("".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__))))

    def _undock(self):
        """Détache la vue 3D si l'option est cochée. Renvoie le message d'erreur : la session, elle, est bien ouverte."""
        if not self.undock.isChecked():
            return ""
        try:
            view_paintover.undock_view()
        except uv_paintover.BridgeError as exc:
            return str(exc)
        except Exception:  # pylint: disable=broad-except
            sp.logging.error("[Krita Bridge] Undocking failed: {}".format(traceback.format_exc()))
            return view_paintover.UNDOCK_FAILED
        return ""

    def _run(self, button, start):
        """``start(krita, port, done)`` renvoie le chemin du .ora, ou None si la session sera prête
        plus tard (capture différée) : ``done(ora_path, erreur)`` est alors appelé à la fin."""
        self._save_path()
        if not self._check_krita():
            self._browse()
            if not self._check_krita():
                return
        self.set_status(tr("Preparing the session..."), COLOR_WARNING)
        button.setEnabled(False)
        QApplication.processEvents()  # affiche le statut avant les calculs longs

        def done(ora_path, exc):
            try:
                if exc is None:
                    self.set_status(tr("Opened in Krita"), message=self._undock(), detail=os.path.basename(ora_path))
                    self._show_documents_size()
                else:
                    self._show_failure(exc)
                button.setEnabled(True)
            except RuntimeError:  # panneau fermé entre-temps
                pass

        try:
            ora_path = start(self.krita_edit.text().strip(), self._port, done)
        except Exception as exc:  # pylint: disable=broad-except
            done(None, exc)
            return
        if ora_path is not None:
            done(ora_path, None)


def _move_old_sessions():
    try:
        moved, left = storage.move_old_sessions()
    except OSError as exc:
        sp.logging.warning("[Krita Bridge] Old documents not moved: {}".format(exc))
        return
    if moved or left:
        sp.logging.info("[Krita Bridge] Documents moved out of the temporary folder: {} ({} left there).".format(
            moved, left))


def start_plugin():
    _move_old_sessions()
    server = BridgeServer(_handle_message)
    port = server.start()
    widget = BridgeWidget(port)
    _state["server"] = server
    _state["widget"] = widget
    _state["dock"] = sp.ui.add_dock_widget(widget)
    uv_paintover.deferred_listener[:] = [_show_received]
    brush_cursor.start()
    sp.logging.info("[Krita Bridge] Ready, listening on 127.0.0.1:{}".format(port))


def close_plugin():
    brush_cursor.stop()
    view_paintover.cancel_pending_capture()
    background.stop()
    normal_from_color.cleanup()
    uv_paintover.cancel_waiting()
    uv_paintover.deferred_listener.clear()
    _receiving.clear()
    if _state["server"] is not None:
        _state["server"].stop()
    if _state["widget"] is not None:
        _state["widget"].stop_updates()
    if _state["dock"] is not None:
        sp.ui.delete_ui_element(_state["dock"])
    _state.update({"dock": None, "widget": None, "server": None})
