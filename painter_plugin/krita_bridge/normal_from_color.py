"""Bouton « Normal depuis la Base Color » : relief calculé à partir de la Base Color et des maps bakées, dans un fill
layer du canal Normal. Le calcul est dans ``normal_map.py`` ; Krita n'est pas utilisé.

La normal bakée n'est jamais mise dans le calque : Painter l'ajoute déjà lui-même au canal Normal."""
import math
import os
import shutil
import tempfile
import time

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QAbstractSpinBox, QButtonGroup, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSlider, QSpinBox, QVBoxLayout)

import substance_painter as sp

from . import background, panel_style, uv_paintover
from .relief_view import ReliefView
from .texts import tr
from .uv_paintover import METADATA_CONTEXT, BridgeError

LAYER_NAME = "Normal from Base Color"
MAX_SIZE = 4096  # au-delà, le calcul prendrait plusieurs Go de mémoire
PREVIEW_SIZE = 1024  # taille de calcul de l'aperçu
SHARP_SIZE = 2048  # taille intermédiaire, quand la pleine résolution serait inutile ou trop longue
REFINE_ABOVE = 1.25  # pixels d'écran par pixel d'image à partir desquels la partie visible est recalculée en plus grand
REFINE_DELAY_MS = 250  # attend la fin du geste
MAX_REFINED = SHARP_SIZE * SHARP_SIZE  # pixels recalculés au plus : au-delà, il faudrait attendre plusieurs secondes
BUSY_MESSAGE_MS = 300
MODEL_POLL_MS = 50  # attente quand Painter calcule encore le modèle
BUSY_POLL_MS = 200
# Maps bakées utiles : nom dans ``MeshMapUsage`` -> (nom dans un preset d'export, canaux).
MESH_MAPS = {"AO": ("ambient_occlusion", "L"), "Curvature": ("curvature", "L"),
             "WorldSpaceNormal": ("world_space_normals", "RGB"), "Normal": ("normal_base", "RGB")}

DEFAULTS = {"strength": 40, "detail": 12, "noise": 0, "softness": 0, "edges": 20, "cavities": 20}
PRESETS = {
    "default": DEFAULTS,
    "subtle": {"strength": 20, "detail": 8, "noise": 20, "softness": 20, "edges": 10, "cavities": 10},
    "wood": {"strength": 55, "detail": 16, "noise": 10, "softness": 10, "edges": 15, "cavities": 25},
    "metal": {"strength": 45, "detail": 4, "noise": 25, "softness": 0, "edges": 35, "cavities": 15},
    "cloth": {"strength": 35, "detail": 6, "noise": 5, "softness": 35, "edges": 5, "cavities": 20},
}
CHECKS = {"invert": False, "unshade": True}

_folders = []  # dossiers temporaires en cours d'utilisation
_folders_to_delete = []
_dialogs = []  # fenêtre ouverte
_previews = []  # ``ModelPreview`` en cours


def cleanup():
    """À l'arrêt du plugin, une fois le calcul fini : son résultat est abandonné."""
    while _dialogs:
        _dialogs.pop().reject()
    while _previews:
        _previews.pop().stop()
    while _folders:
        _folders_to_delete.append(_folders.pop())
    if background.stopping():
        _delete_folders()
    else:  # un calcul abandonné peut encore lire une image, que Windows refuse alors de supprimer
        background.run(_delete_folders, lambda _result, _error: None)


def _delete_folders():
    while _folders_to_delete:
        shutil.rmtree(_folders_to_delete.pop(), ignore_errors=True)


def _export_maps(texture_set, root_path, folder, size):
    """Exporte la Base Color et les maps bakées disponibles : ``{nom: chemin}``."""
    wanted = {"BaseColor": ("documentMap", "basecolor", "RGB")}
    for usage, (name, channels) in MESH_MAPS.items():
        if texture_set.get_mesh_map_resource(getattr(sp.textureset.MeshMapUsage, usage)) is not None:
            wanted[usage] = ("meshMap", name, channels)
    maps = [{"fileName": usage, "parameters": {"fileFormat": "png", "bitDepth": "8", "dithering": False},
             "channels": [{"destChannel": c, "srcChannel": c, "srcMapType": kind, "srcMapName": name} for c in channels]}
            for usage, (kind, name, channels) in wanted.items()]
    result = sp.export.export_project_textures({
        "exportPath": folder,
        "exportShaderParams": False,
        "defaultExportPreset": "KritaBridge_normal",
        "exportPresets": [{"name": "KritaBridge_normal", "maps": maps}],
        "exportList": [{"rootPath": root_path}],
        "exportParameters": [{"parameters": uv_paintover._export_parameters(size)}],
    })
    if result.status != sp.export.ExportStatus.Success:
        raise BridgeError(tr("{} export failed: {}").format("Base Color", result.message))
    paths = {usage: os.path.join(folder, usage + ".png") for usage in wanted}
    paths = {usage: path for usage, path in paths.items() if os.path.isfile(path)}
    if "BaseColor" not in paths:
        raise BridgeError(tr("The {} export produced no file.").format("Base Color"))
    return paths


