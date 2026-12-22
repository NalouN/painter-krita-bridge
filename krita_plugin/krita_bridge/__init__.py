from krita import DockWidgetFactory, DockWidgetFactoryBase, Krita

from .texts import tr

try:
    import PyQt5.QtCore  # noqa: F401  pylint: disable=unused-import
except ImportError as exc:  # Krita 6 : le message s'affiche dans la liste des plugins Python
    raise ImportError(tr("This plugin needs Krita 5 (PyQt5). It does not work with Krita 6 yet.")) from exc

from .docker import KritaBridgeDocker, KritaBridgeExtension
from .view_docker import PainterViewDocker

app = Krita.instance()
app.addExtension(KritaBridgeExtension(app))
app.addDockWidgetFactory(
    DockWidgetFactory("kritaBridgeDocker", DockWidgetFactoryBase.DockRight, KritaBridgeDocker))
app.addDockWidgetFactory(
    DockWidgetFactory("kritaBridgePainterView", DockWidgetFactoryBase.DockRight, PainterViewDocker))
