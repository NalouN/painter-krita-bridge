from krita import DockWidgetFactory, DockWidgetFactoryBase, Krita

from .docker import KritaBridgeDocker, KritaBridgeExtension
from .view_docker import PainterViewDocker

app = Krita.instance()
app.addExtension(KritaBridgeExtension(app))
app.addDockWidgetFactory(
    DockWidgetFactory("kritaBridgeDocker", DockWidgetFactoryBase.DockRight, KritaBridgeDocker))
app.addDockWidgetFactory(
    DockWidgetFactory("kritaBridgePainterView", DockWidgetFactoryBase.DockRight, PainterViewDocker))