class Maps:
    """Images exportées, prêtes pour le calcul. Sans l'API de Painter : utilisable dans un thread.

    ``preview`` : garde aussi de quoi montrer le résultat (``picture``). Une zone ``area`` est en pixels : (gauche, haut,
    droite, bas). ``cancelled()`` vrai interrompt la lecture avec ``background.Cancelled``."""

    def __init__(self, paths, limit=None, preview=False, directx=False, cancelled=lambda: False):
        np = uv_paintover.load_numpy()
        from . import normal_map  # pylint: disable=import-outside-toplevel  # a besoin de numpy
        self._module = normal_map
        self._directx = directx
        self.size = self.full_size = None  # (largeur, hauteur) du calcul, et sans ``limit``
        images = {}
        for usage, path in paths.items():  # la Base Color d'abord : elle fixe la taille
            if usage == "Normal" and not preview:
                continue
            if cancelled():
                raise background.Cancelled()
            image = QImage(path)
            if image.isNull():
                raise BridgeError(tr("Unreadable image: {}").format(path))
            if self.size is None:
                self.full_size = uv_paintover.fix_size(image.width(), image.height(), MAX_SIZE)
                self.size = uv_paintover.fix_size(image.width(), image.height(), limit or MAX_SIZE)
            images[usage] = uv_paintover.qimage_to_rgba(np, image, *self.size)

        def gray(usage):
            return images[usage][..., 0].astype(np.float32) / 255 if usage in images else None

        occlusion, curvature = gray("AO"), gray("Curvature")
        self._light = normal_map.luminance(images["BaseColor"])
        self._scale = normal_map.scale_of(self._light)
        shading = [part for part in (occlusion, curvature) if part is not None]
        if "WorldSpaceNormal" in images:
            shading += [images["WorldSpaceNormal"][..., axis].astype(np.float32) / 255 for axis in range(3)]
        self._unshaded = normal_map.without_shading(self._light, shading)
        self._baked = [(normal_map.baked_height(part), setting, weight) for part, setting, weight in (
            (curvature, "edges", 1.0), (occlusion, "cavities", normal_map.CAVITIES)) if part is not None]
        self._details = self._relief = (None, None)  # derniers calculs : (réglages, image)
        self._color = images["BaseColor"] if preview else None
        self._base = images.get("Normal")

    def generate(self, settings, area=None):
        """Normals de la texture, ou de ``area`` seulement : le résultat est le même."""
        width, height = self.size
        left, top, right, bottom = area or (0, 0, width, height)
        margin = self._module.reach(settings["detail"], self._scale)
        x, y = max(0, left - margin), max(0, top - margin)
        part = slice(y, min(height, bottom + margin)), slice(x, min(width, right + margin))
        # Les étapes précédentes sont gardées : changer seulement une intensité est alors bien plus rapide.
        key = (settings["unshade"], settings["detail"], area)
        if self._details[0] != key:
            light = self._unshaded if settings["unshade"] else self._light
            self._details = key, self._module.height(light[part], settings["detail"], self._scale)
        key += settings["noise"], settings["softness"]
        if self._relief[0] != key:
            self._relief = key, self._module.clean(self._details[1], settings["noise"] / 100, settings["softness"] / 100,
                                                   self._scale)
        vectors = self._module.generate(
            self._relief[1], settings["strength"] / 100, settings["invert"],
            [(baked[part], settings[setting] / 100 * weight) for baked, setting, weight in self._baked], self._scale)
        return vectors[top - y:bottom - y, left - x:right - x]

    def _baked_normal(self, area):
        left, top, right, bottom = area or (0, 0, *self.size)
        return self._module.decode(self._base[top:bottom, left:right], self._directx)

    def on_baked(self, vectors, area=None):
        """Relief posé sur la normal bakée, comme dans Painter."""
        return vectors if self._base is None else self._module.combine(self._baked_normal(area), vectors)

    def picture(self, view, vectors, light, area=None):
        """Image à montrer. ``view`` : "relief", "normal" ou "color". ``vectors`` : résultat de ``on_baked``, None pour la
        texture sans le relief."""
        np = uv_paintover.load_numpy()
        left, top, right, bottom = area or (0, 0, *self.size)
        height, width = bottom - top, right - left
        if view == "color":
            pixels = np.ascontiguousarray(self._color[top:bottom, left:right])
            return QImage(pixels.tobytes(), width, height, width * 4, QImage.Format.Format_RGBX8888).copy()
        if vectors is None:
            if self._base is not None:
                vectors = self._baked_normal(area)
            else:
                vectors = np.broadcast_to(np.array([0, 0, 1], np.float32), (height, width, 3))
        if view == "normal":
            pixels = np.rint((vectors * 0.5 + 0.5) * 255).astype(np.uint8)
            return QImage(pixels.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()
        pixels = self._module.shade(vectors, light)
        return QImage(pixels.tobytes(), width, height, width, QImage.Format.Format_Grayscale8).copy()

    def save(self, vectors, path):
        np = uv_paintover.load_numpy()
        vectors = self._module.encode16(vectors)
        height, width = vectors.shape[:2]
        pixels = np.full((height, width, 4), 65535, np.uint16)
        pixels[..., :3] = vectors
        uv_paintover.save_png(QImage(pixels.tobytes(), width, height, width * 8, QImage.Format.Format_RGBX64), path)


class ModelPreview:
    """Relief en cours de réglage, montré sur le modèle dans le calque « Normal from Base Color ».

    Un projet enregistré pendant le réglage contient l'aperçu : Painter verrouille le projet avant de prévenir, il est
    trop tard pour le retirer. Le calque reste connu, et le bouton le met à jour ensuite."""

    def __init__(self, stack, root_path, project):
        self._stack, self._root_path, self._project = stack, root_path, project
        self._shown = False
        self._created = False
        self._before = None  # (contenu, espace de couleur) d'un calque qui existait déjà
        self._visible = None  # pendant la comparaison : visibilité à remettre

    def show(self, path):
        # Un nom par image : Painter pourrait sinon garder l'image précédente.
        name = "KritaBridge_normal_" + os.path.splitext(os.path.basename(path))[0]
        resource = sp.resource.import_session_resource(
            path, sp.resource.Usage.TEXTURE, name, "krita_bridge")
        layer = _find_layer(self._stack)
        if not self._shown:
            self._created = layer is None
            self._before = None if layer is None else _content(layer)
            self._shown = True
        _set_image(self._stack, self._root_path, resource.identifier())

    def compare(self, hidden):
        """Cache le calque le temps de comparer, puis remet sa visibilité."""
        if hidden == (self._visible is not None) or not self._shown:
            return
        layer = _find_layer(self._stack)
        if layer is None:
            self._visible = None
        elif hidden:
            self._visible = bool(layer.is_visible())
            layer.set_visible(False)
        else:
            layer.set_visible(self._visible)
            self._visible = None

    def hide(self):
        """Remet le calque comme avant l'aperçu."""
        if not self._shown:
            return
        self.compare(False)
        layer = _find_layer(self._stack)
        if layer is None:
            self._shown = False  # supprimé ou annulé par l'utilisateur
            return
        with sp.layerstack.ScopedModification(LAYER_NAME):
            if self._created:
                sp.layerstack.delete_node(layer)
            elif self._before is None:
                layer.reset_source(sp.textureset.ChannelType.Normal)
            else:
                content, color_space = self._before
                source = layer.set_source(sp.textureset.ChannelType.Normal, content)
                if color_space is not None:
                    source.set_color_space(color_space)
        self._shown = False

    def stop(self):
        """Fin du réglage sans image définitive."""
        try:
            if sp.project.is_open() and str(sp.project.get_uuid()) == self._project:
                self.hide()
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.warning("[Krita Bridge] Normal preview not removed: {}".format(exc))


class NormalDialog(QDialog):
    """Réglages du relief, avec un aperçu. ``maps`` : images réduites ; ``load(taille, cancelled)`` : les mêmes en
    plus grand, lues dans un thread au premier zoom. ``model`` : ``ModelPreview``. ``folder`` : dossier des images d'aperçu.
    ``saved`` : réglages du calque à modifier, None s'il n'y en a pas encore."""

    def __init__(self, parent, title, maps, load, missing, folder, model, saved=None):
        super().__init__(parent)
        self._saved = saved or {}
        self.setWindowTitle(title)
        self._maps, self._load, self._model = maps, load, model
        self._store = QSettings("KritaBridge", "SubstancePainter")
        self._folder = folder
        self._ready = False  # les curseurs changent pendant la construction
        self._closed = False
        self._running = self._wanted = self._refine_wanted = False
        self._count = 0
        self._vectors = None  # relief affiché, posé sur la normal bakée
        full = max(maps.full_size)
        self._sharp_sizes = sorted({min(SHARP_SIZE, full), full}) if full > max(maps.size) else []
        self._sharp = {}  # taille -> ``Maps`` plus grandes que ``maps``
        self._refined = None  # partie visible en plus net : (taille, normals, zone en pixels)
        self._detail_shown = None  # ``_refined`` affiché
        self._image = self._on_model = None  # image à montrer sur le modèle, image qui y est ; None : aucune
        self._model_error = ""
        self._model_timer = self._timer(self._update_model)
        self._refine_timer = self._timer(self._ask_refine)
        self._busy_timer = self._timer(lambda: self.view.set_message(tr("Computing...")))

        self.view = ReliefView()
        self.view.view_changed.connect(self._view_moved)
        self.view.light_changed.connect(self._redraw)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: {};".format(panel_style.COLOR_WARNING))
        self.error.hide()

        self._sliders, self._checks = {}, {}
        layout = QVBoxLayout(self)
        layout.addLayout(self._build_views())
        layout.addWidget(self.view, 1)
        layout.addWidget(self.error)
        layout.addLayout(self._build_presets())
        layout.addWidget(self._build_color())
        layout.addWidget(self._build_baked(missing))
        if missing >= {"AO", "Curvature", "WorldSpaceNormal"}:
            self._checks["unshade"].setEnabled(False)
        self._add_check(layout, "live", tr("Live preview on the model"), True,
                        tr("Shows the relief in Painter while you adjust it. You can turn around the model."))
        layout.addLayout(self._build_buttons(saved is None))

        self._restore_size()
        self._ready = True
        self._changed()

    # ------------------------------------------------------------------ construction

    def _timer(self, action):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(action)
        return timer

    @staticmethod
    def _button(text, action=None, style=panel_style.SMALL_BUTTON):
        button = QPushButton(text)
        button.setStyleSheet(style)
        button.setAutoDefault(False)  # Entrée valide un nombre, pas la fenêtre
        if action is not None:
            button.clicked.connect(action)
        return button

    def _build_views(self):
        row = QHBoxLayout()
        row.setSpacing(4)
        self._views = QButtonGroup(self)
        self._view_names = []
        for name, label, tooltip in (
                ("relief", tr("Relief"), tr("The relief, lit. Drag the yellow dot to move the light.")),
                ("normal", "Normal", tr("The normal map in color, with green facing up (OpenGL).")),
                ("color", "Base Color", tr("The texture the relief comes from."))):
            button = self._button(label)
            button.setToolTip(tooltip)
            button.setCheckable(True)
            button.setChecked(name == "relief")
            self._views.addButton(button, len(self._view_names))
            self._view_names.append(name)
            row.addWidget(button)
        self._views.idClicked.connect(lambda _id: self._redraw())
        row.addStretch(1)
        self.before = self._button(tr("Before"))
        self.before.setToolTip(tr("Hold to hide the relief, here and on the model."))
        self.before.pressed.connect(self._compare)
        self.before.released.connect(self._compare)
        row.addWidget(self.before)
        return row

    def _build_presets(self):
        self.preset = QComboBox()
        for name, label in (("default", tr("Default")), ("subtle", tr("Subtle")), ("wood", tr("Wood")),
                            ("metal", tr("Scratched metal")), ("cloth", tr("Cloth")), (None, tr("Custom"))):
            self.preset.addItem(label, name)
        self.preset.setToolTip(tr("A starting point: then adjust the sliders."))
        self.preset.activated.connect(lambda _index: self._apply_values(PRESETS.get(self.preset.currentData(), {})))
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Preset")))
        row.addWidget(self.preset, 1)
        return row

    def _build_color(self):
        card, layout = panel_style.card("Base Color")
        grid = self._grid(layout)
        self._add_slider(grid, "strength", tr("Intensity"), 0, 100, " %",
                         tr("Light details are raised, dark ones are dug in."))
        self._add_slider(grid, "detail", tr("Detail size"), 1, 64, "",
                         tr("Left: only fine details, such as grain and scratches. Right: larger shapes too."))
        self._add_slider(grid, "noise", tr("Ignore the noise"), 0, 100, " %",
                         tr("Flattens the small variations of the Base Color, and keeps the clear details."))
        self._add_slider(grid, "softness", tr("Soften"), 0, 100, " %", tr("Rounds the edges of the painted details."))
        self._add_check(layout, "invert", tr("Dark details are raised"), CHECKS["invert"], "")
        self._add_check(layout, "unshade", tr("Ignore the painted shading"), CHECKS["unshade"],
                        tr("Shadows and light painted from the baked maps do not become relief."))
        return card

    def _build_baked(self, missing):
        card, layout = panel_style.card(tr("Baked maps"))
        grid = self._grid(layout)
        self._add_slider(grid, "edges", tr("Edges (Curvature)"), 0, 100, " %",
                         tr("Raises the edges, from the baked Curvature."), "Curvature" not in missing)
        self._add_slider(grid, "cavities", tr("Cavities (AO)"), 0, 100, " %",
                         tr("Digs the cavities, from the baked AO."), "AO" not in missing)
        if missing:
            note = QLabel(tr("Missing baked maps: {}. Bake them in Painter for a better result.").format(
                ", ".join(sorted(missing))))
            note.setWordWrap(True)
            layout.addWidget(note)
        return card

    def _build_buttons(self, new):
        reset = self._button(tr("Reset"), lambda: self._apply_values(DEFAULTS, CHECKS))
        reset.setToolTip(tr("Puts the default relief settings back."))
        row = QHBoxLayout()
        row.addWidget(reset)
        row.addStretch(1)
        row.addWidget(self._button(tr("Cancel"), self.reject))
        row.addWidget(self._button(tr("Create the layer") if new else tr("Update the layer"), self.accept,
                                   panel_style.PAINT_BUTTON))
        return row

    @staticmethod
    def _grid(layout):
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 120)  # curseurs alignés d'un bloc à l'autre
        layout.addLayout(grid)
        return grid

    def _add_slider(self, grid, key, label, low, high, suffix, tooltip, enabled=True):
        name, slider, number = QLabel(label), QSlider(Qt.Orientation.Horizontal), QSpinBox()
        slider.setAccessibleName(label)
        number.setAccessibleName(label)
        number.setRange(low, high)
        number.setSuffix(suffix)
        number.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        number.setAlignment(Qt.AlignmentFlag.AlignRight)
        number.setKeyboardTracking(False)  # un nombre à moitié tapé ne compte pas
        number.setFixedWidth(60)
        slider.setRange(low, high)
        slider.setToolTip(tooltip)
        name.setToolTip(tooltip + "\n" + tr("Double-click the name to put the default value back."))
        name.mouseDoubleClickEvent = lambda _event: self._apply_values({key: DEFAULTS[key]})
        value = self._stored(key, DEFAULTS[key]) if enabled else 0
        slider.setValue(value)
        number.setValue(slider.value())
        slider.valueChanged.connect(number.setValue)
        number.valueChanged.connect(slider.setValue)
        slider.valueChanged.connect(self._changed)
        row = grid.rowCount()
        for column, widget in enumerate((name, slider, number)):
            widget.setEnabled(enabled)
            grid.addWidget(widget, row, column)
        self._sliders[key] = slider

    def _add_check(self, layout, key, label, default, tooltip):
        check = QCheckBox(label)
        check.setToolTip(tooltip)
        check.setChecked(bool(self._stored(key, int(default))))
        check.toggled.connect(self._changed)
        layout.addWidget(check)
        self._checks[key] = check

    def _restore_size(self):
        size = self._store.value("normal_window")
        size = size if isinstance(size, QSize) else self.sizeHint()
        self.resize(size.boundedTo(self.screen().availableSize() - QSize(40, 60)))  # place pour la barre de titre

    # ------------------------------------------------------------------ réglages

    def _stored(self, key, default):
        """Réglage du calque, sinon le dernier utilisé. Jusqu'à la 0.5.0, « baked » réglait les arêtes et les creux."""
        names = (key, "baked") if key in ("edges", "cavities") else (key,)
        values = [self._saved[name] for name in names if name in self._saved]
        if not values and self._saved and key in ("noise", "softness"):
            values = [0]  # calque créé avant ces réglages : il garde son relief
        values += [self._store.value("normal_" + name) for name in names]
        for value in values:
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
        return default

    def settings(self):
        values = {key: slider.value() for key, slider in self._sliders.items()}
        values.update((key, check.isChecked()) for key, check in self._checks.items())
        return values

    def choices(self):
        """Réglages choisis par l'utilisateur : sans ceux désactivés parce qu'une map manque."""
        widgets = {**self._sliders, **self._checks}
        return {key: int(value) for key, value in self.settings().items() if widgets[key].isEnabled()}

    def _apply_values(self, sliders, checks=None):
        """Change plusieurs réglages, pour un seul calcul."""
        self._ready = False
        for key, value in sliders.items():
            if self._sliders[key].isEnabled():
                self._sliders[key].setValue(value)
        for key, value in (checks or {}).items():
            if self._checks[key].isEnabled():
                self._checks[key].setChecked(value)
        self._ready = True
        self._changed()

    def _show_preset(self):
        """Nom du preset qui correspond aux curseurs, sinon « Personnalisé »."""
        values = {key: slider.value() for key, slider in self._sliders.items() if slider.isEnabled()}
        name = next((name for name, preset in PRESETS.items()
                     if all(preset[key] == value for key, value in values.items())), None)
        self.preset.setCurrentIndex(self.preset.findData(name) if name else self.preset.count() - 1)

    def accept(self):
        for key, value in self.choices().items():
            self._store.setValue("normal_" + key, value)
        super().accept()

    def done(self, result):
        self._closed = True
        for timer in (self._model_timer, self._refine_timer, self._busy_timer):
            timer.stop()
        self._store.setValue("normal_window", self.size())
        self._sharp, self._refined = {}, None  # libère la mémoire pour le calcul final
        super().done(result)

    # ------------------------------------------------------------------ calcul

    def _changed(self, _value=None):
        if not self._ready or self._closed:
            return
        self._show_preset()
        self._refine_timer.stop()
        self._refine_wanted = False
        self._wanted = True
        self._next()

    def _next(self):
        """Lance le calcul suivant dans un thread. Un seul à la fois, toujours avec les derniers réglages."""
        if self._running or self._closed:
            return
        if self._wanted:
            self._wanted = False
            self._compute_preview()
        elif self._refine_wanted:
            self._refine_wanted = False
            self._compute_refined()
        if not self._running:
            self._busy_timer.stop()
            self.view.set_message("")

    def _run(self, work, done):
        def finished(result, error):
            if not self._closed:
                self._running = False
                done(result, error)
                self._next()

        self._running = True
        if not self._busy_timer.isActive():
            self._busy_timer.start(BUSY_MESSAGE_MS)
        background.run(work, finished)

    def _compute_preview(self):
        maps, settings = self._maps, self.settings()
        self._count += 1
        path = os.path.join(self._folder, "preview_{}_{}.png".format(time.strftime("%H%M%S"), self._count))

        def work():
            vectors = maps.generate(settings)
            if settings["live"]:
                maps.save(vectors, path)
            return maps.on_baked(vectors), path if settings["live"] else None

        self._run(work, self._show_preview)

    def _show_preview(self, result, error):
        if error is not None:
            sp.logging.warning("[Krita Bridge] Normal preview failed: {}".format(error))
            self._set_error(tr("The preview could not be computed: {}").format(error or type(error).__name__))
            return
        self._vectors, self._image = result
        self._refined = None  # anciens réglages
        if self._checks["live"].isChecked():
            self._model_error = ""
        self._set_error(self._model_error)
        self._redraw()
        if not self._model_timer.isActive():
            self._model_timer.start(0)
        self._view_moved()

    def _set_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))

    # ------------------------------------------------------------------ zoom : partie visible recalculée en plus grand

    def _view_moved(self):
        if self._vectors is None:
            return
        self._show_refined()
        if self._sharp_zone() is not None:
            self._refine_timer.start(REFINE_DELAY_MS)
        else:
            self._refine_timer.stop()

    def _ask_refine(self):
        self._refine_wanted = True
        self._next()

    def _visible_pixels(self, size, border=0.0):
        """Partie visible, agrandie de ``border`` fois sa taille de chaque côté, en pixels de la texture à ``size``."""
        width, height = uv_paintover.fix_size(*self._maps.full_size, size)
        left, top, right, bottom = self.view.visible_area()
        x, y = (right - left) * border, (bottom - top) * border
        return (max(0, int((left - x) * width)), max(0, int((top - y) * height)),
                min(width, math.ceil((right + x) * width)), min(height, math.ceil((bottom + y) * height)))

    def _sharp_zone(self):
        """(taille, zone) à calculer pour que la partie visible soit nette. None si l'aperçu suffit."""
        shown = self.view.magnification() * max(self._maps.size)  # taille de la texture à l'écran
        if not self._sharp_sizes or shown <= REFINE_ABOVE * max(self._maps.size):
            return None
        enough = [size for size in self._sharp_sizes if shown <= REFINE_ABOVE * size]
        best = enough[0] if enough else self._sharp_sizes[-1]
        for size in reversed([size for size in self._sharp_sizes if size <= best]):
            for border in (0.1, 0.0):
                area = self._visible_pixels(size, border)
                if (area[2] - area[0]) * (area[3] - area[1]) <= MAX_REFINED:
                    return size, area
        return None

    def _covers(self):
        """Vrai si la zone nette déjà calculée contient toute la partie visible."""
        if self._refined is None:
            return False
        size, _vectors, known = self._refined
        seen = self._visible_pixels(size)
        return known[0] <= seen[0] and known[1] <= seen[1] and known[2] >= seen[2] and known[3] >= seen[3]

    def _compute_refined(self):
        zone = self._sharp_zone()
        if zone is None or (self._covers() and self._refined[0] >= zone[0]):
            return
        size, area = zone
        maps, load, settings = self._sharp.get(size), self._load, self.settings()

        def failed(error):
            if isinstance(error, background.Cancelled):
                return  # un réglage a changé : redemandé après l'aperçu
            self._sharp_sizes = [other for other in self._sharp_sizes if other < size]  # l'aperçu réduit reste affiché
            sp.logging.warning("[Krita Bridge] Sharp preview failed at {}: {!r}".format(size, error))

        if maps is None:  # travail séparé : un curseur bougé entre-temps passe avant la suite
            def loaded(result, error):
                if error is not None:
                    failed(error)
                    return
                self._sharp[size] = result
                self._refine_wanted = not self._wanted

            self._run(lambda: load(size, lambda: self._wanted or self._closed), loaded)
            return

        def show(vectors, error):
            if error is not None:
                failed(error)
            elif not self._wanted:  # sinon, les réglages ont déjà changé
                self._refined = size, vectors, area
                self._show_refined()

        self._run(lambda: maps.on_baked(maps.generate(settings, area), area), show)

    # ------------------------------------------------------------------ affichage

    def _redraw(self):
        if self._vectors is None:
            return
        name, hidden = self._view_names[self._views.checkedId()], self.before.isDown()
        self.view.show_light = name == "relief"
        self.view.set_image(self._maps.picture(name, None if hidden else self._vectors, self.view.light))
        self._show_refined(True)

    def _show_refined(self, redraw=False):
        """Montre la zone nette si elle couvre toute la partie visible : sinon, elle ferait un rectangle dans l'aperçu."""
        if self.view.magnification() <= REFINE_ABOVE or not self._covers():
            self._detail_shown = None
            self.view.set_detail(None, None)
            return
        if self._detail_shown is self._refined and not redraw:
            return
        self._detail_shown = self._refined
        size, vectors, area = self._refined
        maps, name = self._sharp[size], self._view_names[self._views.checkedId()]
        width, height = maps.size
        self.view.set_detail(maps.picture(name, None if self.before.isDown() else vectors, self.view.light, area),
                             (area[0] / width, area[1] / height, area[2] / width, area[3] / height))

    def _compare(self):
        if self._closed:
            return
        self._redraw()
        if not self._model_timer.isActive():
            self._model_timer.start(0)

    def _update_model(self):
        if uv_paintover._project_locked() or not sp.project.is_open() or sp.project.is_busy():
            self._model_timer.start(MODEL_POLL_MS)
            return
        try:
            if self._image is None:
                self._model.hide()
            elif self._image != self._on_model:
                self._model.show(self._image)
            self._on_model = self._image
            self._model.compare(self.before.isDown())
        except Exception as exc:  # pylint: disable=broad-except
            sp.logging.warning("[Krita Bridge] Live preview on the model failed: {}".format(exc))
            self._on_model = None
            self._checks["live"].setChecked(False)  # la fenêtre garde son propre aperçu
            self._model_error = tr("The preview on the model stopped: {}").format(exc)
            self._set_error(self._model_error)


