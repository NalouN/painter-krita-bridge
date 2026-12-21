from krita import DockWidgetFactory, DockWidgetFactoryBase, Krita

from .docker import KritaBridgeDocker, KritaBridgeExtension

app = Krita.instance()
app.addExtension(KritaBridgeExtension(app))
app.addDockWidgetFactory(
    DockWidgetFactory("kritaBridgeDocker", DockWidgetFactoryBase.DockRight, KritaBridgeDocker))
