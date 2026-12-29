"""Dessine les panneaux de Painter et de Krita pour les README (docs/images/panel-*.png).

    python tools/render_panels.py

Ce sont les vrais widgets des plugins, créés hors des logiciels avec le Python de Painter et le PyQt5 de Krita :
relancer ce script après un changement de l'interface. Les couleurs imitent les thèmes sombres des deux logiciels.
Rien n'est lu ni écrit dans les réglages de l'utilisateur, et aucune fenêtre ne s'affiche.
"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.path.join(ROOT, "docs", "images")
PAINTER = os.environ.get("PAINTER_DIR", r"C:\Program Files\Adobe\Adobe Substance 3D Painter")
KRITA = os.environ.get("KRITA_DIR", r"C:\Program Files\Krita (x64)")

SCALE = 2  # images nettes sur les écrans haute densité
MARGIN, GUTTER, TITLE_HEIGHT = 24, 40, 28  # GUTTER : colonne des numéros, à gauche de chaque panneau

PAINTER_STYLE = """
QWidget { background: #333333; color: #d6d6d6; font: 9pt "Segoe UI"; }
QPushButton, QComboBox, QLineEdit, QToolButton { border: 1px solid #1f1f1f; border-radius: 3px; padding: 4px 8px; }
QPushButton, QToolButton { background: #4a4a4a; }
QComboBox, QLineEdit { background: #262626; }
QLabel { background: transparent; }
"""
KRITA_STYLE = 'QWidget { font: 9pt "Segoe UI"; }'


class FakeSettings:
    """Remplace QSettings : valeurs par défaut du plugin, réglages dépliés."""

    def value(self, key, default=None, **_kwargs):
        return True if key == "settings_open" else default

    def setValue(self, _key, _value):  # pylint: disable=invalid-name
        pass


def painter_panels():
    sys.path.insert(0, os.path.join(ROOT, "painter_plugin"))
    for name in ("substance_painter", "substance_painter.ui"):
        sys.modules[name] = MagicMock()
    plugin = importlib.import_module("krita_bridge")
    plugin._settings = FakeSettings
    plugin.UpdateChecker = MagicMock()  # pas de requête vers GitHub
    plugin._default_krita_path = lambda: os.path.join(KRITA, "bin", "krita.exe")
    plugin.storage.folder_size = lambda _folder: 0.2e9  # pas la taille des documents de ce PC
    panel = plugin.BridgeWidget(0)
    panel.krita_missing.hide()
    panel.set_status(plugin.tr("Ready"))
    panel.setStyleSheet(PAINTER_STYLE)
    return [(panel, 330, [panel.channel, panel.uv_button, panel.view_button,
                          panel.material_button, panel.roughness_button, panel.normal_button, panel.mirror_button,
                          panel.uv_res, panel.view_scale, panel.capture_res, panel.projection, panel.krita_edit,
                          panel.documents, panel.status, panel.settings_toggle])]


class _Node:
    def __init__(self, name, visible):
        self._name, self._visible = name, visible

    def name(self):
        return self._name

    def visible(self):
        return self._visible

    def childNodes(self):  # pylint: disable=invalid-name
        return []

    def parentNode(self):  # pylint: disable=invalid-name
        return None


def krita_panels():
    from PyQt5.QtWidgets import QDockWidget  # pylint: disable=import-outside-toplevel
    sys.path.insert(0, os.path.join(ROOT, "krita_plugin"))
    app = MagicMock()
    fake = MagicMock(DockWidget=type("DockWidget", (QDockWidget,), {}), Extension=type("Extension", (), {"__init__": lambda self, _app: None}))
    fake.Krita.instance.return_value = app
    sys.modules["krita"] = fake
    docker = importlib.import_module("krita_bridge.docker")

    panels = []
    for mode, channel, visible in (("uv", "BaseColor", (False, True)), ("uv", "Normal", (False, True)),
                                   ("view", "BaseColor", (True, False, True))):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "session.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"session_id": mode, "mode": mode, "texture_set": "Body", "channel": channel}, f)
        doc = MagicMock()
        doc.fileName.return_value = os.path.join(folder, "paint.ora")
        doc.topLevelNodes.return_value = [_Node(n, v) for n, v in zip(docker.DEFAULT_REFERENCES[mode], visible)]
        app.activeDocument.return_value = doc
        # Réglages dépliés sur le premier panneau seulement.
        opened = "false" if panels else "true"
        app.readSetting.side_effect = lambda _group, key, default, value=opened: (
            value if key == "settings_open" else default)
        panel = docker.KritaBridgeDocker()
        docker._dockers.clear()  # ce panneau garde l'état de son document
        os.remove(path)
        os.rmdir(folder)
        content = panel.widget()
        content.panel = panel  # garde le dock en vie
        content.setStyleSheet(KRITA_STYLE)
        marks = [panel.title, panel.send_button, panel.live_button, panel.guide_checks[0], panel.view_button]
        if not panels:
            marks += [panel.auto_check, panel.live_size, panel.save_check, panel.status, panel.settings_toggle]
        elif channel == "Normal":  # seul élément en plus : la sphère
            marks = [None] * 10 + [panel.normal_picker]
        panels.append((content, 290, marks))
    return panels


def compose(qt, panels, path):
    """Assemble les panneaux sur un fond sombre, avec un numéro en face de chaque élément."""
    core, gui = qt
    alignment, transparent = core.Qt.AlignmentFlag, core.Qt.GlobalColor.transparent
    shots = []
    for widget, width, marks in panels:
        widget.setParent(None)
        widget.setAttribute(core.Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        widget.show()
        core.QCoreApplication.processEvents()  # tailles définitives, y compris dans la zone qui défile
        widget.resize(width, max(widget.sizeHint().height(), widget.heightForWidth(width)))
        widget.layout().activate()
        core.QCoreApplication.processEvents()
        rows = []
        for number, mark in enumerate(marks, 1):
            if mark is not None:
                center = mark.mapTo(widget, mark.rect().center())
                rows.append((number, center.y(), center.x() > width * 0.7))
        shots.append((widget.grab(), widget.width(), widget.height(), rows))

    # Place pour les numéros à droite d'un panneau.
    extras = [GUTTER - MARGIN // 2 if any(right for _, _, right in rows) else 0 for _, _, _, rows in shots]
    total_width = MARGIN + sum(GUTTER + w + MARGIN for _, w, _, _ in shots) + sum(extras)
    total_height = 2 * MARGIN + TITLE_HEIGHT + max(h for _, _, h, _ in shots)
    image = gui.QImage(total_width * SCALE, total_height * SCALE, gui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(transparent)
    painter = gui.QPainter(image)
    painter.setRenderHint(gui.QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(gui.QPainter.RenderHint.SmoothPixmapTransform)
    painter.scale(SCALE, SCALE)
    painter.setPen(core.Qt.PenStyle.NoPen)
    painter.setBrush(gui.QColor("#18171c"))
    painter.drawRoundedRect(core.QRectF(0, 0, total_width, total_height), 10, 10)
    font = gui.QFont("Segoe UI")
    font.setPixelSize(12)
    font.setBold(True)
    painter.setFont(font)
    x = MARGIN
    for (pixmap, width, height, rows), extra in zip(shots, extras):
        x += GUTTER
        painter.fillRect(core.QRectF(x, MARGIN, width, TITLE_HEIGHT), gui.QColor("#222222"))
        painter.setPen(gui.QColor("#d6d6d6"))
        painter.drawText(core.QRectF(x + 10, MARGIN, width, TITLE_HEIGHT), int(alignment.AlignVCenter), "Krita Bridge")
        top = MARGIN + TITLE_HEIGHT
        painter.drawPixmap(core.QRectF(x, top, width, height), pixmap, core.QRectF(pixmap.rect()))
        for number, y, right in rows:
            circle = core.QRectF(x + width + 10 if right else x - 32, top + y - 11, 22, 22)
            painter.setPen(core.Qt.PenStyle.NoPen)
            painter.setBrush(gui.QColor("#5fd3c7"))
            painter.drawEllipse(circle)
            painter.setPen(gui.QColor("#18171c"))
            painter.drawText(circle, int(alignment.AlignCenter), str(number))
        x += width + MARGIN + extra
    painter.end()
    if not image.save(path):
        raise SystemExit("Could not write " + path)
    print(path)


def render(app_name, path):
    """Exécuté par le Python de Painter, un processus par logiciel et par langue."""
    if app_name == "painter":
        os.add_dll_directory(PAINTER)
        from PySide6 import QtCore, QtGui, QtWidgets  # pylint: disable=import-outside-toplevel
        build = painter_panels
    else:
        os.add_dll_directory(os.path.join(KRITA, "bin"))
        sys.path.insert(0, os.path.join(KRITA, "lib", "site-packages"))
        from PyQt5 import QtCore, QtGui, QtWidgets  # pylint: disable=import-outside-toplevel
        build = krita_panels
        QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps)  # icônes nettes
    app = QtWidgets.QApplication([])
    app.setStyle("Fusion")
    if app_name == "krita":
        role, palette = QtGui.QPalette, QtGui.QPalette()
        for roles, color in (((role.Window, role.Button), "#363636"), ((role.Base,), "#383838"),
                             ((role.WindowText, role.ButtonText, role.Text), "#c8c8c8"),
                             ((role.Highlight,), "#53728e")):
            for item in roles:
                palette.setColor(item, QtGui.QColor(color))
        app.setPalette(palette)
    compose((QtCore, QtGui), build(), path)


def main():
    if len(sys.argv) == 3:
        render(*sys.argv[1:])
        return
    python = os.path.join(PAINTER, "resources", "pythonsdk", "python.exe")
    plugins = {"painter": os.path.join(PAINTER, "PlugIns"), "krita": os.path.join(KRITA, "bin")}
    for app_name, plugin_path in plugins.items():
        for lang, suffix in (("en", ""), ("fr", ".fr")):
            env = dict(os.environ, KRITA_BRIDGE_LANG=lang, QT_PLUGIN_PATH=plugin_path, QT_SCALE_FACTOR=str(SCALE),
                       PYTHONDONTWRITEBYTECODE="1")
            path = os.path.join(IMAGES, "panel-{}{}.png".format(app_name, suffix))
            subprocess.run([python, os.path.abspath(__file__), app_name, path], env=env, check=True)


if __name__ == "__main__":
    main()