def start(parent, on_status, done):
    """Exporte les maps, demande les réglages, puis crée le calque. ``done(texte, erreur)`` est appelé à la fin, avec
    None pour texte si l'utilisateur a annulé. ``on_status(texte)`` : étape en cours.

    La fenêtre laisse Painter utilisable, pour tourner autour du modèle pendant le réglage."""
    if not sp.project.is_open():
        raise BridgeError(tr("No project is open."))
    if uv_paintover._project_locked() or sp.project.is_busy() or not sp.project.is_in_edition_state():
        raise BridgeError(tr("Painter is busy. Try again in a moment."))
    uv_paintover.load_numpy()
    stack = sp.textureset.get_active_stack()
    texture_set, root_path = uv_paintover._stack_root_path(stack)
    if texture_set.has_uv_tiles():
        raise BridgeError(tr("UDIMs are not supported by the normal generator yet."))
    for channel, label in ((sp.textureset.ChannelType.BaseColor, "Base Color"),
                           (sp.textureset.ChannelType.Normal, "Normal")):
        if not stack.has_channel(channel):
            raise BridgeError(tr("Texture set '{}' has no {} channel.").format(root_path, label))

    resolution = texture_set.get_resolution()
    size = min(MAX_SIZE, max(resolution.width, resolution.height))
    project = str(sp.project.get_uuid())
    folder = tempfile.mkdtemp(prefix="KritaBridge_normal_")
    _folders.append(folder)
    try:
        paths = _export_maps(texture_set, root_path, folder, size)
        directx = "Normal" in paths and uv_paintover.normals_are_directx()
        preview = ModelPreview(stack, root_path, project)
        _previews.append(preview)
        dialog = NormalDialog(
            parent, tr("Normal from Base Color - {}").format(root_path), Maps(paths, PREVIEW_SIZE, True, directx),
            lambda size, cancelled: Maps(paths, size, True, directx, cancelled), set(MESH_MAPS) - set(paths), folder, preview, _saved_settings(stack))
    except Exception:
        cleanup()
        raise

    def finish(text, error):
        if folder not in _folders:
            return  # plugin arrêté
        if text is not None:
            _previews.remove(preview)  # le calque a reçu l'image définitive
        cleanup()  # une seule génération à la fois : le bouton est grisé
        done(text, error)

    def on_closing(_event):
        dialog.reject()

    def on_finished(code):
        sp.event.DISPATCHER.disconnect(sp.event.ProjectAboutToClose, on_closing)
        settings, choices = dialog.settings(), dialog.choices()
        choices.pop("live", None)  # ne dépend pas du calque
        if dialog in _dialogs:
            _dialogs.remove(dialog)
        dialog.deleteLater()
        if code != QDialog.DialogCode.Accepted:
            # Attend la fin d'un enregistrement ou de la fermeture du projet, verrouillé pendant ce temps.
            uv_paintover.when_unlocked(lambda: finish(None, None))
            return
        on_status(tr("Computing the normal..."))
        _compute(stack, root_path, project, folder, paths, settings, choices, preview, finish)

    _dialogs.append(dialog)
    sp.event.DISPATCHER.connect_strong(sp.event.ProjectAboutToClose, on_closing)
    dialog.finished.connect(on_finished)
    on_status(tr("Adjust the relief in the window..."))
    dialog.show()


