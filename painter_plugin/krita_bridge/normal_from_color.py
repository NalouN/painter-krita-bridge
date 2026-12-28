"""Bouton « Normal depuis la Base Color » : relief calculé à partir de la Base Color et des maps bakées, dans un fill
layer du canal Normal. Le calcul est dans ``normal_map.py`` ; Krita n'est pas utilisé.

La normal bakée n'est jamais mise dans le calque : Painter l'ajoute déjà lui-même au canal Normal."""
import os
import shutil
import tempfile
import time

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QSlider,
                               QVBoxLayout)

import substance_painter as sp

from . import background, uv_paintover
from .texts import tr
from .uv_paintover import METADATA_CONTEXT, BridgeError

LAYER_NAME = "Normal from Base Color"
MAX_SIZE = 4096  # au-delà, le calcul prendrait plusieurs Go de mémoire
PREVIEW_SIZE = 1024  # taille de calcul de l'aperçu
PREVIEW_SHOWN = 420
MODEL_POLL_MS = 50  # attente quand Painter calcule encore le modèle
BUSY_POLL_MS = 200
# Maps bakées utiles : nom dans ``MeshMapUsage`` -> (nom dans un preset d'export, canaux).
MESH_MAPS = {"AO": ("ambient_occlusion", "L"), "Curvature": ("curvature", "L"),
             "WorldSpaceNormal": ("world_space_normals", "RGB"), "Normal": ("normal_base", "RGB")}

_folders = []  # dossiers temporaires en cours d'utilisation
_dialogs = []  # fenêtre ouverte
_previews = []  # ``ModelPreview`` en cours


