"""Recherche d'une nouvelle version sur GitHub, au plus une fois par jour et sans bloquer Painter.

Seule une lecture publique est faite (aucune donnée du projet n'est envoyée). Sans connexion, rien ne s'affiche.
"""
import time

from PySide6.QtCore import QObject, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

import substance_painter as sp

from .version import is_newer, latest_from_reply

API_URL = "https://api.github.com/repos/NalouN/painter-krita-bridge/releases/latest"
DOWNLOAD_PAGE = "https://github.com/NalouN/painter-krita-bridge/releases/latest"
CHECK_INTERVAL_S = 24 * 3600
TIMEOUT_MS = 15000


class UpdateChecker(QObject):
    def __init__(self, settings, on_update, parent=None):
        """``on_update(version)`` est appelé si une version plus récente existe."""
        super().__init__(parent)
        self._settings = settings
        self._on_update = on_update
        self._manager = QNetworkAccessManager(self)
        self._reply = None

    def start(self):
        # Dernier résultat connu : le (!) reste affiché entre deux vérifications, même hors ligne.
        self._notify(self._settings.value("latest_version", ""))
        try:
            elapsed = time.time() - float(self._settings.value("update_checked", 0))
        except (TypeError, ValueError):
            elapsed = CHECK_INTERVAL_S
        if 0 <= elapsed < CHECK_INTERVAL_S:
            return
        request = QNetworkRequest(QUrl(API_URL))
        request.setRawHeader(b"User-Agent", b"krita-bridge")
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setTransferTimeout(TIMEOUT_MS)
        self._reply = self._manager.get(request)
        self._reply.finished.connect(self._on_finished)

    def stop(self):
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.finished.disconnect(self._on_finished)
            reply.abort()
            reply.deleteLater()

    def _notify(self, version):
        if is_newer(version):
            self._on_update(version)

    def _on_finished(self):
        reply, self._reply = self._reply, None
        if reply is None:
            return
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            sp.logging.info("[Krita Bridge] Update check failed: {}".format(reply.errorString()))
            return
        try:
            version = latest_from_reply(bytes(reply.readAll().data()))
        except ValueError as exc:
            sp.logging.info("[Krita Bridge] Update check failed: {}".format(exc))
            return
        self._settings.setValue("latest_version", version)
        self._settings.setValue("update_checked", int(time.time()))
        self._notify(version)