def _compute(stack, root_path, project, folder, paths, settings, choices, preview, finish):
    """Calcule la normal en pleine taille dans un thread, puis la met dans le calque avec ses réglages (``choices``)."""
    result = os.path.join(folder, "generated.png")
    begin = time.perf_counter()

    def work():
        maps = Maps(paths)
        maps.save(maps.generate(settings), result)

    def ready(_result, error):
        if folder not in _folders:
            return  # plugin arrêté
        try:
            if error is not None:
                raise error
            if not sp.project.is_open() or str(sp.project.get_uuid()) != project:
                raise BridgeError(tr("The Painter project was closed or changed in the meantime."))
            if sp.project.is_busy():
                # Pas execute_when_not_busy : Painter vide sa file à la fermeture du projet, et le bouton resterait grisé.
                QTimer.singleShot(BUSY_POLL_MS, lambda: uv_paintover.when_unlocked(lambda: ready(None, None)))
                return
            preview.compare(False)
            _apply(stack, root_path, result, choices)
            sp.logging.info("[Krita Bridge] Normal generated for '{}' in {:.1f} s.".format(
                root_path, time.perf_counter() - begin))
        except Exception as exc:  # pylint: disable=broad-except
            finish(None, exc)
            return
        finish(tr("Normal created for '{}'").format(root_path), None)

    background.run(work, lambda value, error: uv_paintover.when_unlocked(lambda: ready(value, error)))