def cleanup():
    """À l'arrêt du plugin, une fois le calcul fini : son résultat est abandonné."""
    while _dialogs:
        _dialogs.pop().reject()
    while _previews:
        _previews.pop().stop()
    while _folders:
        shutil.rmtree(_folders.pop(), ignore_errors=True)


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
    """Images exportées, prêtes pour le calcul. Sans l'API de Painter : utilisable dans un thread."""

    def __init__(self, paths, limit=None, directx=False):
        np = uv_paintover.load_numpy()
        from . import normal_map  # pylint: disable=import-outside-toplevel  # a besoin de numpy
        self._module = normal_map
        size = None
        images = {}
        for usage, path in paths.items():  # la Base Color d'abord : elle fixe la taille
            if usage == "Normal" and not limit:
                continue  # sert seulement à l'aperçu
            image = QImage(path)
            if image.isNull():
                raise BridgeError(tr("Unreadable image: {}").format(path))
            if size is None:
                size = uv_paintover.fix_size(image.width(), image.height(), limit or MAX_SIZE)
            images[usage] = uv_paintover.qimage_to_rgba(np, image, *size)

        def gray(usage):
            return images[usage][..., 0].astype(np.float32) / 255 if usage in images else None

        occlusion, curvature = gray("AO"), gray("Curvature")
        self._light = normal_map.luminance(images["BaseColor"])
        shading = [part for part in (occlusion, curvature) if part is not None]
        if "WorldSpaceNormal" in images:
            shading += [images["WorldSpaceNormal"][..., axis].astype(np.float32) / 255 for axis in range(3)]
        self._unshaded = normal_map.without_shading(self._light, shading)
        self._baked = normal_map.baked_height(curvature, occlusion)
        self._relief = (None, None)  # dernier relief de la Base Color : (réglages, image)
        self._base = normal_map.decode(images["Normal"], directx) if limit and "Normal" in images else None

    def generate(self, settings):
        # Le relief à 100 % est gardé : changer seulement une intensité est alors bien plus rapide.
        key = (settings["unshade"], settings["detail"])
        if self._relief[0] != key:
            self._relief = (key, self._module.height(self._unshaded if settings["unshade"] else self._light,
                                                     settings["detail"]))
        return self._module.generate(self._relief[1], settings["strength"] / 100, settings["invert"], self._baked,
                                     settings["baked"] / 100)

    def shaded(self, vectors):
        """Relief éclairé, posé sur la normal bakée comme dans Painter."""
        if self._base is not None:
            vectors = self._module.combine(self._base, vectors)
        pixels = self._module.shade(vectors)
        height, width = pixels.shape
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

    def hide(self):
        """Remet le calque comme avant l'aperçu."""
        if not self._shown:
            return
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
    """Réglages du relief, avec un aperçu. ``show_model(image)`` et ``hide_model()`` : aperçu sur le modèle.
    ``folder`` : dossier des images d'aperçu. ``saved`` : réglages du calque à modifier, None s'il n'y en a pas encore."""

    def __init__(self, parent, maps, missing, folder, show_model, hide_model, saved=None):
        super().__init__(parent)
        self._saved = saved or {}
        self.setWindowTitle("Krita Bridge")
        self._maps = maps
        self._store = QSettings("KritaBridge", "SubstancePainter")
        self._folder = folder
        self._show_model, self._hide_model = show_model, hide_model
        self._ready = False  # les curseurs changent pendant la construction
        self._running = self._dirty = self._closed = False
        self._count = 0
        self._image = None  # image à montrer sur le modèle ; None : aucune
        self._model_timer = QTimer(self)
        self._model_timer.setSingleShot(True)
        self._model_timer.timeout.connect(self._update_model)

        self.preview = QLabel()
        self.preview.setFixedSize(PREVIEW_SHOWN, PREVIEW_SHOWN)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self._sliders, self._checks = {}, {}
        self._add_slider(grid, "strength", tr("Base Color relief"), 0, 100, 40,
                         tr("Light details are raised, dark ones are dug in."))
        self._add_slider(grid, "detail", tr("Detail size"), 1, 64, 12,
                         tr("Left: only fine details, such as grain and scratches. Right: larger shapes too."))
        self._add_slider(grid, "baked", tr("Baked maps relief"), 0, 100, 0 if missing >= {"AO", "Curvature"} else 20,
                         tr("Raises the edges and digs the cavities, from the baked Curvature and AO."))
        self._add_check(grid, "invert", tr("Dark details are raised"), False, "")
        self._add_check(grid, "unshade", tr("Ignore the painted shading"), True,
                        tr("Shadows and light painted from the baked maps do not become relief."))
        if missing >= {"AO", "Curvature"}:
            self._sliders["baked"].setValue(0)
            self._sliders["baked"].setEnabled(False)
        if missing >= {"AO", "Curvature", "WorldSpaceNormal"}:
            self._checks["unshade"].setEnabled(False)

        self._add_check(grid, "live", tr("Live preview on the model"), True,
                        tr("Shows the relief in Painter while you adjust it. You can turn around the model."))

        layout = QVBoxLayout(self)
        layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(grid)
        if missing:
            note = QLabel(tr("Missing baked maps: {}. Bake them in Painter for a better result.").format(
                ", ".join(sorted(missing))))
            note.setWordWrap(True)
            layout.addWidget(note)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Create the layer") if saved is None else tr("Update the layer"),
                          QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._ready = True
        self._changed()

    def _add_slider(self, grid, key, label, low, high, default, tooltip):
        slider, number = QSlider(Qt.Orientation.Horizontal), QLabel()
        number.setMinimumWidth(28)
        slider.setRange(low, high)
        slider.setToolTip(tooltip)
        slider.valueChanged.connect(lambda value: number.setText(str(value)))
        slider.setValue(self._stored(key, default))
        number.setText(str(slider.value()))
        slider.valueChanged.connect(self._changed)
        row = grid.rowCount()
        grid.addWidget(QLabel(label), row, 0)
        grid.addWidget(slider, row, 1)
        grid.addWidget(number, row, 2)
        self._sliders[key] = slider

    def _add_check(self, grid, key, label, default, tooltip):
        check = QCheckBox(label)
        check.setToolTip(tooltip)
        check.setChecked(bool(self._stored(key, int(default))))
        check.toggled.connect(self._changed)
        grid.addWidget(check, grid.rowCount(), 0, 1, 3)
        self._checks[key] = check

    def _changed(self, _value=None):
        """Recalcule l'aperçu dans un thread. Un seul calcul à la fois, toujours avec les derniers réglages."""
        if not self._ready or self._closed:
            return
        if self._running:
            self._dirty = True
            return
        self._running, self._dirty = True, False
        settings = self.settings()
        self._count += 1
        path = os.path.join(self._folder, "preview_{}_{}.png".format(time.strftime("%H%M%S"), self._count))

        def work():
            vectors = self._maps.generate(settings)
            if settings["live"]:
                self._maps.save(vectors, path)
            return self._maps.shaded(vectors), path if settings["live"] else None

        background.run(work, self._show_preview)

    def _stored(self, key, default):
        try:
            return int(self._saved.get(key, self._store.value("normal_" + key, default)))
        except (TypeError, ValueError):
            return default

    def settings(self):
        values = {key: slider.value() for key, slider in self._sliders.items()}
        values.update((key, check.isChecked()) for key, check in self._checks.items())
        return values

    def choices(self):
        """Réglages choisis par l'utilisateur : sans ceux désactivés parce qu'une map manque."""
        widgets = {**self._sliders, **self._checks}
        return {key: int(value) for key, value in self.settings().items() if widgets[key].isEnabled()}

    def accept(self):
        for key, value in self.choices().items():
            self._store.setValue("normal_" + key, value)
        super().accept()

    def done(self, result):
        self._closed = True
        self._model_timer.stop()
        super().done(result)

    def _show_preview(self, result, error):
        if self._closed:
            return
        self._running = False
        if error is not None:
            sp.logging.warning("[Krita Bridge] Normal preview failed: {}".format(error))
            return
        image, self._image = result
        ratio = self.devicePixelRatioF()
        side = round(PREVIEW_SHOWN * ratio)
        pixmap = QPixmap.fromImage(image).scaled(
            side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        self.preview.setPixmap(pixmap)
        if not self._model_timer.isActive():
            self._model_timer.start(0)
        if self._dirty:
            self._changed()

    def _update_model(self):
        if uv_paintover._project_locked() or not sp.project.is_open() or sp.project.is_busy():
            self._model_timer.start(MODEL_POLL_MS)
            return
        try:
            if self._image is not None:
                self._show_model(self._image)
            else:
                self._hide_model()
        except Exception as exc:  # pylint: disable=broad-except
            self._checks["live"].setChecked(False)  # la fenêtre garde son propre aperçu
            sp.logging.warning("[Krita Bridge] Live preview on the model failed: {}".format(exc))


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
        dialog = NormalDialog(parent, Maps(paths, PREVIEW_SIZE, directx), set(MESH_MAPS) - set(paths),
                              folder, preview.show, preview.hide, _saved_settings(stack))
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
        _compute(stack, root_path, project, folder, paths, settings, choices, finish)

    _dialogs.append(dialog)
    sp.event.DISPATCHER.connect_strong(sp.event.ProjectAboutToClose, on_closing)
    dialog.finished.connect(on_finished)
    on_status(tr("Adjust the relief in the window..."))
    dialog.show()


def _compute(stack, root_path, project, folder, paths, settings, choices, finish):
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
