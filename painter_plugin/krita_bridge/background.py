"""Calculs longs hors du thread principal, pour ne pas figer Painter.

L'API de Painter ne s'utilise que dans le thread principal : le travail confié ici se limite aux images et aux fichiers."""
import concurrent.futures

from PySide6.QtCore import QObject, Qt, Signal

_workers = []


class Cancelled(Exception):
    """Travail interrompu parce que son résultat ne servira pas."""


class _Worker(QObject):
    _finished = Signal(object)

    def __init__(self):
        super().__init__()
        self._pool = concurrent.futures.ThreadPoolExecutor(1)  # un par un : les envois restent dans l'ordre
        self._stopped = False
        self._finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)

    def run(self, work, done):
        def task():
            result = error = None
            try:
                result = work()
            except Exception as exc:  # pylint: disable=broad-except
                error = exc
            if not self._stopped:
                self._finished.emit(lambda: done(result, error))

        self._pool.submit(task)

    def _on_finished(self, call):
        if not self._stopped:
            call()

    def stop(self):
        self._stopped = True
        self._pool.shutdown(wait=True, cancel_futures=True)


def run(work, done):
    """Exécute ``work()`` dans un thread, puis ``done(résultat, erreur)`` dans le thread principal."""
    if not _workers:
        _workers.append(_Worker())
    _workers[0].run(work, done)


def stopping():
    """Vrai si le plugin s'arrête : un long calcul doit alors s'interrompre."""
    return not _workers


def stop():
    """Abandonne les travaux en cours et en attente, à l'arrêt du plugin."""
    while _workers:
        _workers.pop().stop()