def _find_layer(stack):
    return uv_paintover.generated_layer(stack, "generated_normals")


def _saved_settings(stack):
    """Réglages du calque de ce texture set. None sans calque, vide s'il a été créé avant qu'on les garde."""
    layer = _find_layer(stack)
    if layer is None:
        return None
    return (sp.project.Metadata(METADATA_CONTEXT).get("generated_normals_settings") or {}).get(str(int(layer.uid()))) or {}


def _content(layer):
    """Contenu du canal Normal, à redonner à ``set_source`` : (contenu, espace de couleur). None s'il est vide."""
    source = layer.get_source(sp.textureset.ChannelType.Normal)
    if source is None:
        return None
    if isinstance(source, sp.source.SourceBitmap):
        return source.resource_id, source.get_color_space()
    if isinstance(source, sp.source.SourceUniformColor):
        return source.get_color(), None
    raise BridgeError("The layer holds a {}, which could not be restored.".format(type(source).__name__))


def _set_image(stack, root_path, resource_id):
    """Met l'image dans le calque de ce texture set, créé la première fois."""
    channel = sp.textureset.ChannelType.Normal
    with sp.layerstack.ScopedModification(LAYER_NAME):
        layer = _find_layer(stack)
        if layer is None:
            layer = sp.layerstack.insert_fill(uv_paintover.below_plugin_layers(stack))
            layer.set_name(LAYER_NAME)
            layer.active_channels = {channel}
            layer.set_blending_mode(sp.layerstack.BlendingMode.NormalMapDetail, channel)  # s'ajoute aux calques dessous
        uv_paintover.set_opengl(layer.set_source(channel, resource_id))
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    before = metadata.get("generated_normals") or {}
    known = {key: uid for key, uid in before.items() if uid != int(layer.uid())}
    known[str(int(layer.uid()))] = int(layer.uid())  # pas le nom du texture set : il peut changer
    if known != before:
        metadata.set("generated_normals", known)
    return layer


def _apply(stack, root_path, path, choices):
    resource = sp.resource.import_project_resource(
        path, sp.resource.Usage.TEXTURE,
        "KritaBridge_normal_{}_{}".format(uv_paintover.safe_name(root_path), time.strftime("%Y%m%d_%H%M%S")),
        "krita_bridge")
    layer = _set_image(stack, root_path, resource.identifier())
    metadata = sp.project.Metadata(METADATA_CONTEXT)
    current = {str(uid) for uid in (metadata.get("generated_normals") or {}).values()}
    settings = {uid: values for uid, values in (metadata.get("generated_normals_settings") or {}).items() if uid in current}
    settings[str(int(layer.uid()))] = choices
    metadata.set("generated_normals_settings", settings)
    uv_paintover._new_images.append(True)
